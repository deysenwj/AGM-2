import { defineConfig, type Plugin } from 'vite'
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
      return handler(request as never, res as never)
    })
  },
})

export default defineConfig({ plugins: [react(), tailwindcss(), apiDevMiddleware()] })
