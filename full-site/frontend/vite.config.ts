import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The app lives at /app/ and talks to Django's /api/v1/.
// In dev, Vite proxies the API to Django on :8000 so cookies and CSRF behave as
// in production (same origin). In production, Django serves the build: the
// assets from /static/app/ and index.html for every /app/ route.
const backend = process.env.YSWS_BACKEND ?? 'http://127.0.0.1:8000'

export default defineConfig(({ command }) => ({
  base: command === 'build' ? '/static/app/' : '/',
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: backend },
      '/media': { target: backend },
    },
  },
}))
