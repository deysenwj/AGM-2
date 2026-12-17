// api/_lib/auth.ts — Server-side Supabase auth verification
// Shared helper for API routes. Never trusts x-user-id header as identity.
import { createClient } from '@supabase/supabase-js';
import type { VercelRequest } from '@vercel/node';

export type AuthResult = {
  /** Verified Supabase user ID, or null if not authenticated */
  userId: string | null;
  /** True only when a valid Bearer token was verified */
  isAuthenticated: boolean;
  /** Error message if verification failed (not logged to client) */
  error: string | null;
};

export type AdminAuthResult = AuthResult & {
  /** True only when the verified user is an admin (Ardian or Widya UUID) */
  isAdmin: boolean;
};

const ADMIN_UUIDS = new Set([
  'c2f86d88-40d4-446d-a496-a8d4577f6427', // Ardian
  '25382933-7132-46b4-84ec-c7fe45138a87', // Widya
]);

/**
 * Verify Bearer token and confirm the user is one of the two admin UUIDs.
 * Returns 401-signal when not authenticated, 403-signal when authenticated
 * but not an admin. Never trusts email or role from the client.
 */
export async function verifyAdminAuth(
  req: VercelRequest
): Promise<AdminAuthResult> {
  const auth = await verifyAuth(req);
  if (!auth.isAuthenticated || !auth.userId) {
    return { ...auth, isAdmin: false };
  }
  return {
    ...auth,
    isAdmin: ADMIN_UUIDS.has(auth.userId),
  };
}

let supabaseAuthClient: ReturnType<typeof createClient> | null = null;

function getSupabaseAuthClient() {
  if (supabaseAuthClient) return supabaseAuthClient;
  const url =
    process.env.SUPABASE_URL ||
    process.env.VITE_SUPABASE_URL ||
    '';
  const key =
    process.env.SUPABASE_WORKER_KEY ||
    process.env.SUPABASE_SERVICE_ROLE_KEY ||
    process.env.SUPABASE_ANON_KEY ||
    process.env.VITE_SUPABASE_ANON_KEY ||
    '';
  if (!url || !key) return null;
  supabaseAuthClient = createClient(url, key);
  return supabaseAuthClient;
}

/**
 * Verify Bearer token from Authorization header.
 * Returns AuthResult with verified user ID or null.
 * Never returns x-user-id as authenticated identity.
 */
export async function verifyAuth(
  req: VercelRequest
): Promise<AuthResult> {
  const authHeader = req.headers['authorization'];
  if (!authHeader || !authHeader.startsWith('Bearer ')) {
    return { userId: null, isAuthenticated: false, error: null };
  }

  const token = authHeader.substring(7).trim();
  if (!token) {
    return { userId: null, isAuthenticated: false, error: 'empty_token' };
  }

  const supabase = getSupabaseAuthClient();
  if (!supabase) {
    return { userId: null, isAuthenticated: false, error: 'supabase_unavailable' };
  }

  try {
    const { data, error } = await supabase.auth.getUser(token);
    if (error || !data?.user?.id) {
      return { userId: null, isAuthenticated: false, error: 'invalid_token' };
    }
    return { userId: data.user.id, isAuthenticated: true, error: null };
  } catch {
    return { userId: null, isAuthenticated: false, error: 'verification_failed' };
  }
}
