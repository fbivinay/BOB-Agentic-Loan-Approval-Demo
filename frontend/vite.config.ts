import path from 'node:path'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// Which build this is: the commit on Vercel, the time otherwise. Built into the page (__BUILD__) and published as /version.json, so an
// open tab can tell that a newer build is live (src/lib/version.ts).
const BUILD = process.env.VERCEL_GIT_COMMIT_SHA || String(Date.now())

export default defineConfig({
  define: { __BUILD__: JSON.stringify(BUILD) },
  plugins: [react(), tailwindcss(), {
    name: 'build-id',
    generateBundle() {
      this.emitFile({ type: 'asset', fileName: 'version.json', source: JSON.stringify({ build: BUILD }) })
    },
  }],
  resolve: {
    alias: { '@': path.resolve(import.meta.dirname, './src') },
  },
  // 3000 is the backend's default FRONTEND_ORIGIN, so local CORS works without changes.
  server: { port: 3000, strictPort: true },
})
