import { mkdirSync, readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs'
import { gzipSync } from 'node:zlib'
import { dirname, extname, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const reportPath = join(root, 'reports', 'p2b-cmvue', 'bundle-budget.json')
const budgets = { first_screen_js_gzip_bytes: 120 * 1024, first_screen_css_gzip_bytes: 25 * 1024 }
const appIds = ['reference', 'system-admin', 'invoice-desk']

function walkFiles(directory) {
  const found = []
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    const path = join(directory, entry.name)
    if (entry.isDirectory()) found.push(...walkFiles(path))
    else if (entry.isFile()) found.push(path)
  }
  return found
}

function byteTotals(files) {
  let raw = 0
  let gzip = 0
  for (const file of files) {
    const content = readFileSync(file)
    raw += content.length
    gzip += gzipSync(content, { level: 9 }).length
  }
  return { files: files.length, raw_bytes: raw, gzip_level_9_bytes: gzip }
}

function auditApp(appId) {
  const dist = join(root, 'examples', appId, 'web', 'dist')
  const actualDist = appId === 'reference' ? join(root, 'apps', 'reference', 'web', 'dist') : dist
  const manifestPath = join(actualDist, '.vite', 'manifest.json')
  const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'))
  const entries = Object.entries(manifest).filter(([, chunk]) => chunk.isEntry)
  if (entries.length === 0) throw new Error(`No Vite entry points found for ${appId}`)

  const visited = new Set()
  const initialJs = new Set()
  const initialCss = new Set()
  function visit(key) {
    if (visited.has(key)) return
    const chunk = manifest[key]
    if (!chunk) throw new Error(`Missing Vite manifest chunk ${key} for ${appId}`)
    visited.add(key)
    if (/\.(?:m?js)$/.test(chunk.file)) initialJs.add(join(actualDist, chunk.file))
    for (const css of chunk.css ?? []) initialCss.add(join(actualDist, css))
    for (const imported of chunk.imports ?? []) visit(imported)
  }
  for (const [key] of entries) visit(key)

  const emitted = walkFiles(actualDist)
  const emittedJs = emitted.filter((file) => /\.(?:m?js)$/.test(file))
  const emittedCss = emitted.filter((file) => extname(file) === '.css')
  const otherFiles = emitted.filter((file) => !/\.(?:m?js|css)$/.test(file))
  const firstScreenJs = byteTotals([...initialJs])
  const firstScreenCss = byteTotals([...initialCss])
  const fullJs = byteTotals(emittedJs)
  const fullCss = byteTotals(emittedCss)
  const pass =
    firstScreenJs.gzip_level_9_bytes <= budgets.first_screen_js_gzip_bytes &&
    firstScreenCss.gzip_level_9_bytes <= budgets.first_screen_css_gzip_bytes

  return {
    app: appId,
    status: pass ? 'PASS' : 'FAIL',
    vite_entry_points: entries.map(([key]) => key),
    first_screen: {
      method: 'Vite entry points plus transitive static imports; dynamic imports excluded',
      javascript: firstScreenJs,
      css: firstScreenCss,
      javascript_files: [...initialJs].map((file) => relative(actualDist, file)),
      css_files: [...initialCss].map((file) => relative(actualDist, file)),
    },
    full_build_output: {
      files: emitted.length,
      total_raw_bytes: emitted.reduce((total, file) => total + statSync(file).size, 0),
      javascript: fullJs,
      css: fullCss,
      other_files: otherFiles.length,
    },
  }
}

const apps = appIds.map(auditApp)
const passed = apps.every((app) => app.status === 'PASS')
const report = {
  schema_version: 1,
  status: passed ? 'PASS' : 'FAIL',
  measured_at: new Date().toISOString(),
  method:
    'gzip level 9 over emitted files; first-screen estimates follow the Vite static-import graph and exclude HTML, headers, and network transfer overhead',
  budgets,
  apps,
}

mkdirSync(dirname(reportPath), { recursive: true })
writeFileSync(reportPath, `${JSON.stringify(report, null, 2)}\n`)
for (const app of apps) {
  console.log(
    `${app.app}: first-screen JS ${app.first_screen.javascript.gzip_level_9_bytes} B, CSS ${app.first_screen.css.gzip_level_9_bytes} B; full output ${app.full_build_output.total_raw_bytes} B; ${app.status}`,
  )
}
console.log(`Report: ${relative(root, reportPath)}`)
if (!passed) process.exitCode = 1
