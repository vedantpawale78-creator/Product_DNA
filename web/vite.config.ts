import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
import { exec } from 'node:child_process'
import path from 'node:path'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    {
      name: 'local-diagnostic-api',
      configureServer(server) {
        server.middlewares.use(async (req, res, next) => {
          if (req.url === '/api/scan' || req.url === '/api/scan/') {
            res.setHeader('Content-Type', 'application/json')
            res.setHeader('Access-Control-Allow-Origin', '*')

            const scriptPath = path.resolve(import.meta.dirname, '../diagnostic_agent/diagnostic_agent.py')
            const cwd = path.resolve(import.meta.dirname, '../diagnostic_agent')
            const cmd = `python "${scriptPath}"`

            exec(cmd, { cwd }, (err, stdout, stderr) => {
              if (err) {
                console.error('[vite-api] scan error:', stderr || err.message)
                res.statusCode = 500
                res.end(JSON.stringify({ ok: false, error: stderr || err.message }))
                return
              }
              res.statusCode = 200
              res.end(JSON.stringify({ ok: true, output: stdout }))
            })
            return
          }
          next()
        })
      }
    }
  ],
  server: {
    port: 5173,
    proxy: {
      '/api-server': {
        target: 'http://127.0.0.1:8787',
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/api-server/, ''),
      }
    }
  }
})
