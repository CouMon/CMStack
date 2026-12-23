import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const themes = ['minimal', 'developer', 'future', 'enterprise', 'finance', 'studio'] as const
const modes = ['light', 'dark'] as const
const densities = ['compact', 'comfortable', 'spacious'] as const
const layouts = ['sidebar', 'topbar', 'rail', 'workspace', 'focus'] as const

type Credentials = { username: string; password: string }

function getCredentials(): Credentials | null {
  const path = process.env.CM_WEB_CREDENTIALS
  if (!path) return null

  try {
    const parsed: unknown = JSON.parse(readFileSync(resolve(path), 'utf8'))
    if (typeof parsed !== 'object' || parsed === null) return null
    const value = parsed as Record<string, unknown>
    if (typeof value.username !== 'string' || typeof value.password !== 'string') return null
    if (!value.username || !value.password) return null
    return { username: value.username, password: value.password }
  } catch {
    return null
  }
}

function isWindowsLoopback(urlValue: string | undefined): boolean {
  if (!urlValue) return false
  try {
    const url = new URL(urlValue)
    return url.protocol === 'http:' && ['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)
  } catch {
    return false
  }
}

test('System Admin Appearance applies all 180 theme combinations and tracks system color mode', async ({
  page,
  request,
}) => {
  test.skip(
    process.platform !== 'win32',
    'This acceptance test runs on Windows local development only.',
  )
  test.skip(
    !isWindowsLoopback(process.env.CM_WEB_URL),
    'Set CM_WEB_URL to the local Windows System Admin application.',
  )
  const credentials = getCredentials()
  test.skip(
    !credentials,
    'Set CM_WEB_CREDENTIALS to a development-only JSON file containing username and password.',
  )

  let ready = false
  try {
    ready = (await request.get('/health/ready', { timeout: 2000 })).status() === 200
  } catch {
    ready = false
  }
  test.skip(!ready, 'The local System Admin application is not ready or reachable.')

  await page.goto(process.env.CM_WEB_URL!)
  await expect(page.getByRole('heading', { name: 'Sign in', exact: true })).toBeVisible()
  await page.getByLabel('Username', { exact: true }).fill(credentials!.username)
  await page.getByLabel('Password', { exact: true }).fill(credentials!.password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Dashboard', exact: true })).toBeVisible()

  const appearance = page.getByText('Appearance', { exact: true })
  await appearance.click()
  const themeControl = page.getByLabel('Theme', { exact: true })
  const modeControl = page.getByLabel('Color mode', { exact: true })
  const densityControl = page.getByLabel('Density', { exact: true })
  const layoutControl = page.getByLabel('Layout', { exact: true })
  await expect(themeControl).toBeVisible()
  await expect(modeControl).toBeVisible()
  await expect(densityControl).toBeVisible()
  await expect(layoutControl).toBeVisible()

  const root = page.locator('html')
  const tested = new Set<string>()
  for (const theme of themes) {
    await themeControl.selectOption(theme)
    for (const mode of modes) {
      await modeControl.selectOption(mode)
      for (const density of densities) {
        await densityControl.selectOption(density)
        for (const layout of layouts) {
          await layoutControl.selectOption(layout)
          await expect(root).toHaveAttribute('data-cm-theme', theme)
          await expect(root).toHaveAttribute('data-cm-mode', mode)
          await expect(root).toHaveAttribute('data-cm-density', density)
          await expect(root).toHaveAttribute('data-cm-layout', layout)

          const canvasToken = await root.evaluate((element) => {
            const value = getComputedStyle(element).getPropertyValue('--cm-bg-canvas').trim()
            return { value, supported: CSS.supports('color', value) }
          })
          expect(
            canvasToken.value,
            `--cm-bg-canvas for ${theme}/${mode}/${density}/${layout}`,
          ).not.toBe('')
          expect(
            canvasToken.supported,
            `--cm-bg-canvas for ${theme}/${mode}/${density}/${layout}`,
          ).toBe(true)
          tested.add(`${theme}/${mode}/${density}/${layout}`)
        }
      }
    }
  }
  expect(tested.size).toBe(180)

  await modeControl.selectOption('system')
  await expect(root).toHaveAttribute('data-cm-mode-preference', 'system')
  await page.emulateMedia({ colorScheme: 'dark' })
  await expect(root).toHaveAttribute('data-cm-mode', 'dark')
  await page.emulateMedia({ colorScheme: 'light' })
  await expect(root).toHaveAttribute('data-cm-mode', 'light')
})
