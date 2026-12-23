import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { copyFile, mkdtemp, mkdir, readFile, rm, writeFile } from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const fixture = path.join(path.dirname(fileURLToPath(import.meta.url)), 'fixture')
const app = path.join(repo, 'apps/reference/web')
const require = createRequire(path.join(app, 'package.json'))
const cmvueRequire = createRequire(path.join(repo, 'packages/cmvue/package.json'))
const { chromium } = require('@playwright/test')
const { createServer } = await import('vite')
const vue = (await import('@vitejs/plugin-vue')).default
const { cmStudio } = await import(
  pathToFileURL(path.join(repo, 'packages/cmvue/studio/vite.mjs'))
)

function pathToFileURL(file) {
  return new URL(`file://${file.replaceAll('\\', '/')}`)
}

const workspace = await mkdtemp(path.join(os.tmpdir(), 'cmstudio-workbench-'))
const screenshotDirectory = path.join(repo, 'reports/p2c-cmstudio/screenshots')
const browser = await chromium.launch({ headless: true })
let server
let context

try {
  await mkdir(path.join(workspace, 'web/src/pages'), { recursive: true })
  await mkdir(path.join(workspace, 'design'), { recursive: true })
  await mkdir(path.join(workspace, 'vendor'), { recursive: true })
  for (const [source, target] of [
    ['index.html', 'web/src/index.html'],
    ['main.js', 'web/src/main.js'],
    ['Page.vue', 'web/src/pages/Page.vue'],
  ]) {
    await writeFile(path.join(workspace, target), await readFile(path.join(fixture, source), 'utf8'))
  }
  await copyFile(
    path.join(repo, 'examples/cmstudio-preview/vendor/cmvue-ui-0.2.10.tgz'),
    path.join(workspace, 'vendor/cmvue-ui-0.2.10.tgz'),
  )
  await writeFile(
    path.join(workspace, 'web/package.json'),
    JSON.stringify({
      name: 'cmstudio-browser-fixture',
      private: true,
      dependencies: { '@cmvue/ui': 'file:../vendor/cmvue-ui-0.2.10.tgz' },
    }),
  )
  await writeFile(
    path.join(workspace, 'cmstack.toml'),
    '[frontend]\nsource = "web/src"\n[boundaries]\ndesign = ["design"]\n',
  )
  await writeFile(
    path.join(workspace, 'design/design-spec.json'),
    JSON.stringify({ status: 'approved', tokens: { primary: '#123456' } }),
  )

  server = await createServer({
    root: path.join(workspace, 'web/src'),
    configFile: false,
    plugins: [
      cmStudio({
        workspace,
        frontendSource: 'web/src',
        allowedPaths: ['web/src/pages'],
        entryFile: 'web/src/pages/Page.vue',
        vueModuleRoot: app,
        python: process.env.PYTHON || 'python',
      }),
      vue(),
    ],
    resolve: {
      alias: {
        vue: require.resolve('vue'),
        '@cmvue/ui/button': require.resolve('@cmvue/ui/button'),
        'reka-ui': cmvueRequire.resolve('reka-ui'),
      },
    },
    server: { host: '127.0.0.1', port: 0, strictPort: false },
    envDir: workspace,
  })
  await server.listen()
  const address = server.httpServer.address()
  const base = `http://127.0.0.1:${address.port}`
  context = await browser.newContext({ viewport: { width: 1440, height: 1000 } })
  const page = await context.newPage()
  await page.goto(`${base}/__cmstudio/`, { waitUntil: 'networkidle' })
  const workbench = page.locator('[data-testid="studio-route-workbench"]')
  await workbench.waitFor({ state: 'visible', timeout: 15000 })
  await mkdir(screenshotDirectory, { recursive: true })
  await page.screenshot({ path: path.join(screenshotDirectory, 'workbench-loaded.png'), fullPage: true })

  await page.locator('[data-action="load"]').click()
  const treeNode = page.locator('[data-node-id]').first()
  await treeNode.waitFor({ state: 'visible', timeout: 15000 })
  const nodeId = await treeNode.getAttribute('data-node-id')
  assert.ok(nodeId, 'component tree node should expose the source node ID')

  const canvasFrame = page.locator('iframe#cmstudio-canvas')
  await canvasFrame.waitFor({ state: 'visible' })
  const canvas = page.frameLocator('iframe#cmstudio-canvas')
  const canvasNode = canvas.locator(`[data-node-id="${nodeId}"]`)
  await canvasNode.waitFor({ state: 'visible', timeout: 15000 })
  await treeNode.click()
  await assert.doesNotReject(async () => canvasNode.waitFor({ state: 'visible' }))
  await canvasNode.click()
  assert.equal(await treeNode.getAttribute('aria-selected'), 'true')

  const registeredProps = page.locator('[data-testid="registered-props"]')
  await registeredProps.waitFor({ state: 'visible' })
  const variantProperty = page.locator('[data-property="component-prop:variant"]')
  await variantProperty.waitFor({ state: 'visible' })
  await variantProperty.fill('secondary')
  await page.locator('[data-action="preview"]').click()
  const diff = page.locator('pre[data-testid="diff"]')
  await diff.waitFor({ state: 'visible' })
  await page.waitForFunction(() => !document.querySelector('[data-action=apply]').disabled, null, { timeout: 15000 })
  assert.match(await diff.textContent(), /variant="secondary"/)
  await page.screenshot({ path: path.join(screenshotDirectory, 'workbench-registered-prop-diff.png'), fullPage: true })
  await page.locator('[data-action="apply"]').evaluate((element) => element.click())
  const sourcePath = path.join(workspace, 'web/src/pages/Page.vue')
  await canvas.locator('[data-variant="secondary"]').waitFor({ timeout: 15000 })
  assert.match(await readFile(sourcePath, 'utf8'), /variant="secondary"/)

  const textProperty = page.locator('[data-property="text"]')
  await textProperty.waitFor({ state: 'visible' })
  await textProperty.fill('Studio edited')
  await page.locator('[data-action="preview"]').click()
  await diff.waitFor({ state: 'visible' })
  await diff.getByText('Studio edited').waitFor()
  await page.screenshot({ path: path.join(screenshotDirectory, 'workbench-reviewed-diff.png'), fullPage: true })

  await page.locator('[data-action="apply"]').click()
  await canvas.getByRole('button', { name: 'Studio edited' }).waitFor({ timeout: 15000 })
  assert.match(await readFile(sourcePath, 'utf8'), /Studio edited/)
  await page.screenshot({ path: path.join(screenshotDirectory, 'workbench-applied-hmr.png'), fullPage: true })

  await page.reload({ waitUntil: 'networkidle' })
  await page.locator('[data-action="load"]').click()
  await page.frameLocator('iframe#cmstudio-canvas').getByRole('button', { name: 'Studio edited' }).waitFor({ timeout: 15000 })

  const selectedNode = page.locator(`[data-node-id="${nodeId}"]`)
  await selectedNode.click()
  await page.locator('[data-action="lock"]').click()
  await textProperty.fill('Should be blocked')
  await page.locator('[data-action="preview"]').click()
  const statusBar = page.locator('[data-testid="status"]')
  await page.waitForFunction(
    () => /locked lines|locked region|protected/i.test(document.querySelector('[data-testid=status]').textContent),
    null,
    { timeout: 10000 },
  )
  assert.match(await statusBar.textContent(), /locked lines|locked region|protected/i)
  assert.match(await readFile(sourcePath, 'utf8'), /Studio edited/)
  assert.doesNotMatch(await readFile(sourcePath, 'utf8'), /Should be blocked/)

  // Release the test lock before requesting a separately reviewed historical
  // rollback through the same Change Guard.
  const unlock = page.locator('[data-action="unlock"]')
  if (await unlock.count()) {
    await unlock.click()
  } else {
    await page.locator('[data-action="lock"]').click()
  }
  await page.locator('[data-tab="versions"]').click()
  const compareControl = page.locator('[data-action="compare-version"]:not([disabled])').first()
  await compareControl.waitFor({ state: 'visible', timeout: 10000 })
  await compareControl.click()
  await page.waitForFunction(
    () => document.querySelector('[data-testid=diff-status]').textContent.includes('历史版本比较'),
    null,
    { timeout: 10000 },
  )
  assert.match(await diff.textContent(), /Studio edited/)
  const rollbackControl = page.locator('[data-action="rollback"]').first()
  await rollbackControl.waitFor({ state: 'visible', timeout: 10000 })
  await rollbackControl.evaluate((element) => element.click())
  await diff.waitFor({ state: 'visible' })
  await page.waitForFunction(
    () => document.querySelector('[data-testid=status]').textContent.includes('回滚只生成审阅 Diff'),
    null,
    { timeout: 15000 },
  )
  assert.match(await diff.textContent(), /Save/)
  await page.screenshot({ path: path.join(screenshotDirectory, 'workbench-reviewed-rollback.png'), fullPage: true })
  await page.locator('[data-action="apply"]').click()
  await canvas.getByRole('button', { name: 'Save' }).waitFor({ timeout: 15000 })
  assert.match(await readFile(sourcePath, 'utf8'), />Save</)

  console.log(JSON.stringify({
    status: 'PASS',
    routeVisible: true,
    bidirectionalSelection: true,
    registeredComponentPropsReviewed: true,
    reviewedSourceEdit: true,
    browserObservedHmr: true,
    persistedAfterReload: true,
    lockedEditRejected: true,
    versionComparison: true,
    reviewedVersionRollback: true,
    screenshots: [
      'reports/p2c-cmstudio/screenshots/workbench-loaded.png',
      'reports/p2c-cmstudio/screenshots/workbench-registered-prop-diff.png',
      'reports/p2c-cmstudio/screenshots/workbench-reviewed-diff.png',
      'reports/p2c-cmstudio/screenshots/workbench-applied-hmr.png',
      'reports/p2c-cmstudio/screenshots/workbench-reviewed-rollback.png',
    ],
  }))
} finally {
  await context?.close()
  await server?.close()
  await browser.close()
  await rm(workspace, { recursive: true, force: true })
}
