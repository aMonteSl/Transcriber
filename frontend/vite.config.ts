import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // Puerto fijo: es el origen permitido por CORS en el backend.
    port: 5173,
    strictPort: true,
  },
})
