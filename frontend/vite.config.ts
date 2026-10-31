import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The API runs separately (backend: `uv run python -m investing_agent.dev`).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8000', rewrite: (path) => path.replace(/^\/api/, '') },
    },
  },
})
