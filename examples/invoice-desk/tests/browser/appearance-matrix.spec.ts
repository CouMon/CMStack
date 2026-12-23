import { createHash } from 'node:crypto'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { expect, test, type Locator, type Page, type TestInfo } from '@playwright/test'

const themes = ['minimal', 'developer', 'future', 'enterprise', 'finance', 'studio'] as const
const modes = ['light', 'dark'] as const
const densities = ['compact', 'comfortable', 'spacious'] as const
const layouts = ['sidebar', 'topbar', 'rail', 'workspace', 'focus'] as const
const viewport = { width: 1280, height: 860 }

type Credentials = { username: string; password: string }
type AppearanceRecord = {
  theme: (typeof themes)[number]
  mode: (typeof modes)[number]
  density: (typeof densities)[number]
  layout: (typeof layouts)[number]
  geometry: {
    viewportWidth: number
    viewportHeight: number
    documentWidth: number
    documentHeight: number
    shellLeft: number | null
    shellTop: number | null
    shellRight: number | null
    shellWidth: number | null
    canvasColor: string
    canvasColorSupported: boolean
    contrast: {
      primaryOnCanvas: number
      primaryOnSurface: number
      secondaryOnSurface: number
      sidebarOnSidebar: number
    }
  }
  screenshot: { path: string; bytes: number; sha256: string }
}

function credentials(): Credentials {
  const path = process.env.CM_WEB_CREDENTIALS
  if (!path) throw new Error('CM_WEB_CREDENTIALS must point to a local synthetic credentials file.')
  const value: unknown = JSON.parse(readFileSync(path, 'utf8'))
  if (
    typeof value !== 'object' ||
    value === null ||
    typeof (value as Record<string, unknown>).username !== 'string' ||
    typeof (value as Record<string, unknown>).password !== 'string'
  ) {
    throw new Error('The synthetic credentials file must contain username and password strings.')
  }
  return value as Credentials
}

async function openAppearance(page: Page): Promise<Locator> {
  await page.getByRole('button', { name: 'Appearance', exact: true }).click()
  const drawer = page.getByRole('dialog', { name: 'Appearance', exact: true })
  await expect(drawer).toBeVisible()
  return drawer
}

async function closeAppearance(drawer: Locator) {
  await drawer.getByRole('button', { name: 'Done', exact: true }).click()
  await expect(drawer).toHaveCount(0)
}

async function login(page: Page) {
  const { username, password } = credentials()
  const session = page.waitForResponse((response) =>
    response.url().endsWith('/api/v1/auth/session'),
  )
  await page.goto('/')
  expect((await session).status()).toBe(401)
  await page.locator('#username').fill(username)
  await page.locator('#password').fill(password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByRole('main', { name: 'Invoice workspace' })).toBeVisible()
}

