// src/api/cloudinary-delete.ts
import { v2 as cloudinary } from 'cloudinary';
import type { VercelRequest, VercelResponse } from '@vercel/node';
import { verifyAdminAuth } from '../_lib/auth.js';

cloudinary.config({
  cloud_name: process.env.CLOUDINARY_CLOUD_NAME,
  api_key: process.env.CLOUDINARY_API_KEY,
  api_secret: process.env.CLOUDINARY_API_SECRET,
  secure: true
});

export default async function handler(req: VercelRequest, res: VercelResponse) {
  res.setHeader('Access-Control-Allow-Methods', 'POST, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type, Authorization');
  res.setHeader('Cache-Control', 'no-store');

  if (req.method === 'OPTIONS') {
    return res.status(200).json({ ok: true });
  }

  if (req.method !== 'POST') {
    return res.status(405).json({ message: 'Method Not Allowed' });
  }

  // 1. Admin-only authentication via verified Supabase JWT
  const auth = await verifyAdminAuth(req);
  if (!auth.isAuthenticated || !auth.userId) {
    return res.status(401).json({ message: 'Unauthorized: Admin session required.' });
  }
  if (!auth.isAdmin) {
    return res.status(403).json({ message: 'Forbidden: Admin access required.' });
  }

  // 2. Extract and validate public_id
  const { public_id } = req.body || {};

  if (typeof public_id !== 'string' || public_id.trim().length === 0) {
    return res.status(400).json({ message: 'Missing public_id in request body' });
  }

  const publicId = public_id.trim();

  // 3. Enforce product_images folder prefix only
  if (!publicId.startsWith('product_images/')) {
    return res.status(403).json({ message: 'Forbidden: Only product_images folder is allowed.' });
  }

  // Reject path traversal patterns
  if (publicId.includes('..') || publicId.includes('://') || publicId.includes('//')) {
    return res.status(400).json({ message: 'Invalid public_id format.' });
  }

  try {
    const result = await cloudinary.uploader.destroy(publicId);

    if (result.result === 'ok') {
      return res.status(200).json({ message: 'Image deleted successfully', result });
    } else {
      return res.status(500).json({ message: 'Image deletion failed', result });
    }
  } catch (error: any) {
    console.error('Cloudinary delete exception:', error?.message || 'Unknown delete error');
    return res.status(500).json({ message: 'Image deletion failed due to exception' });
  }
}
