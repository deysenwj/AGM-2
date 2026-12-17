// src/api/cloudinary-upload.ts
import { v2 as cloudinary } from 'cloudinary';
import type { VercelRequest, VercelResponse } from '@vercel/node';
import { verifyAdminAuth } from '../_lib/auth.js';

cloudinary.config({
  cloud_name: process.env.CLOUDINARY_CLOUD_NAME,
  api_key: process.env.CLOUDINARY_API_KEY,
  api_secret: process.env.CLOUDINARY_API_SECRET,
  secure: true
});

const MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024; // 5 MB

const ALLOWED_MIME_TYPES = ['image/jpeg', 'image/png', 'image/webp'];

// Extract MIME type from data URL prefix (e.g. "data:image/jpeg;base64,...")
function extractMimeType(dataUrl: string): string | null {
  const match = dataUrl.match(/^data:([^;]+);base64,/i);
  if (!match) return null;
  return match[1].toLowerCase();
}

// Extract raw base64 payload after the comma
function extractBase64Payload(dataUrl: string): string {
  const commaIndex = dataUrl.indexOf(',');
  return commaIndex === -1 ? dataUrl : dataUrl.slice(commaIndex + 1);
}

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

  // 2. Extract and validate body
  const { image: base64Image } = req.body || {};

  if (!base64Image || typeof base64Image !== 'string') {
    return res.status(400).json({ message: 'Invalid or missing image data in request body.' });
  }

  const mimeType = extractMimeType(base64Image);
  if (!mimeType || !ALLOWED_MIME_TYPES.includes(mimeType)) {
    return res.status(400).json({ message: 'Format gambar tidak didukung. Gunakan JPG, PNG, atau WEBP.' });
  }

  const base64Payload = extractBase64Payload(base64Image);

  // Estimate decoded byte size from base64 length
  const estimatedSizeBytes = Math.round((base64Payload.length * 3) / 4);
  if (estimatedSizeBytes > MAX_IMAGE_SIZE_BYTES) {
    return res.status(413).json({ message: 'File terlalu besar. Maksimal ukuran gambar 5 MB.' });
  }

  try {
    // Upload the image
    const uploadResult = await cloudinary.uploader.upload(base64Image, {
      folder: 'product_images',
      quality: 'auto:low',
      width: 800,
      height: 800,
      crop: 'limit'
    });

    return res.status(200).json({
      secure_url: uploadResult.secure_url,
      public_id: uploadResult.public_id
    });
  } catch (error: any) {
    // Do not log raw base64 payload or credentials
    console.error('Cloudinary upload error:', error?.message || 'Unknown upload error');
    return res.status(500).json({ message: 'Image upload failed' });
  }
}
