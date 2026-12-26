// api/admin/custom-request.ts
import { createClient } from '@supabase/supabase-js';
import type { VercelRequest, VercelResponse } from '@vercel/node';

const supabaseUrl = process.env.VITE_SUPABASE_URL || process.env.SUPABASE_URL;
const supabaseServiceKey = process.env.SUPABASE_WORKER_KEY || process.env.SUPABASE_SERVICE_ROLE_KEY;

const supabase = (supabaseUrl && supabaseServiceKey) ? createClient(supabaseUrl, supabaseServiceKey) : null;

const ADMIN_EMAILS = ['deysen10@gmail.com', 'deysen95@gmail.com'];
const ALLOWED_STATUSES = ['submitted', 'reviewing', 'quoted', 'approved', 'rejected', 'completed'];

const INVALID_TRANSITIONS: Record<string, string[]> = {
  completed: ['submitted', 'reviewing', 'pending_review'],
  rejected: ['reviewing', 'submitted'],
  approved: ['reviewing', 'submitted']
};

export default async function handler(req: VercelRequest, res: VercelResponse) {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'PATCH, POST, DELETE, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type, Authorization');

  if (req.method === 'OPTIONS') {
    return res.status(200).json({ ok: true });
  }

  if (req.method !== 'PATCH' && req.method !== 'POST' && req.method !== 'DELETE') {
    return res.status(405).json({ success: false, message: 'Method Not Allowed' });
  }

  try {
    // 1. JWT Authentication & Admin Authorization Check
    const authHeader = req.headers['authorization'];
    if (!supabase) {
      return res.status(500).json({ success: false, message: 'Konfigurasi Supabase server error.' });
    }

    if (!authHeader || !authHeader.startsWith('Bearer ')) {
      return res.status(401).json({ success: false, message: 'Unauthorized: Missing Authorization header.' });
    }

    let userEmail = '';

    if (authHeader.startsWith('Bearer ')) {
      const token = authHeader.substring(7);
      const { data: userData, error: authError } = await supabase.auth.getUser(token);
      if (authError || !userData?.user?.email) {
        return res.status(401).json({ success: false, message: 'Token JWT tidak valid atau sudah kadaluwarsa.' });
      }
      userEmail = userData.user.email.toLowerCase();
    }

    if (!userEmail || !ADMIN_EMAILS.includes(userEmail)) {
      return res.status(403).json({ success: false, message: 'Akses ditolak. Pengguna bukan Admin AGM.' });
    }

    // 2. Request Body Extraction & Input Validation
    const { requestId, status, quoted_price, admin_response } = req.body || {};

    if (!requestId || typeof requestId !== 'string' || requestId.trim().length === 0) {
      return res.status(400).json({ success: false, message: 'requestId wajib diisi dan harus berupa string UUID.' });
    }

    if (req.method === 'DELETE') {
      const trimmedRequestId = requestId.trim();

      const { data: existingRequest, error: lookupError } = await supabase
        .from('custom_design_requests')
        .select('id, design_id, reference_number')
        .eq('id', trimmedRequestId)
        .maybeSingle();

      if (lookupError) {
        console.error('Supabase lookup custom request before delete error:', lookupError.message);
        return res.status(500).json({
          success: false,
          message: 'Gagal membaca pengajuan sebelum penghapusan.',
          error: lookupError.message
        });
      }

      if (!existingRequest) {
        return res.status(404).json({
          success: false,
          message: 'Pengajuan custom tidak ditemukan atau sudah terhapus.'
        });
      }

      const linkedDesignId = existingRequest.design_id;

      const { error: deleteRequestError } = await supabase
        .from('custom_design_requests')
        .delete()
        .eq('id', trimmedRequestId);

      if (deleteRequestError) {
        console.error('Supabase delete custom request error:', deleteRequestError.message);
        return res.status(500).json({
          success: false,
          message: 'Gagal menghapus pengajuan custom.',
          error: deleteRequestError.message
        });
      }

      let deletedDesignId: string | null = null;
      if (linkedDesignId) {
        const { count: remainingRefs, error: refCheckError } = await supabase
          .from('custom_design_requests')
          .select('id', { count: 'exact', head: true })
          .eq('design_id', linkedDesignId);

        if (refCheckError) {
          console.warn('Supabase linked design reference check warning:', refCheckError.message);
        } else if ((remainingRefs || 0) === 0) {
          const { error: deleteDesignError } = await supabase
            .from('ai_furniture_designs')
            .delete()
            .eq('id', linkedDesignId);

          if (deleteDesignError) {
            console.warn('Supabase linked design delete warning:', deleteDesignError.message);
          } else {
            deletedDesignId = linkedDesignId;
          }
        }
      }

      return res.status(200).json({
        success: true,
        deletedId: trimmedRequestId,
        deletedDesignId,
        message: 'Pengajuan custom dan data desain terkait berhasil dihapus dari database.'
      });
    }

    // Validate Status if provided
    if (status !== undefined) {
      if (typeof status !== 'string' || !ALLOWED_STATUSES.includes(status)) {
        return res.status(400).json({ success: false, message: `Status tidak valid. Pilihan: ${ALLOWED_STATUSES.join(', ')}` });
      }
    }

    // Validate Quoted Price if provided
    if (quoted_price !== undefined && quoted_price !== null) {
      if (typeof quoted_price !== 'number' || isNaN(quoted_price) || !isFinite(quoted_price) || quoted_price < 0) {
        return res.status(400).json({ success: false, message: 'quoted_price harus berupa angka non-negatif.' });
      }
    }

    // Validate Status = 'quoted' requirement
    if (status === 'quoted' && (quoted_price === undefined || quoted_price === null)) {
      return res.status(400).json({ success: false, message: 'Status "quoted" membutuhkan nominal quoted_price.' });
    }

    // Validate Admin Response text if provided
    if (admin_response !== undefined && admin_response !== null) {
      if (typeof admin_response !== 'string') {
        return res.status(400).json({ success: false, message: 'admin_response harus berupa string teks.' });
      }
      if (admin_response.length > 2000) {
        return res.status(400).json({ success: false, message: 'admin_response melebihi batas 2000 karakter.' });
      }
    }

    // 3. Database Lookup & Workflow Transition Validation
    const normalizedRequestId = requestId.trim();

    const { data: currentRecord, error: lookupError } = await supabase
      .from('custom_design_requests')
      .select('id, status, quoted_price, admin_response')
      .eq('id', normalizedRequestId)
      .maybeSingle();

    if (lookupError) {
      console.error('Supabase custom request lookup error:', lookupError.message);
      return res.status(500).json({
        success: false,
        message: 'Gagal membaca pengajuan custom sebelum pembaruan.'
      });
    }

    if (!currentRecord) {
      return res.status(404).json({
        success: false,
        message: 'Pengajuan custom tidak ditemukan. Muat ulang daftar pengajuan.'
      });
    }

    if (status) {
      const currentStatus = (currentRecord.status || 'submitted').toLowerCase();
      const forbiddenNext = INVALID_TRANSITIONS[currentStatus] || [];

      if (forbiddenNext.includes(status)) {
        return res.status(409).json({
          success: false,
          message: `Transisi status tidak diizinkan dari "${currentStatus}" ke "${status}".`
        });
      }
    }

    // 4. Perform Update (Restricted strictly to allowed workflow fields)
    const updatePayload: Record<string, any> = {
      updated_at: new Date().toISOString()
    };

    if (status !== undefined) updatePayload.status = status;
    if (quoted_price !== undefined && quoted_price !== null) {
      updatePayload.quoted_price = Math.round(quoted_price);
    }
    if (admin_response !== undefined && admin_response !== null) {
      updatePayload.admin_response = admin_response;
    }

    const { data: updatedResult, error: updateErr } = await supabase
      .from('custom_design_requests')
      .update(updatePayload)
      .eq('id', normalizedRequestId)
      .select('id, reference_number, status, quoted_price, admin_response, updated_at')
      .maybeSingle();

    if (updateErr) {
      console.error('Supabase custom request update error:', updateErr.message);
      return res.status(500).json({
        success: false,
        message: 'Gagal memperbarui pengajuan custom di database.'
      });
    }

    if (!updatedResult) {
      return res.status(409).json({
        success: false,
        message: 'Pengajuan tidak berhasil diperbarui. Data mungkin berubah atau telah dihapus. Muat ulang daftar pengajuan.'
      });
    }

    return res.status(200).json({
      success: true,
      request: updatedResult,
      message: 'Status pengajuan custom berhasil diperbarui oleh Admin AGM.'
    });

  } catch (error: any) {
    console.error('Error in /api/admin/custom-request:', error);
    return res.status(500).json({
      success: false,
      message: 'Gagal memperbarui status pengajuan custom.',
      error: error.message
    });
  }
}