async function measure(page: Page) {
  return page.evaluate(() => {
    type Rgba = { red: number; green: number; blue: number; alpha: number }
    const parseColor = (value: string): Rgba => {
      const color = value.trim()
      const hex = /^#([\da-f]{3,8})$/i.exec(color)?.[1]
      if (hex) {
        const expanded =
          hex.length === 3 || hex.length === 4
            ? [...hex].map((channel) => `${channel}${channel}`).join('')
            : hex
        if (expanded.length === 6 || expanded.length === 8) {
          return {
            red: Number.parseInt(expanded.slice(0, 2), 16),
            green: Number.parseInt(expanded.slice(2, 4), 16),
            blue: Number.parseInt(expanded.slice(4, 6), 16),
            alpha: expanded.length === 8 ? Number.parseInt(expanded.slice(6, 8), 16) / 255 : 1,
          }
        }
      }
      const rgb =
        /^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*,\s*([\d.]+))?\s*\)$/i.exec(color)
      if (rgb) {
        return {
          red: Number(rgb[1]),
          green: Number(rgb[2]),
          blue: Number(rgb[3]),
          alpha: rgb[4] === undefined ? 1 : Number(rgb[4]),
        }
      }
      throw new Error(`Unsupported computed theme color: ${color}`)
    }
    const composite = (foreground: Rgba, background: Rgba): Rgba => {
      const alpha = foreground.alpha + background.alpha * (1 - foreground.alpha)
      if (alpha === 0) return { red: 0, green: 0, blue: 0, alpha: 0 }
      return {
        red:
          (foreground.red * foreground.alpha +
            background.red * background.alpha * (1 - foreground.alpha)) /
          alpha,
        green:
          (foreground.green * foreground.alpha +
            background.green * background.alpha * (1 - foreground.alpha)) /
          alpha,
        blue:
          (foreground.blue * foreground.alpha +
            background.blue * background.alpha * (1 - foreground.alpha)) /
          alpha,
        alpha,
      }
    }
    const luminance = ({ red, green, blue }: Rgba) => {
      const linearize = (channel: number) => {
        const normalized = channel / 255
        return normalized <= 0.04045 ? normalized / 12.92 : ((normalized + 0.055) / 1.055) ** 2.4
      }
      return 0.2126 * linearize(red) + 0.7152 * linearize(green) + 0.0722 * linearize(blue)
    }
    const contrast = (foreground: string, background: Rgba) => {
      const effectiveForeground = composite(parseColor(foreground), background)
      const foregroundLuminance = luminance(effectiveForeground)
      const backgroundLuminance = luminance(background)
      return (
        (Math.max(foregroundLuminance, backgroundLuminance) + 0.05) /
        (Math.min(foregroundLuminance, backgroundLuminance) + 0.05)
      )
    }
    const shell = document.querySelector('.cm-app-shell')
    const rect = shell?.getBoundingClientRect()
    const rootStyle = getComputedStyle(document.documentElement)
    const token = (name: string) => rootStyle.getPropertyValue(name).trim()
    const canvasColor = token('--cm-bg-canvas')
    const canvas = parseColor(canvasColor)
    const surface = composite(parseColor(token('--cm-bg-surface')), canvas)
    const sidebar = composite(parseColor(token('--cm-bg-sidebar')), canvas)
    return {
      viewportWidth: innerWidth,
      viewportHeight: innerHeight,
      documentWidth: document.documentElement.scrollWidth,
      documentHeight: document.documentElement.scrollHeight,
      shellLeft: rect ? Math.round(rect.left * 100) / 100 : null,
      shellTop: rect ? Math.round(rect.top * 100) / 100 : null,
      shellRight: rect ? Math.round(rect.right * 100) / 100 : null,
      shellWidth: rect ? Math.round(rect.width * 100) / 100 : null,
      canvasColor,
      canvasColorSupported: CSS.supports('color', canvasColor),
      contrast: {
        primaryOnCanvas: contrast(token('--cm-text-primary'), canvas),
        primaryOnSurface: contrast(token('--cm-text-primary'), surface),
        secondaryOnSurface: contrast(token('--cm-text-secondary'), surface),
        sidebarOnSidebar: contrast(token('--cm-text-sidebar'), sidebar),
      },
    }
  })
}

