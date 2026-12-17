import type { VercelRequest, VercelResponse } from '@vercel/node';
import { randomUUID } from 'node:crypto';
import { db, hashSecret, issueCapability, randomSecret, setSessionCookie, csrfValid, uuid, SESSION_COOKIE, SESSION_TTL_MS } from '../_lib/guestSession.js';

export default async function handler(req: VercelRequest, res: VercelResponse) {
  res.setHeader('Cache-Control', 'no-store');
  if (req.method !== 'POST') return res.status(405).json({ success: false, message: 'Method Not Allowed' });
  if (!csrfValid(req)) return res.status(403).json({ success: false, message: 'Invalid request origin.' });
  if (!db) return res.status(503).json({ success: false, message: 'Guest session unavailable.' });
  const body = req.body || {};
  const requestedConversation = body.conversationId;
  if (requestedConversation !== undefined && !uuid(requestedConversation)) return res.status(400).json({ success: false, message: 'Invalid conversation.' });
  const secret = randomSecret();
  const conversationId = requestedConversation || randomUUID();
  const expiresAt = new Date(Date.now() + SESSION_TTL_MS).toISOString();
  const inserted = await db.from('ai_guest_sessions').insert({ session_hash: hashSecret(secret), conversation_id: conversationId, expires_at: expiresAt }).select('id').maybeSingle();
  if (inserted.error) return res.status(503).json({ success: false, message: 'Guest session unavailable.' });
  setSessionCookie(res, secret, Math.floor(SESSION_TTL_MS / 1000));
  return res.status(201).json({ success: true, session_id: inserted.data?.id, conversation_id: conversationId, expires_at: expiresAt });
}
