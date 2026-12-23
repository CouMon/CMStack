import { expect, test, type Page } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import { mkdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const credentialsPath = resolve(process.env.CM_WEB_CREDENTIALS ?? '.local/credentials.json')
const axes = {
  themes: ['minimal', 'developer', 'future', 'enterprise', 'finance', 'studio'],
  modes: ['light', 'dark'],
  densities: ['compact', 'comfortable', 'spacious'],
  layouts: ['sidebar', 'topbar', 'rail', 'workspace', 'focus'],
} as const

function readCredentials(): { username: string; password: string } | null {
  try {
    const value: unknown = JSON.parse(readFileSync(credentialsPath, 'utf8'))
    if (typeof value !== 'object' || value === null) return null
    const candidate = value as Record<string, unknown>
    if (typeof candidate.username !== 'string' || typeof candidate.password !== 'string')
      return null
    if (!candidate.username || !candidate.password) return null
    return { username: candidate.username, password: candidate.password }
  } catch {
    return null
  }
}

function localReferenceOrigin(baseURL: string | undefined): boolean {
  if (!baseURL) return false
  try {
    const url = new URL(baseURL)
    return url.protocol === 'http:' && ['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)
  } catch {
    return false
  }
}

async function login(page: Page) {
  const credentials = readCredentials()
  test.skip(
    !credentials,
    'Local test credentials are unavailable. Set CM_WEB_CREDENTIALS to a development-only credentials file.',
  )
  await page.getByLabel('Username', { exact: true }).fill(credentials!.username)
  await page.getByLabel('Password', { exact: true }).fill(credentials!.password)
  await page.getByLabel('Password', { exact: true }).press('Enter')
  await expect(page.getByRole('heading', { name: 'Your items', exact: true })).toBeVisible()
  await expect(page.locator('[data-cm-component="CmButton"]').first()).toBeVisible()
}

async function expectNoAxeViolations(page: Page, label: string) {
  const result = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'])
    .analyze()
  expect(result.violations, label).toEqual([])
}

test.beforeEach(async ({ page, request }, testInfo) => {
  test.skip(
    process.platform !== 'win32',
    'This CMVue acceptance suite is limited to Windows local development.',
  )
  const baseURL = testInfo.project.use.baseURL as string | undefined
  test.skip(
    !localReferenceOrigin(baseURL),
    'CM_WEB_URL must point to a Windows loopback reference application.',
  )

  try {
    const response = await request.get('/health/ready', { timeout: 2000 })
    test.skip(
      response.status() !== 200,
      'The local reference application is unavailable at /health/ready.',
    )
  } catch {
    test.skip(true, 'The local reference application is unavailable at /health/ready.')
  }

  await page.goto('/')
  await expect(page.locator('#app')).toBeVisible()
  await expect(page.locator('[data-cm-component="CmButton"]').first()).toBeVisible()
})

test('mounted CMVue login controls expose keyboard focus, invalid form state and accessible labels', async ({
  page,
}) => {
  await expect(page.getByRole('heading', { name: 'Sign in', exact: true })).toBeVisible()
  await expect(page.locator('[data-cm-component="CmField"]')).toHaveCount(2)
  const username = page.getByLabel('Username', { exact: true })
  const password = page.getByLabel('Password', { exact: true })
  const submit = page.getByRole('button', { name: 'Sign in', exact: true })

  await username.focus()
  await page.keyboard.press('Tab')
  await expect(password).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(submit).toBeFocused()
  await submit.press('Enter')
  await expect(username).toHaveAttribute('required', '')
  await expect(password).toHaveAttribute('required', '')
  expect(
    await page.locator('form').evaluate((form) => (form as HTMLFormElement).checkValidity()),
  ).toBe(false)
  await expectNoAxeViolations(page, 'reference sign-in')
})

test('authenticated CMVue buttons and fields support keyboard sign-in and responsive layouts', async ({
  page,
}) => {
  await login(page)
  await expect(page.locator('[data-cm-component="CmField"]')).toHaveCount(3)
  await expectNoAxeViolations(page, 'reference workspace')

  for (const width of [320, 390, 768, 1280]) {
    await page.setViewportSize({ width, height: 900 })
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      `horizontal overflow at ${width}px`,
    ).toBe(true)
  }

  const signOut = page.getByRole('button', { name: 'Sign out', exact: true })
  await signOut.focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'Sign in', exact: true })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Sign in', exact: true })).toBeVisible()
})

