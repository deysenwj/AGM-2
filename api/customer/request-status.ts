// api/customer/request-status.ts
import { createHash, timingSafeEqual } from 'node:crypto';
import { createClient } from '@supabase/supabase-js';
import type { VercelRequest, VercelResponse } from '@vercel/node';

const TOKEN_TTL_MS = 30 * 24 * 60 * 60 * 1000; // 30 days retention for custom request tracking

export default async function handler(
  req: VercelRequest,
  res: VercelResponse
) {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'POST, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type, Authorization');
  res.setHeader('Cache-Control', 'no-store');

  if (req.method === 'OPTIONS') {
    return res.status(200).json({ ok: true });
  }

  if (req.method !== 'POST') {
    return res.status(405).json({
      success: false,
      message: 'Method Not Allowed'
    });
  }

  const { request_id: requestId, access_token: accessToken } = req.body || {};

  // Strict format validation
  if (
    typeof requestId !== 'string' ||
    !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(requestId) ||
    typeof accessToken !== 'string' ||
    !/^[A-Za-z0-9_-]{43}$/.test(accessToken)
  ) {
    return res.status(400).json({
      success: false,
      message: 'Invalid request credentials.'
    });
  }

  const supabaseUrl =
    process.env.SUPABASE_URL ||
    process.env.VITE_SUPABASE_URL ||
    '';

  const supabaseKey =
    process.env.SUPABASE_WORKER_KEY ||
    process.env.SUPABASE_SERVICE_ROLE_KEY ||
    '';

  if (!supabaseUrl || !supabaseKey) {
    console.error('Request status API: server Supabase configuration missing.');
    return res.status(500).json({
      success: false,
      message: 'Service unavailable.'
    });
  }

  try {
    const supabase = createClient(supabaseUrl, supabaseKey);

    const { data: customReq, error } = await supabase
      .from('custom_design_requests')
      .select('id, reference_number, status, quoted_price, admin_response, customer_response, responded_at, visualization_url, created_at, access_token_hash')
      .eq('id', requestId)
      .maybeSingle();

    if (error) {
      console.error('Custom request status lookup failed:', error.message);
      return res.status(500).json({
        success: false,
        message: 'Unable to check request status.'
      });
    }

    // Do not reveal whether requestId exists when record has no token or doesn't exist
    if (!customReq || typeof customReq.access_token_hash !== 'string') {
      return res.status(404).json({
        success: false,
        message: 'Request not found or access expired.'
      });
    }

    const createdAt = new Date(customReq.created_at).getTime();
    if (
      !Number.isFinite(createdAt) ||
      Date.now() - createdAt > TOKEN_TTL_MS ||
      createdAt > Date.now() + 60_000
    ) {
      return res.status(404).json({
        success: false,
        message: 'Request not found or access expired.'
      });
    }

    const suppliedHash = createHash('sha256')
      .update(accessToken)
      .digest();

    let storedHash: Buffer;
    try {
      storedHash = Buffer.from(customReq.access_token_hash, 'hex');
    } catch {
      return res.status(404).json({
        success: false,
        message: 'Request not found or access expired.'
      });
    }

    if (
      storedHash.length !== suppliedHash.length ||
      !timingSafeEqual(storedHash, suppliedHash)
    ) {
      return res.status(404).json({
        success: false,
        message: 'Request not found or access expired.'
      });
    }

    // Return strictly necessary fields for status and quotation display.
    // Exclude customer personal data (phone, name, address) to avoid any leakage.
    return res.status(200).json({
      success: true,
      request: {
        id: customReq.id,
        reference_number: customReq.reference_number,
        status: customReq.status,
        quoted_price: customReq.quoted_price,
        admin_response: customReq.admin_response,
        customer_response: customReq.customer_response,
        responded_at: customReq.responded_at,
        visualization_url: customReq.visualization_url,
        created_at: customReq.created_at
      }
    });

  } catch (err) {
    console.error('Custom request status API exception:', err);
    return res.status(500).json({
      success: false,
      message: 'Internal server error.'
    });
  }
}
