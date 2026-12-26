// api/ai/custom-request.ts
import { randomBytes, createHash } from 'node:crypto';
import { createClient } from '@supabase/supabase-js';
import type { VercelRequest, VercelResponse } from '@vercel/node';
import { toLegacyFurnitureMaterialText } from '../../../utils/furnitureMaterial.js';

const supabaseUrl = process.env.SUPABASE_URL || process.env.VITE_SUPABASE_URL;
const supabaseServerKey =
  process.env.SUPABASE_WORKER_KEY ||
  process.env.SUPABASE_SERVICE_ROLE_KEY;

const supabase = (supabaseUrl && supabaseServerKey) ? createClient(supabaseUrl, supabaseServerKey) : null;

const generateUuid = () => {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function(c) {
    const r = Math.random() * 16 | 0, v = c === 'x' ? r : (r & 0x3 | 0x8);
    return v.toString(16);
  });
};

const generateReferenceNumber = () => {
  const randomSixDigits = Math.floor(100000 + Math.random() * 900000);
  return `AGM-CUSTOM-${randomSixDigits}`;
};

export default async function handler(req: VercelRequest, res: VercelResponse) {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'POST, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type, Authorization');

  if (req.method === 'OPTIONS') {
    return res.status(200).json({ ok: true });
  }

  if (req.method !== 'POST') {
    return res.status(405).json({ success: false, message: 'Method Not Allowed' });
  }

  // Supabase availability guard: before first supabase usage for TS null narrowing
  if (!supabase) {
    return res.status(500).json({
      success: false,
      message: 'Konfigurasi Supabase server belum tersedia. Custom request tidak dapat disimpan ke inbox admin.'
    });
  }

  let generatedAccessToken: string | null = null;

  try {
    const { conversationId, designState, customerName, customerPhone, customerNotes, attachmentSnapshot } = req.body || {};

    // Server-side Authorization Token Extraction
    let authenticatedUserId: string | null = null;
    const authHeader = req.headers['authorization'];
    if (authHeader && authHeader.startsWith('Bearer ') && supabase) {
      try {
        const token = authHeader.substring(7);
        const { data: userData } = await supabase.auth.getUser(token);
        if (userData?.user?.id) {
          authenticatedUserId = userData.user.id;
        }
      } catch (authErr) {
        console.warn('Supabase JWT verification failed:', authErr);
      }
    }

    // Fallback: If unauthenticated anonymous request, sanitize user ID or assign null
    const finalUserId = authenticatedUserId || null;

    if (!conversationId || !designState || !designState.category) {
      return res.status(400).json({ success: false, message: 'Data spesifikasi desain tidak lengkap atau kategori belum ditentukan.' });
    }

    const normalizedCustomerName = typeof customerName === 'string' ? customerName.trim() : '';
    const normalizedCustomerPhone = typeof customerPhone === 'string' ? customerPhone.trim().replace(/\s+/g, '') : '';
    const normalizedCustomerNotes = typeof customerNotes === 'string' ? customerNotes.trim() : null;

    if (!normalizedCustomerName) {
      return res.status(400).json({ success: false, message: 'Nama pelanggan wajib diisi untuk mengajukan custom request.' });
    }

    if (!normalizedCustomerPhone) {
      return res.status(400).json({ success: false, message: 'Nomor HP pelanggan wajib diisi untuk mengajukan custom request.' });
    }

    if (!/^[+0-9][0-9-]{7,18}$/.test(normalizedCustomerPhone)) {
      return res.status(400).json({ success: false, message: 'Nomor HP pelanggan tidak valid.' });
    }

    const versionNum = designState.version || 1;
    const visualizationUrl = designState.visualization?.imageUrl || null;
    const immutableSnapshot = JSON.parse(JSON.stringify(designState));

    // Duplicate Submission Guard: Check existing request for same conversation + version
    if (supabase) {
      try {
        const { data: existingRows } = await supabase
          .from('custom_design_requests')
          .select('id, reference_number, status, design_snapshot, created_at')
          .eq('conversation_id', conversationId);

        const existing = (existingRows || []).find((r: any) => {
          const snapshotVersion = r.design_snapshot?.version ?? 1;
          return String(snapshotVersion) === String(versionNum);
        });

        if (existing) {
          const refNum = existing.reference_number || `AGM-CUSTOM-${existing.id.substring(0, 6).toUpperCase()}`;
          return res.status(200).json({
            success: true,
            duplicate: true,
            request_id: existing.id,
            reference_number: refNum,
            status: existing.status || 'submitted',
            visualization_url: existing.design_snapshot?.visualization?.imageUrl || null,
            message: 'Spesifikasi versi ini sudah pernah diajukan sebelumnya.'
          });
        }
      } catch (err) {
        console.warn('Duplicate check lookup warning:', err);
      }
    }

    const requestId = generateUuid();
    const designId = designState.id || generateUuid();
    const MAX_REF_ATTEMPTS = 5;
    let refNumber: string | null = null;
    for (let attempt = 0; attempt < MAX_REF_ATTEMPTS; attempt++) {
      const candidate = generateReferenceNumber();
      const { data: existingRef } = await supabase
        .from('custom_design_requests')
        .select('id')
        .eq('reference_number', candidate)
        .limit(1);
      if (!existingRef || existingRef.length === 0) {
        refNumber = candidate;
        break;
      }
    }
    if (!refNumber) {
      // Fallback: use UUID-based reference
      refNumber = `AGM-CUSTOM-${generateUuid().substring(0, 8).toUpperCase()}`;
    }

    // Generate cryptographic capability token for guest tracking.
    // Raw token is returned only to client; only its SHA-256 hash is persisted in DB.
    const accessToken = randomBytes(32).toString('base64url');
    generatedAccessToken = accessToken;
    const accessTokenHash = createHash('sha256')
      .update(accessToken)
      .digest('hex');

    // Insert immutable design request into Supabase inbox.
    try {
      const { error: designErr } = await supabase.from('ai_furniture_designs').upsert({
        id: designId,
        conversation_id: conversationId,
        user_id: finalUserId,
        category: designState.category || 'furniture',
        style: designState.style || null,
        width: designState.dimensions?.width ?? designState.width ?? null,
        depth: designState.dimensions?.depth ?? designState.depth ?? null,
        height: designState.dimensions?.height ?? designState.height ?? null,
        material: toLegacyFurnitureMaterialText(designState.material),
        color: designState.color || null,
        finish: designState.finish || null,
        quantity: designState.quantity || 1,
        notes: designState.notes || null,
        status: 'submitted',
        updated_at: new Date().toISOString()
      });

      if (designErr) {
        console.error('Supabase ai_furniture_designs upsert error:', designErr.message);
        return res.status(500).json({
          success: false,
          message: 'Gagal memproses data spesifikasi desain.'
        });
      }

      const insertPayload: Record<string, any> = {
        id: requestId,
        design_id: designId,
        conversation_id: conversationId,
        user_id: finalUserId,
        customer_name: normalizedCustomerName,
        customer_phone: normalizedCustomerPhone,
        customer_notes: normalizedCustomerNotes,
        design_snapshot: immutableSnapshot,
        reference_number: refNumber,
        visualization_url: visualizationUrl,
        reference_attachments: attachmentSnapshot || [],
        status: 'submitted',
        access_token_hash: accessTokenHash,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString()
      };

      const insertRes = await supabase.from('custom_design_requests').insert([insertPayload]);

      if (insertRes.error) {
        // Sanitize error logging to ensure no accidental raw token output
        const sanitizedErrMsg = (insertRes.error.message || '').replace(new RegExp(accessToken, 'g'), '[REDACTED]');
        console.error('Supabase custom_design_requests insert error:', sanitizedErrMsg);

        // Fail-closed schema classification:
        // Identify specifically whether access_token_hash column or PostgREST schema cache is missing for this field
        const errLower = sanitizedErrMsg.toLowerCase();
        const isHashColumnMissing =
          errLower.includes('access_token_hash') &&
          (insertRes.error.code === '42703' || insertRes.error.code === 'PGRST204' || errLower.includes('schema cache') || errLower.includes('column'));

        if (isHashColumnMissing) {
          return res.status(503).json({
            success: false,
            message: 'Layanan pelacakan pengajuan sedang dalam pemeliharaan sistem. Silakan coba beberapa saat lagi.'
          });
        }

        return res.status(500).json({
          success: false,
          message: 'Gagal memproses pengajuan pesanan custom.'
        });
      }
    } catch (dbErr: any) {
      const rawErrMsg = dbErr?.message || String(dbErr);
      const sanitizedDbErr = rawErrMsg.replace(new RegExp(accessToken, 'g'), '[REDACTED]');
      console.error('Supabase storage exception for custom request:', sanitizedDbErr);
      return res.status(500).json({
        success: false,
        message: 'Terjadi kesalahan sistem saat memproses pengajuan.'
      });
    }

    return res.status(200).json({
      success: true,
      request_id: requestId,
      access_token: accessToken,
      reference_number: refNumber,
      status: 'submitted',
      visualization_url: visualizationUrl,
      message: 'Pengajuan custom furniture berhasil dikirim ke Admin AGM.'
    });

  } catch (error: any) {
    const rawErrMsg = error?.message || String(error);
    const sanitizedErrMsg = generatedAccessToken
      ? rawErrMsg.replace(new RegExp(generatedAccessToken, 'g'), '[REDACTED]')
      : rawErrMsg;
    console.error('Error in /api/ai/custom-request:', sanitizedErrMsg);
    return res.status(500).json({
      success: false,
      message: 'Gagal memproses permintaan.'
    });
  }
}
