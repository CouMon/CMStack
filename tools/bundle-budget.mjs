import { readFileSync, readdirSync, mkdirSync, writeFileSync } from 'node:fs'
import { gzipSync, brotliCompressSync } from 'node:zlib'
const dir = 'apps/reference/web/dist/assets'
const files = readdirSync(dir)
  .filter((f) => /\.(js|css)$/.test(f))
  .map((name) => {
    const content = readFileSync(`${dir}/${name}`)
    return {
      name,
      raw: content.length,
      gzip: gzipSync(content, { level: 9 }).length,
      brotli: brotliCompressSync(content).length,
    }
  })
const js = files.filter((f) => f.name.endsWith('.js')).reduce((n, f) => n + f.gzip, 0)
const css = files.filter((f) => f.name.endsWith('.css')).reduce((n, f) => n + f.gzip, 0)
// Conservatively count every chunk for first navigation, including async Workspace.
const pass = js <= 120 * 1024 && css <= 25 * 1024
mkdirSync('reports', { recursive: true })
writeFileSync(
  'reports/frontend-bundle.json',
  JSON.stringify(
    {
      status: pass ? 'PASS' : 'FAIL',
      method: 'all chunks, gzip level 9; conservative initial-route upper bound',
      js_gzip_bytes: js,
      css_gzip_bytes: css,
      files,
    },
    null,
    2,
  ),
)
console.log(`All JS gzip ${js} B; CSS gzip ${css} B; ${pass ? 'PASS' : 'FAIL'}`)
if (!pass) process.exit(1)
