import { createRequire } from 'node:module'
import { existsSync } from 'node:fs'
import { gzipSync } from 'node:zlib'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { readdir, readFile, rm, mkdir, writeFile } from 'node:fs/promises'

const repository = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const workspace = path.join(repository, 'examples/cmstudio-preview')
const webRoot = path.join(workspace, 'web')
const sourceRoot = path.join(repository, 'packages/cmvue')
const referenceWeb = path.join(repository, 'apps/reference/web')
const outputRoot = path.join(repository, 'reports/p2c-cmstudio/production-dist')
const evidencePath = path.join(repository, 'reports/p2c-cmstudio/production-strip.json')
const require = createRequire(path.join(referenceWeb, 'package.json'))

const forbiddenMarkers = [
  '/__cmstudio',
  'data-cm-studio',
  'x-cmstudio-token',
  'createCMStudioClient',
  'workbench.mjs',
  'accepted-regions.json',
  '.cmstack/studio',
  'design-spec.json',
]

function result(status, fields = {}) {
  return { status, platform: process.platform, ...fields }
}

async function filesUnder(root) {
  const found = []
  async function walk(current) {
    for (const entry of await readdir(current, { withFileTypes: true })) {
      const target = path.join(current, entry.name)
      if (entry.isDirectory()) await walk(target)
      else found.push(target)
    }
  }
  if (existsSync(root)) await walk(root)
  return found
}

async function main() {
  if (process.platform !== 'win32') {
    return result('SKIP', { reason: 'Windows-only production verification' })
  }
  if (!existsSync(path.join(webRoot, 'package.json'))) {
    return result('SKIP', { reason: 'isolated CMStudio preview package is unavailable' })
  }

  let createBuilder
  let vue
  try {
    ;({ build: createBuilder } = await import(pathToFileURL(require.resolve('vite')).href))
    vue = (await import(pathToFileURL(require.resolve('@vitejs/plugin-vue')).href)).default
  } catch (error) {
    return result('SKIP', {
      reason: 'Vite production dependencies are unavailable',
      error: String(error?.message || error),
    })
  }

  const cmvuePackage = require(path.join(sourceRoot, 'package.json'))
  const aliases = Object.entries(cmvuePackage.exports)
    .filter(([, target]) => typeof target === 'string')
    .map(([specifier, target]) => ({
      find: `@cmvue/ui${specifier.slice(1)}`,
      replacement: path.resolve(sourceRoot, target),
    }))

  await rm(outputRoot, { recursive: true, force: true })
  await mkdir(path.dirname(evidencePath), { recursive: true })
  await createBuilder({
    configFile: false,
    root: webRoot,
    plugins: [vue()],
    resolve: {
      alias: [
        { find: /^vue$/, replacement: require.resolve('vue') },
        ...aliases,
      ],
      dedupe: ['vue'],
    },
    build: {
      outDir: outputRoot,
      emptyOutDir: true,
      sourcemap: false,
      minify: true,
    },
  })

  const emitted = (await filesUnder(outputRoot)).filter((file) => /\.(js|css)$/i.test(file))
  const assets = []
  let markerHits = []
  for (const file of emitted) {
    const content = await readFile(file)
    const text = content.toString('utf8')
    const hits = forbiddenMarkers.filter((marker) => text.includes(marker))
    markerHits = markerHits.concat(hits.map((marker) => ({ file: path.relative(repository, file), marker })))
    assets.push({
      file: path.relative(repository, file).replaceAll(path.sep, '/'),
      raw_bytes: content.length,
      gzip_bytes: gzipSync(content, { level: 9 }).length,
      kind: file.endsWith('.css') ? 'css' : 'js',
    })
  }
  const jsGzip = assets.filter((asset) => asset.kind === 'js').reduce((sum, asset) => sum + asset.gzip_bytes, 0)
  const cssGzip = assets.filter((asset) => asset.kind === 'css').reduce((sum, asset) => sum + asset.gzip_bytes, 0)
  const checks = {
    emitted_assets: emitted.length > 0,
    studio_markers_absent: markerHits.length === 0,
    js_gzip_under_120_kib: jsGzip <= 120 * 1024,
    css_gzip_under_25_kib: cssGzip <= 25 * 1024,
  }
  const evidence = result(Object.values(checks).every(Boolean) ? 'PASS' : 'FAIL', {
    build: 'vite production build without cmStudio plugin',
    output_directory: path.relative(repository, outputRoot).replaceAll(path.sep, '/'),
    assets,
    totals: {
      js_gzip_bytes: jsGzip,
      css_gzip_bytes: cssGzip,
      js_budget_bytes: 120 * 1024,
      css_budget_bytes: 25 * 1024,
    },
    forbidden_markers: forbiddenMarkers,
    marker_hits: markerHits,
    checks,
    skips: [],
  })
  await writeFile(evidencePath, `${JSON.stringify(evidence, null, 2)}\n`, 'utf8')
  return evidence
}

const evidence = await main()
console.log(JSON.stringify(evidence))
process.exitCode = evidence.status === 'PASS' ? 0 : evidence.status === 'SKIP' ? 2 : 1