test('Invoice appearance matrix covers six themes, two modes, three densities and five layouts', async ({
  page,
}, testInfo: TestInfo) => {
  test.setTimeout(720_000)
  const evidenceDir = process.env.CM_WEB_EVIDENCE
  if (!evidenceDir) throw new Error('CM_WEB_EVIDENCE must point to this run’s evidence directory.')
  const outputDir = resolve(evidenceDir)
  mkdirSync(outputDir, { recursive: true })
  await page.setViewportSize(viewport)
  await login(page)
  await page.getByRole('link', { name: 'Invoices', exact: true }).click()
  await expect(page).toHaveURL(/\/invoices$/)
  await expect(page.getByRole('heading', { name: 'Invoice register', exact: true })).toBeVisible()
  const tableRegion = page.getByRole('region', { name: /Invoice register\..*scroll area/ })
  await expect(tableRegion.getByRole('table')).toBeVisible()

  const records: AppearanceRecord[] = []
  const manifestPath = join(outputDir, 'appearance-matrix.json')
  const themeCounts = {
    theme: themes.length,
    mode: modes.length,
    density: densities.length,
    layout: layouts.length,
  }
  expect(themeCounts.theme * themeCounts.mode * themeCounts.density * themeCounts.layout).toBe(180)

  for (const theme of themes) {
    for (const mode of modes) {
      for (const density of densities) {
        for (const layout of layouts) {
          const drawer = await openAppearance(page)
          const themeSelect = drawer.getByRole('combobox', { name: 'Theme Optional', exact: true })
          const modeSelect = drawer.getByRole('combobox', {
            name: 'Color mode Optional',
            exact: true,
          })
          const densitySelect = drawer.getByRole('combobox', {
            name: 'Density Optional',
            exact: true,
          })
          const layoutSelect = drawer.getByRole('combobox', {
            name: 'Layout Optional',
            exact: true,
          })
          await Promise.all(
            [themeSelect, modeSelect, densitySelect, layoutSelect].map((select) =>
              expect(select).toBeVisible({ timeout: 5_000 }),
            ),
          )
          await themeSelect.selectOption(theme)
          await modeSelect.selectOption(mode)
          await densitySelect.selectOption(density)
          await layoutSelect.selectOption(layout)

          const root = page.locator('html')
          await expect(root).toHaveAttribute('data-cm-theme', theme)
          await expect(root).toHaveAttribute('data-cm-mode', mode)
          await expect(root).toHaveAttribute('data-cm-density', density)
          await expect(root).toHaveAttribute('data-cm-layout', layout)
          await expect(page.locator('.cm-app-shell')).toHaveAttribute('data-layout', layout)
          await closeAppearance(drawer)
          await expect(
            page.getByRole('heading', { name: 'Invoice register', exact: true }),
          ).toBeVisible()

          const geometry = await measure(page)
          expect(
            geometry.canvasColor,
            `${theme}/${mode}/${density}/${layout} canvas token`,
          ).not.toBe('')
          expect(
            geometry.canvasColorSupported,
            `${theme}/${mode}/${density}/${layout} canvas color`,
          ).toBe(true)
          for (const [pair, ratio] of Object.entries(geometry.contrast)) {
            expect(
              ratio,
              `${theme}/${mode}/${density}/${layout} ${pair} contrast`,
            ).toBeGreaterThanOrEqual(4.5)
          }
          expect(
            geometry.documentWidth,
            `${theme}/${mode}/${density}/${layout} page width`,
          ).toBeLessThanOrEqual(viewport.width)
          expect(
            geometry.shellLeft,
            `${theme}/${mode}/${density}/${layout} shell left`,
          ).not.toBeNull()
          expect(
            geometry.shellTop,
            `${theme}/${mode}/${density}/${layout} shell top`,
          ).not.toBeNull()
          expect(
            geometry.shellRight,
            `${theme}/${mode}/${density}/${layout} shell right`,
          ).toBeLessThanOrEqual(viewport.width + 1)
          expect(
            geometry.shellWidth,
            `${theme}/${mode}/${density}/${layout} shell width`,
          ).toBeGreaterThan(0)

          const fileName = `matrix-${theme}-${mode}-${density}-${layout}-${viewport.width}x${viewport.height}.png`
          const screenshotPath = join(outputDir, fileName)
          await page.screenshot({ path: screenshotPath, fullPage: true, animations: 'disabled' })
          const image = readFileSync(screenshotPath)
          records.push({
            theme,
            mode,
            density,
            layout,
            geometry,
            screenshot: {
              path: fileName,
              bytes: image.byteLength,
              sha256: createHash('sha256').update(image).digest('hex'),
            },
          })
          writeFileSync(
            manifestPath,
            `${JSON.stringify({ schema_version: 1, route: '/invoices', viewport, expected_combinations: 180, counts: themeCounts, completed: records.length, combinations: records }, null, 2)}\n`,
            'utf8',
          )
        }
      }
    }
  }

  expect(records).toHaveLength(180)
  const matrix = readFileSync(manifestPath)
  await testInfo.attach('appearance-matrix.json', {
    body: matrix,
    contentType: 'application/json',
  })
})
