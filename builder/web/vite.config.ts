import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Dev: Vite on :5174 proxies /api to the builder's Django server on :8100, so
// cookies and CSRF behave as in production. Build: Django serves dist/.
const backend = process.env.BUILDER_BACKEND ?? 'http://127.0.0.1:8100'

export default defineConfig(({ command }) => ({
  base: command === 'build' ? '/static/' : '/',
  plugins: [react(), tailwindcss()],
  server: { port: 5174, proxy: { '/api': { target: backend } } },
}))
