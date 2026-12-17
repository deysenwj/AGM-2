import { createHash, randomBytes } from 'node:crypto';
import { createClient } from '@supabase/supabase-js';
import type { VercelRequest, VercelResponse } from '@vercel/node';

export const SESSION_COOKIE = '__Host-agm_guest_session';
export const CAPABILITY_COOKIE = '__Host-agm_upload_capability';
export const PURPOSE = 'ai_attachment_upload';
const SESSION_TTL_MS = 24 * 60 * 60 * 1000;
const CAPABILITY_TTL_MS = 15 * 60 * 1000;
const SESSION_BYTES = 32;

const dbUrl = process.env.SUPABASE_URL || process.env.VITE_SUPABASE_URL || '';
const dbKey = process.env.SUPABASE_WORKER_KEY || process.env.SUPABASE_SERVICE_ROLE_KEY || '';
const db = dbUrl && dbKey ? createClient(dbUrl, dbKey) : null;

export const hashSecret = (value: string) => createHash('sha256').update(value).digest('hex');
export const randomSecret = () => randomBytes(SESSION_BYTES).toString('base64url');

export function cookieValue(req: VercelRequest, name = SESSION_COOKIE): string | null {
  const raw = req.headers.cookie || '';
  const match = raw.split(';').map(v => v.trim()).find(v => v.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.slice(name.length + 1)) : null;
}

export function setSessionCookie(res: VercelResponse, secret: string, maxAgeSeconds: number) {
  res.setHeader('Set-Cookie', `${SESSION_COOKIE}=${encodeURIComponent(secret)}; Max-Age=${maxAgeSeconds}; Path=/; HttpOnly; Secure; SameSite=Lax`);
}

export function csrfValid(req: VercelRequest): boolean {
  const origin = req.headers.origin;
  const host = req.headers.host;
  if (origin) {
    try { return new URL(origin).host === host; } catch { return false; }
  }
  const referer = req.headers.referer;
  if (!referer) return false;
  try { return new URL(referer).host === host; } catch { return false; }
}

export function uuid(value: unknown): value is string {
  return typeof value === 'string' && /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(value);
}

export async function requireGuestCapability(req: VercelRequest, conversationId: string) {
  if (!db) return { error: 'unavailable' as const };
  if (!csrfValid(req)) return { error: 'forbidden' as const };
  const sessionSecret = cookieValue(req);
  const capability = cookieValue(req, CAPABILITY_COOKIE);
  if (!sessionSecret || typeof capability !== 'string' || !capability) return { error: 'unauthorized' as const };
  const session = await db.from('ai_guest_sessions').select('id,conversation_id,expires_at,revoked_at').eq('session_hash', hashSecret(sessionSecret)).maybeSingle();
  if (session.error) return { error: 'unavailable' as const };
  if (!session.data || session.data.revoked_at || new Date(session.data.expires_at).getTime() <= Date.now()) return { error: 'unauthorized' as const };
  if (session.data.conversation_id !== conversationId) return { error: 'forbidden' as const };
  const cap = await db.rpc('consume_ai_guest_upload_capability', {
    p_capability_hash: hashSecret(capability),
    p_session_id: session.data.id,
    p_conversation_id: conversationId,
    p_purpose: PURPOSE
  });
  if (cap.error) return { error: 'unavailable' as const };
  if (!cap.data || cap.data.length !== 1) return { error: 'unauthorized' as const };
  return { sessionId: session.data.id, capabilityId: cap.data[0].id };
}

export async function requireGuestSession(req: VercelRequest, conversationId: string) {
  if (!db) return { error: 'unavailable' as const };
  const secret = cookieValue(req);
  if (!secret) return { error: 'unauthorized' as const };
  const { data, error } = await db.from('ai_guest_sessions').select('id,conversation_id,expires_at,revoked_at').eq('session_hash', hashSecret(secret)).maybeSingle();
  if (error) return { error: 'unavailable' as const };
  if (!data || data.revoked_at || new Date(data.expires_at).getTime() <= Date.now()) return { error: 'unauthorized' as const };
  if (data.conversation_id !== conversationId) return { error: 'forbidden' as const };
  return { sessionId: data.id };
}

export async function issueCapability(req: VercelRequest, conversationId: string) {
  if (!db) return { error: 'unavailable' as const };
  const secret = cookieValue(req);
  if (!secret) return { error: 'unauthorized' as const };
  const { data: session, error } = await db.from('ai_guest_sessions').select('id,conversation_id,expires_at,revoked_at').eq('session_hash', hashSecret(secret)).maybeSingle();
  if (error) return { error: 'unavailable' as const };
  if (!session || session.revoked_at || new Date(session.expires_at).getTime() <= Date.now()) return { error: 'unauthorized' as const };
  if (session.conversation_id !== conversationId) return { error: 'forbidden' as const };
  const capability = randomSecret();
  const expiresAt = new Date(Date.now() + CAPABILITY_TTL_MS).toISOString();
  const inserted = await db.from('ai_guest_upload_capabilities').insert({ session_id: session.id, capability_hash: hashSecret(capability), conversation_id: conversationId, purpose: PURPOSE, expires_at: expiresAt });
  if (inserted.error) return { error: 'unavailable' as const };
  return { capability, expiresAt };
}

export { db, SESSION_TTL_MS };
