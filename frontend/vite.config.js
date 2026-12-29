import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const e2eInternalCatalog =
  process.env.FOODAI_E2E_INTERNAL_CATALOG === '1' &&
  typeof process.env.MENU_SERVICE_API_KEY === 'string' &&
  process.env.MENU_SERVICE_API_KEY.trim().length >= 32

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8001',
        changeOrigin: true,
      },
      '/menu-api': {
        target: 'http://127.0.0.1:8002',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/menu-api/, ''),
        // Optional disposable-E2E only: inject authorized internal catalog access
        // server-side so fixture tenants remain reachable without exposing the
        // service key to page JavaScript. Disabled for ordinary customer use.
        ...(e2eInternalCatalog
          ? {
              configure: (proxy) => {
                proxy.on('proxyReq', (proxyReq, req) => {
                  if (req.method !== 'GET') return
                  const key = process.env.MENU_SERVICE_API_KEY.trim()
                  proxyReq.setHeader('X-Menu-Service-Key', key)
                  const current = proxyReq.path || '/'
                  const joiner = current.includes('?') ? '&' : '?'
                  if (!/[?&]include_internal=/.test(current)) {
                    proxyReq.path = `${current}${joiner}include_internal=true`
                  }
                })
              },
            }
          : {}),
      },
    },
  },
})