test('reference item form handles empty and maximum-length titles through real HTTP CRUD', async ({
  page,
}) => {
  await login(page)
  const titleField = page.getByLabel('Title', { exact: true })
  const descriptionField = page.getByLabel('Description', { exact: true })
  expect(await titleField.getAttribute('maxlength')).toBe('120')

  await titleField.fill('')
  await page.getByRole('button', { name: 'Save item', exact: true }).click()
  expect(
    await titleField.evaluate((input) => (input as HTMLInputElement).validity.valueMissing),
  ).toBe(true)

  const title = `CMVue browser boundary ${Date.now()} `.padEnd(120, 'x').slice(0, 120)
  await titleField.fill(title)
  await descriptionField.fill('Synthetic local browser acceptance record.')
  const createResponsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === 'POST' &&
      new URL(response.url()).pathname === '/api/v1/items',
  )
  await page.getByRole('button', { name: 'Save item', exact: true }).click()
  const createResponse = await createResponsePromise
  expect(createResponse.status()).toBe(201)
  const created = (await createResponse.json()) as { id: string }
  await expect(page.getByRole('status')).toHaveText('Item saved.')

  const editButton = page.getByRole('button', { name: `Edit ${title}`, exact: true })
  for (let pageIndex = 0; (await editButton.count()) === 0 && pageIndex < 10; pageIndex += 1) {
    const next = page.getByRole('button', { name: 'Next', exact: true })
    if (!(await next.isEnabled())) break
    const listResponse = page.waitForResponse(
      (response) =>
        response.request().method() === 'GET' &&
        new URL(response.url()).pathname === '/api/v1/items',
    )
    await next.click()
    await listResponse
  }
  await expect(editButton).toBeVisible()
  await editButton.click()
  await expect(titleField).toHaveValue(title)
  await descriptionField.fill('Updated synthetic local browser acceptance record.')
  const updateResponsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === 'PATCH' &&
      new URL(response.url()).pathname === `/api/v1/items/${created.id}`,
  )
  await page.getByRole('button', { name: 'Save item', exact: true }).click()
  expect((await updateResponsePromise).status()).toBe(200)

  await page.getByRole('button', { name: `Edit ${title}`, exact: true }).click()
  page.once('dialog', (dialog) => dialog.accept())
  const deleteResponsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === 'DELETE' &&
      new URL(response.url()).pathname === `/api/v1/items/${created.id}`,
  )
  await page.getByRole('button', { name: 'Delete item', exact: true }).click()
  expect((await deleteResponsePromise).status()).toBe(204)
  await expect(page.getByRole('status')).toHaveText('Item deleted.')
})

test('theme controls switch all 180 theme-mode-density-layout combinations and preserve system mode', async ({
  page,
}) => {
  await login(page)
  const theme = page.getByLabel('Theme', { exact: true })
  const mode = page.getByLabel('Mode', { exact: true })
  const density = page.getByLabel('Density', { exact: true })
  const layout = page.getByLabel('Layout', { exact: true })
  if (
    (await theme.count()) === 0 ||
    (await mode.count()) === 0 ||
    (await density.count()) === 0 ||
    (await layout.count()) === 0
  ) {
    test.skip(
      true,
      'Theme preference controls are not integrated into the live reference application.',
    )
  }
  await expect(theme).toBeVisible()
  await expect(mode).toBeVisible()
  await expect(density).toBeVisible()
  await expect(layout).toBeVisible()

  const root = page.locator('html')
  let tested = 0
  for (const themeValue of axes.themes) {
    await theme.selectOption(themeValue)
    for (const modeValue of axes.modes) {
      await mode.selectOption(modeValue)
      for (const densityValue of axes.densities) {
        await density.selectOption(densityValue)
        for (const layoutValue of axes.layouts) {
          await layout.selectOption(layoutValue)
          await expect(root).toHaveAttribute('data-cm-theme', themeValue)
          await expect(root).toHaveAttribute('data-cm-mode', modeValue)
          await expect(root).toHaveAttribute('data-cm-density', densityValue)
          await expect(root).toHaveAttribute('data-cm-layout', layoutValue)
          tested += 1
        }
      }
    }
    await expectNoAxeViolations(page, `theme ${themeValue}`)
  }
  expect(tested).toBe(180)

  await mode.selectOption('system')
  await expect(root).toHaveAttribute('data-cm-mode-preference', 'system')
  const resolvedMode = await page.evaluate(() =>
    window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light',
  )
  await expect(root).toHaveAttribute('data-cm-mode', resolvedMode)
})

test('integrated CMVue data table supports search, sorting and keyboard pagination', async ({
  page,
}) => {
  await login(page)
  const table = page.locator('[data-cm-component="CmDataTable"]')
  if ((await table.count()) === 0) {
    test.skip(true, 'CmDataTable is not mounted in the live reference application yet.')
  }
  await expect(table).toHaveCount(1)
  const search = table.getByRole('searchbox', { name: /search/i })
  await expect(search).toBeVisible()
  const bodyRows = table.locator('tbody tr')
  await search.fill(`cmvue-no-match-${Date.now()}`)
  await expect(bodyRows).toHaveCount(0)
  await search.clear()

  const sortButton = table.locator('thead button').first()
  await expect(sortButton).toBeVisible()
  const sortHeader = sortButton.locator('xpath=ancestor::th[1]')
  const initialSort = await sortHeader.getAttribute('aria-sort')
  expect(['none', 'ascending', 'descending']).toContain(initialSort)
  const expectedSort = initialSort === 'ascending' ? 'descending' : 'ascending'
  await sortButton.focus()
  await page.keyboard.press('Enter')
  await expect(sortHeader).toHaveAttribute('aria-sort', expectedSort)

  const previous = table.getByRole('button', { name: /previous page/i })
  const next = table.getByRole('button', { name: /next page/i })
  await expect(previous).toBeVisible()
  await expect(next).toBeVisible()
  if (await next.isEnabled()) {
    await next.focus()
    await page.keyboard.press('Enter')
    await expect(previous).toBeEnabled()
    await previous.focus()
    await page.keyboard.press('Enter')
  }
  await expectNoAxeViolations(page, 'CMVue data table')
})

test('captures authenticated reference workspace at target viewports', async ({ page }) => {
  await login(page)
  const outputDirectory = resolve('reports/p2b-cmvue')
  mkdirSync(outputDirectory, { recursive: true })
  const runId = `${new Date().toISOString().replace(/[:.]/g, '-')}-${process.pid}`

  for (const width of [390, 768, 1280]) {
    await page.setViewportSize({ width, height: 900 })
    await expect(page.getByRole('heading', { name: 'Your items', exact: true })).toBeVisible()
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      `horizontal overflow at ${width}px`,
    ).toBe(true)
    await page.screenshot({
      path: resolve(outputDirectory, `cmvue-authenticated-viewport-${width}-${runId}.png`),
      fullPage: true,
      animations: 'disabled',
    })
  }
})
