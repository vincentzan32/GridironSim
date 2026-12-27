import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'
import pages from './src/pages.json' with { type: 'json' }

// In dev (and `vite preview`), /api/* is proxied to the local FastAPI server so no CORS
// setup is needed. API_PROXY_TARGET lets the Advisor e2e run use its own API on :8001.
const apiTarget = process.env.API_PROXY_TARGET ?? 'http://localhost:8000'

const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;')

/** Write a copy of index.html for each page with its own title and description. Apps that
 *  preview a shared link don't run JavaScript, so they only see what is in the HTML. */
function pageTitles(): Plugin {
  let out = ''
  return {
    name: 'page-titles',
    apply: 'build',
    configResolved(c) { out = path.resolve(c.root, c.build.outDir) },
    closeBundle() {
      const html = readFileSync(path.join(out, 'index.html'), 'utf8')
      // The home page's own file also answers for player pages, so it keeps the general title.
      for (const p of pages.filter((p) => p.path !== '/')) {
        const title = esc(`${p.title} · GridironSim`)
        const page = html
          .replace(/<title>.*?<\/title>/, `<title>${title}</title>`)
          .replace(/(property="og:title" content=")[^"]*/, `$1${title}`)
          .replace(/(name="description" content=")[^"]*/, `$1${esc(p.description)}`)
          .replace(/(property="og:description" content=")[^"]*/, `$1${esc(p.description)}`)
        mkdirSync(path.join(out, p.path), { recursive: true })
        writeFileSync(path.join(out, p.path, 'index.html'), page)
      }
    },
  }
}

export default defineConfig({
  plugins: [react(), tailwindcss(), pageTitles()],
  server: {
    proxy: { '/api': { target: apiTarget, rewrite: (p) => p.replace(/^\/api/, '') } },
  },
})
