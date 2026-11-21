import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The dev server proxies every API call (core and apps live under /api) to FastAPI.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': process.env.CRENEAU_API_URL ?? 'http://127.0.0.1:8000',
    },
  },
})
