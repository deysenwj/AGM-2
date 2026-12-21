import type { VercelRequest, VercelResponse } from '@vercel/node';
import chat from '../src/server/handlers/ai/chat.js';
import jobStatus from '../src/server/handlers/ai/job-status.js';
import cancelJob from '../src/server/handlers/ai/cancel-job.js';
import aiCustomRequest from '../src/server/handlers/ai/custom-request.js';
import guestSession from '../src/server/handlers/ai/guest-session.js';
import guestCapability from '../src/server/handlers/ai/guest-session-capability.js';
import upload from '../src/server/handlers/ai/upload.js';
import visualize from '../src/server/handlers/ai/visualize.js';
import adminCustomRequest from '../src/server/handlers/admin/custom-request.js';
import createTransaction from '../src/server/handlers/admin/create-transaction-from-custom.js';
import customerCustomRequest from '../src/server/handlers/customer/custom-request.js';
import requestStatus from '../src/server/handlers/customer/request-status.js';
import cloudinaryUpload from '../src/server/handlers/cloudinary-upload.js';
import cloudinaryDelete from '../src/server/handlers/cloudinary-delete.js';

const routes: Record<string, (req: VercelRequest, res: VercelResponse) => unknown> = {
  '/api/ai/chat': chat, '/api/ai/job-status': jobStatus, '/api/ai/cancel-job': cancelJob,
  '/api/ai/custom-request': aiCustomRequest, '/api/ai/guest-session': guestSession,
  '/api/ai/guest-session/capability': guestCapability, '/api/ai/upload': upload,
  '/api/ai/visualize': visualize, '/api/admin/custom-request': adminCustomRequest,
  '/api/admin/create-transaction-from-custom': createTransaction,
  '/api/customer/custom-request': customerCustomRequest, '/api/customer/request-status': requestStatus,
  '/api/cloudinary-upload': cloudinaryUpload, '/api/cloudinary-delete': cloudinaryDelete,
};

export default async function handler(req: VercelRequest, res: VercelResponse) {
  const route = typeof req.query.route === 'string' ? req.query.route : '';
  console.info(`[AGM TRACE] ${new Date().toISOString()} stage=dispatcher-entry id=${String(req.query.request_id || 'unknown')} method=${req.method} path=${route}`);
  const target = routes[route];
  if (!target) return res.status(404).json({ success: false, message: 'Not Found' });
  return target(req, res);
}
