import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  // MapLibre v6 loads its worker from a file next to its own module; pre-bundling breaks that path.
  optimizeDeps: { exclude: ['maplibre-gl'] },
  server: {
    // Forward API calls to the FastAPI backend (uv run uvicorn scraper.api:app --port 8000).
    proxy: { '/api': 'http://localhost:8000' },
  },
})
