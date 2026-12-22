import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Dev: `npm run dev` on :5173 proxies the API to FastAPI on :8000.
// Prod: `npm run build` -> web/dist, served by FastAPI itself.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: { '/api': 'http://localhost:8000', '/healthz': 'http://localhost:8000' },
  },
})
