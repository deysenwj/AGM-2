import type { VercelRequest, VercelResponse } from '@vercel/node';
import { csrfValid, issueCapability, uuid, CAPABILITY_COOKIE } from '../../_lib/guestSession.js';

export default async function handler(req: VercelRequest, res: VercelResponse) {
  res.setHeader('Cache-Control', 'no-store');
  if (req.method !== 'POST') return res.status(405).json({ success: false, message: 'Method Not Allowed' });
  if (!csrfValid(req)) return res.status(403).json({ success: false, message: 'Invalid request origin.' });
  const conversationId = req.body?.conversationId;
  if (!uuid(conversationId)) return res.status(400).json({ success: false, message: 'Invalid conversation.' });
  const result = await issueCapability(req, conversationId);
  if ('error' in result) {
    if (result.error === 'unavailable') return res.status(503).json({ success: false, message: 'Guest capability unavailable.' });
    if (result.error === 'forbidden') return res.status(403).json({ success: false, message: 'Conversation not available.' });
    return res.status(401).json({ success: false, message: 'Guest session required.' });
  }
  res.setHeader('Set-Cookie', `${CAPABILITY_COOKIE}=${encodeURIComponent(result.capability)}; Max-Age=900; Path=/; HttpOnly; Secure; SameSite=Lax`);
  return res.status(201).json({ success: true, conversation_id: conversationId, expires_at: result.expiresAt, purpose: 'ai_attachment_upload' });
}
