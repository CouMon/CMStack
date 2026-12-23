import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { mkdtemp, mkdir, readFile, rm, writeFile } from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const fixture = path.join(path.dirname(fileURLToPath(import.meta.url)), 'fixture')
const app = path.join(repo, 'apps/reference/web')
const require = createRequire(path.join(app, 'package.json'))
const { chromium } = require('@playwright/test')
const { createServer } = require('vite')
const vue = require('@vitejs/plugin-vue').default
const { cmStudio } = await import(
  pathToFileURL(path.join(repo, 'packages/cmvue/studio/vite.mjs'))
)

function pathToFileURL(file) {
  return new URL(`file://${file.replaceAll('\\', '/')}`)
}

const workspace = await mkdtemp(path.join(os.tmpdir(), 'cmstudio-hmr-'))
const browser = await chromium.launch({ headless: true })
let server
try {
  await mkdir(path.join(workspace, 'web/src/pages'), { recursive: true })
  await mkdir(path.join(workspace, 'design'), { recursive: true })
  for (const file of ['index.html', 'main.js', 'Page.vue']) {
    const target = file === 'Page.vue' ? 'web/src/pages/Page.vue' : `web/src/${file}`
    await writeFile(
      path.join(workspace, target),
      await readFile(path.join(fixture, file)),
      'utf8',
    )
  }
  await writeFile(
    path.join(workspace, 'cmstack.toml'),
    '[frontend]\nsource = "web/src"\n[boundaries]\ndesign = ["design"]\n',
  )
  await writeFile(
    path.join(workspace, 'design/design-spec.json'),
    JSON.stringify({ status: 'approved', tokens: { primary: '#123456' } }),
  )

  const pythonPath = path.join(repo, 'packages/cmstack/src')
  const env = {
    ...process.env,
    PYTHONPATH: [pythonPath, process.env.PYTHONPATH].filter(Boolean).join(path.delimiter),
  }
  server = await createServer({
    root: path.join(workspace, 'web/src'),
    configFile: false,
    plugins: [
      cmStudio({
        workspace,
        frontendSource: 'web/src',
        allowedPaths: ['web/src/pages'],
        vueModuleRoot: app,
        python: process.env.PYTHON || 'python',
      }),
      vue(),
    ],
    resolve: { alias: { vue: require.resolve('vue') } },
    server: { host: '127.0.0.1', port: 0, strictPort: false },
    envDir: workspace,
  })
  await server.listen()

  const address = server.httpServer.address()
  const base = `http://127.0.0.1:${address.port}`
  const page = await browser.newPage()
  await page.goto(base)
  await page.getByRole('button', { name: 'Save' }).waitFor()
  const result = await page.evaluate(async () => {
    const { createCMStudioClient, token } = await import('/__cmstudio/client.mjs')
    const client = createCMStudioClient({ token })
    const found = await client.locate('web/src/pages/Page.vue')
    const button = found.elements.find((element) => element.tag === 'button')
    const preview = await client.preview(found.path, button.id, {
      kind: 'set_text',
      value: 'Saved',
    })
    const applied = await client.apply(preview.review_id, preview.new_sha256)
    return { path: found.path, review: Boolean(preview.diff), applied: applied.written, version: applied.version_id }
  })
  assert.equal(result.path, 'web/src/pages/Page.vue')
  assert.equal(result.review, true)
  assert.equal(result.applied, true)
  await page.getByRole('button', { name: 'Saved' }).waitFor({ timeout: 10000 })
  await page.reload()
  await page.getByRole('button', { name: 'Saved' }).waitFor({ timeout: 10000 })

  const state = JSON.parse(
    await readFile(path.join(workspace, '.cmstack/studio/state.json'), 'utf8'),
  )
  assert.equal(state.versions.length, 1)
  assert.equal(state.versions[0].id, result.version)
  const rollback = await page.evaluate(async (versionId) => {
    const { createCMStudioClient, token } = await import('/__cmstudio/client.mjs')
    const client = createCMStudioClient({ token })
    const preview = await client.rollback(versionId)
    return client.apply(preview.review_id, preview.new_sha256)
  }, result.version)
  assert.equal(rollback.written, true)
  await page.getByRole('button', { name: 'Save' }).waitFor({ timeout: 10000 })
  console.log(JSON.stringify({ status: 'PASS', browserObservedHmr: true, durableVersionAfterReload: true, guardedRollback: true }))
  await page.close()
} finally {
  await server?.close()
  await browser.close()
  await rm(workspace, { recursive: true, force: true })
}
