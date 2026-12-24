import { defineConfig, loadEnv, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { randomUUID } from 'node:crypto'

const apiDevMiddleware = (): Plugin => ({
  name: 'agm-api-dev-middleware',
  configureServer(server) {
    server.middlewares.use('/api', async (req, res, next) => {
      if (!req.url || req.method !== 'POST') return next()
      const pathname = `/api${req.url.split('?')[0]}`
      const requestId = randomUUID()
      console.info(`[AGM TRACE] ${new Date().toISOString()} stage=vite-entry id=${requestId} method=${req.method} path=${pathname}`)
      const request = req as typeof req & { query?: Record<string, string>; body?: unknown }
      request.query = { route: pathname, request_id: requestId }
      const chunks: Buffer[] = []
      for await (const chunk of req) chunks.push(Buffer.from(chunk))
      const raw = Buffer.concat(chunks).toString('utf8')
      request.body = raw ? JSON.parse(raw) : undefined
      const { default: handler } = await import('./api/index.js')

      // Adapt Node.js ServerResponse to the Vercel response methods
      // used by the existing AGM API handlers.
      const response = res as typeof res & {
        status: (code: number) => typeof res
        json: (data: unknown) => typeof res
      }

      response.status = (code: number) => {
        response.statusCode = code
        return response
      }

      response.json = (data: unknown) => {
        if (!response.headersSent) {
          response.setHeader('Content-Type', 'application/json; charset=utf-8')
        }
        response.end(JSON.stringify(data))
        return response
      }

      return handler(request as never, response as never)
    })
  },
})

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');

  // Server-side only: never expose service credentials through import.meta.env.
  process.env.SUPABASE_URL =
    env.SUPABASE_URL || env.VITE_SUPABASE_URL || process.env.SUPABASE_URL || '';
  process.env.SUPABASE_SERVICE_ROLE_KEY =
    env.SUPABASE_SERVICE_ROLE_KEY || process.env.SUPABASE_SERVICE_ROLE_KEY || '';

  return {
    plugins: [react(), tailwindcss(), apiDevMiddleware()],
  };
});
