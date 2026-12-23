import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'

const packageDir = resolve(dirname(fileURLToPath(import.meta.url)), '..')

test('theme token compiler emits all theme/mode palettes and independent density/layout axes', () => {
  const result = spawnSync(process.execPath, ['scripts/compile-theme-tokens.mjs'], {
    cwd: packageDir,
    encoding: 'utf8',
  })
  assert.equal(result.status, 0, result.stderr)
  const css = readFileSync(resolve(packageDir, 'src/theme.css'), 'utf8')
  for (const theme of ['minimal', 'developer', 'future', 'enterprise', 'finance', 'studio']) {
    for (const mode of ['light', 'dark']) {
      assert.match(css, new RegExp(`\\[data-cm-theme="${theme}"\\]\\[data-cm-mode="${mode}"\\]`))
    }
  }
  for (const density of ['compact', 'comfortable', 'spacious']) {
    assert.match(css, new RegExp(`\\[data-cm-density="${density}"\\]`))
  }
  for (const layout of ['sidebar', 'topbar', 'rail', 'workspace', 'focus']) {
    assert.match(css, new RegExp(`\\[data-cm-layout="${layout}"\\]`))
  }
  assert.match(css, /--cm-focus: var\(--cm-accent-brand\)/)
})

test('layout selectors scope to any theme target while preserving document-root behavior', () => {
  const css = readFileSync(resolve(packageDir, 'src/layout.css'), 'utf8')
  for (const layout of ['rail', 'workspace', 'topbar', 'focus']) {
    assert.match(css, new RegExp(`\\[data-cm-layout='${layout}'\\]\\s+\\.cm-app-shell`))
  }
  assert.doesNotMatch(css, /:root\[data-cm-layout=/)
})

test('theme runtime exports exactly 180 supported combinations', async () => {
  const { CM_THEME_COMBINATION_COUNT, enumerateCmThemeCombinations } =
    await import('../src/theme.ts')
  const combinations = enumerateCmThemeCombinations()
  assert.equal(CM_THEME_COMBINATION_COUNT, 180)
  assert.equal(combinations.length, 180)
  assert.equal(new Set(combinations.map((item) => Object.values(item).join('/'))).size, 180)
})

test('theme controller applies independent axes, follows system mode and persists preferences', async () => {
  const { createCmThemeController } = await import('../src/theme.ts')
  const values = new Map()
  const storage = {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
  }
  const target = { dataset: {} }
  let changed
  const colorScheme = {
    matches: true,
    addEventListener: (_name, callback) => (changed = callback),
    removeEventListener: () => {},
  }
  const controller = createCmThemeController({ target, storage, colorScheme })

  assert.equal(target.dataset.cmMode, 'dark')
  assert.equal(target.dataset.cmTheme, 'minimal')
  controller.setPreferences({ theme: 'finance', density: 'compact', layout: 'rail' })
  assert.equal(target.dataset.cmTheme, 'finance')
  assert.equal(target.dataset.cmDensity, 'compact')
  assert.equal(target.dataset.cmLayout, 'rail')
  assert.equal(JSON.parse(values.get('cmvue:preferences:v1')).layout, 'rail')

  colorScheme.matches = false
  changed()
  assert.equal(target.dataset.cmMode, 'light')
  controller.setPreferences({ mode: 'dark' })
  colorScheme.matches = true
  changed()
  assert.equal(target.dataset.cmMode, 'dark')
  controller.dispose()
})
