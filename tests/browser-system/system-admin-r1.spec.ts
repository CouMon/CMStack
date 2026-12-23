import { expect, test, type BrowserContext, type Locator, type Page } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import { mkdirSync, writeFileSync } from 'node:fs'

const evidence = process.env.CM_WEB_EVIDENCE ?? 'reports/p2b-r1/system-admin'
const username = process.env.CM_WEB_USERNAME ?? 'r1-admin'
const password = process.env.CM_WEB_PASSWORD ?? 'R1-Synthetic-Admin-Password!'
const prefix = `r1-${Date.now()}`
const viewportCases = [
  { name: '1920x1080', width: 1920, height: 1080 },
  { name: '1440x900', width: 1440, height: 900 },
  { name: '1280x800', width: 1280, height: 800 },
  { name: '768x1024', width: 768, height: 1024 },
  { name: '390x844', width: 390, height: 844 },
] as const
const layouts = ['sidebar', 'topbar', 'rail', 'workspace', 'focus'] as const
const modes = ['light', 'dark'] as const
const densities = ['compact', 'comfortable', 'spacious'] as const
const themes = ['minimal', 'developer', 'future', 'enterprise', 'finance', 'studio'] as const
const modules = [
  { label: 'Users', path: '/system/users' },
  { label: 'Roles and permissions', path: '/system/rbac' },
  { label: 'Menus', path: '/system/menus' },
  { label: 'System configuration', path: '/system/configuration' },
  { label: 'Data dictionaries', path: '/system/dictionaries' },
  { label: 'Operation audit', path: '/system/audit' },
] as const

type ManagedUser = { id: string; username: string }

function field(page: Page | Locator, label: string): Locator {
  const escaped = label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  return page.getByLabel(new RegExp(`^${escaped}(?:\\s*\\*|\\s+Optional)?$`))
}

async function login(page: Page, name = username, secret = password) {
  await page.goto('/')
  await field(page, 'Username').fill(name)
  await field(page, 'Password').fill(secret)
  const response = page.waitForResponse(
    (item) =>
      item.request().method() === 'POST' && new URL(item.url()).pathname === '/api/v1/auth/login',
  )
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  const result = await response
  expect(result.status()).toBe(200)
  await expect(page.getByRole('heading', { name: 'Dashboard', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Sign out', exact: true })).toBeEnabled()
}

async function goToModule(page: Page, label: string, path: string) {
  const link = page.getByRole('link', { name: label, exact: true })
  const menuButton = page.getByRole('button', { name: 'Menu', exact: true })
  if (await menuButton.isVisible().catch(() => false)) {
    await menuButton.click()
    const mobileNavigation = page.getByRole('dialog', {
      name: 'System administration navigation',
    })
    await expect(mobileNavigation).toBeVisible()
    await mobileNavigation.getByRole('link', { name: label, exact: true }).click()
    await expect(mobileNavigation).toHaveCount(0)
    await expect(page.locator('[data-cm-component="CmAppShell"]')).not.toHaveAttribute(
      'data-sidebar-open',
      'true',
    )
    await page.locator('.cm-app-shell__sidebar').evaluate(async (element) => {
      await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()))
      await Promise.all(
        element.getAnimations().map((animation) => animation.finished.catch(() => {})),
      )
    })
  } else if (await link.isVisible().catch(() => false)) {
    await link.click()
  } else {
    throw new Error(`Navigation entry for ${label} is not visible in the active layout`)
  }
  await expect(page).toHaveURL(new RegExp(`${path.replaceAll('/', '\\/')}$`))
  await expect(page.getByRole('heading', { name: label, level: 1, exact: true })).toBeVisible()
}

async function saveAndAssert(page: Page, name: string, method: string, pathname: string) {
  const pending = page.waitForResponse(
    (response) =>
      response.request().method() === method && new URL(response.url()).pathname === pathname,
  )
  await page.getByRole('button', { name, exact: true }).click()
  const response = await pending
  expect(response.status(), `${method} ${pathname}`).toBeLessThan(300)
  return response.status() === 204 ? null : response.json()
}

async function checkNoHorizontalPageOverflow(page: Page, label: string) {
  const dimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    document: document.documentElement.scrollWidth,
    body: document.body.scrollWidth,
  }))
  expect(
    dimensions.document,
    `${label}: document ${JSON.stringify(dimensions)}`,
  ).toBeLessThanOrEqual(dimensions.viewport)
  expect(dimensions.body, `${label}: body ${JSON.stringify(dimensions)}`).toBeLessThanOrEqual(
    dimensions.viewport,
  )
  return dimensions
}

async function wheelScroll(
  page: Page,
  target: Locator,
  deltaX: number,
  deltaY: number,
  pointerTarget = target,
) {
  await pointerTarget.hover()
  await page.mouse.wheel(deltaX, deltaY)
}

async function expectDrawer(page: Page, title: string): Promise<Locator> {
  const drawer = page.getByRole('dialog', { name: title })
  await expect(drawer).toBeVisible()
  await expect
    .poll(() => drawer.evaluate((element) => element.contains(document.activeElement)))
    .toBe(true)
  return drawer
}

async function setSwitch(page: Page, label: string, checked: boolean) {
  const control = page.getByRole('switch', { name: label, exact: true })
  if ((await control.getAttribute('aria-checked')) !== String(checked)) await control.click()
  await expect(control).toHaveAttribute('aria-checked', String(checked))
}

async function auditCurrentPage(page: Page, label: string) {
  const violations = (
    await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze()
  ).violations
  expect(violations, `axe violations on ${label}`).toEqual([])
}

async function expectDashboard(page: Page, role: string, moduleLabels: readonly string[]) {
  await page.goto('/dashboard')
  await expect(
    page.getByRole('heading', { name: 'Workspace at a glance', exact: true }),
  ).toBeVisible()
  await expect(page.locator('.overview-role strong')).toHaveText(role)
  const summary = page.locator('.overview-summary')
  await expect(summary).toContainText('Available modules')
  await expect(summary).toContainText(String(moduleLabels.length))

  const links = page.locator('.overview-link')
  await expect(links).toHaveCount(moduleLabels.length)
  if (moduleLabels.length === 0) {
    await expect(page.locator('.overview-empty')).toContainText('No modules are available')
    return
  }

  for (const label of moduleLabels) {
    const item = links.filter({ has: page.getByText(label, { exact: true }) })
    await expect(item).toHaveCount(1)
    await expect(item.locator('.overview-link__action')).toContainText('Open')
    const expectedModule = modules.find((module) => module.label === label)
    expect(expectedModule).toBeDefined()
    if (!expectedModule) throw new Error(`No route is defined for ${label}`)
    await expect(item).toHaveAttribute('href', expectedModule.path)
  }
}

test('System Admin R1 real HTTP and keyboard flows', async ({ page, browser }) => {
  test.setTimeout(180_000)
  mkdirSync(evidence, { recursive: true })

  await page.goto('/')
  await field(page, 'Username').fill(username)
  await field(page, 'Password').fill('Wrong-R1-Synthetic-Password!')
  const rejectedLogin = page.waitForResponse(
    (response) =>
      response.request().method() === 'POST' &&
      new URL(response.url()).pathname === '/api/v1/auth/login',
  )
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  expect((await rejectedLogin).status()).toBe(401)
  await expect(page.getByRole('alert')).toBeVisible()

  await login(page)
  const adminModules = modules.map((module) => module.label)
  await expectDashboard(page, 'admin', adminModules)
  const configurationLink = page.locator('.overview-link').filter({
    has: page.getByText('System configuration', { exact: true }),
  })
  await configurationLink.click()
  await expect(page).toHaveURL(/\/system\/configuration$/)
  await expect(
    page.getByRole('heading', { name: 'System configuration', level: 1, exact: true }),
  ).toBeVisible()
  await goToModule(page, 'Users', '/system/users')

  const newUserButton = page.getByRole('button', { name: 'New user', exact: true })
  await newUserButton.click()
  let drawer = await expectDrawer(page, 'Create user')
  await page.keyboard.press('Escape')
  await expect(drawer).toBeHidden()
  await expect(newUserButton).toBeFocused()

  await newUserButton.click()
  drawer = await expectDrawer(page, 'Create user')
  await field(drawer, 'Username').fill(`${prefix}-reader`)
  await drawer.getByLabel('Display name').fill('R1 synthetic reader')
  const initialPassword = 'R1-Synthetic-Reader-Password!'
  await field(drawer, 'Initial password').fill('short')
  expect(
    await field(drawer, 'Initial password').evaluate(
      (element) => (element as HTMLInputElement).validity.valid,
    ),
  ).toBe(false)
  await field(drawer, 'Initial password').fill(initialPassword)
  const created = (await saveAndAssert(
    page,
    'Save user',
    'POST',
    '/api/v1/system/users',
  )) as ManagedUser
  expect(created.id).toBeTruthy()
  await expect(drawer).toBeHidden()
  await expect(page.getByRole('status').filter({ hasText: 'User saved.' })).toBeVisible()
  await expect(newUserButton).toBeFocused()
  const successToast = page.getByRole('status').filter({ hasText: 'User saved.' })
  const toastGeometry = await successToast.evaluate((element) => {
    const rect = element.getBoundingClientRect()
    return {
      position: getComputedStyle(element.closest('[data-cm-toast-viewport]') ?? element).position,
      left: rect.left,
      right: rect.right,
      top: rect.top,
      bottom: rect.bottom,
      width: rect.width,
      height: rect.height,
      viewportWidth: innerWidth,
      viewportHeight: innerHeight,
    }
  })
  expect(toastGeometry.position).toBe('fixed')
  expect(toastGeometry.left).toBeGreaterThanOrEqual(0)
  expect(toastGeometry.right).toBeLessThanOrEqual(toastGeometry.viewportWidth)
  expect(toastGeometry.top).toBeGreaterThanOrEqual(0)
  expect(toastGeometry.bottom).toBeLessThanOrEqual(toastGeometry.viewportHeight)
  await page.getByRole('button', { name: 'Dismiss notification', exact: true }).focus()
  await page.keyboard.press('Enter')
  await expect(successToast).toHaveCount(0)

  const editUserButton = page.getByRole('button', {
    name: `Edit ${created.username}`,
    exact: true,
  })
  await editUserButton.click()
  drawer = await expectDrawer(page, 'Edit user')
  await expect(drawer.getByLabel('Display name')).toHaveValue('R1 synthetic reader')
  await drawer.getByLabel('Display name').fill('Edited R1 reader')
  await saveAndAssert(page, 'Save user', 'PATCH', `/api/v1/system/users/${created.id}`)
  await expect(drawer).toBeHidden()
  await expect(page.getByRole('status').filter({ hasText: 'User saved.' })).toBeVisible()

  await page.getByRole('button', { name: `Edit ${created.username}`, exact: true }).click()
  drawer = await expectDrawer(page, 'Edit user')
  await drawer.getByRole('button', { name: 'Close panel', exact: true }).click()
  await expect(drawer).toBeHidden()
  await expect(editUserButton).toBeFocused()
  await editUserButton.click()
  drawer = await expectDrawer(page, 'Edit user')
  const resetPassword = `${initialPassword}Changed`
  await field(drawer, 'New password').fill(resetPassword)
  await saveAndAssert(
    page,
    'Reset password',
    'POST',
    `/api/v1/system/users/${created.id}/reset-password`,
  )
  await expect(
    page.getByRole('status').filter({ hasText: 'Password reset and sessions revoked.' }),
  ).toBeVisible()
  await expect(drawer).toBeVisible()

  const readerContext: BrowserContext = await browser.newContext({
    baseURL: process.env.CM_WEB_URL,
    ignoreHTTPSErrors: true,
  })
  const reader = await readerContext.newPage()
  await login(reader, created.username, resetPassword)
  const sessionStatus = () => reader.request.get('/api/v1/auth/session').then((res) => res.status())
  expect(await sessionStatus()).toBe(200)
  await expectDashboard(reader, 'user', [])

  await page.screenshot({ path: `${evidence}/toast-drawer-overlap.png`, fullPage: true })
  await page.getByRole('button', { name: 'Dismiss notification', exact: true }).click()
  await drawer.getByRole('button', { name: 'Close panel', exact: true }).click()
  await expect(drawer).toBeHidden()
  await goToModule(page, 'Roles and permissions', '/system/rbac')
  await page.getByRole('textbox', { name: 'Role name', exact: true }).fill(`${prefix}-users-reader`)
  const userRole = (await saveAndAssert(
    page,
    'Save role',
    'POST',
    '/api/v1/system/rbac/roles',
  )) as { id: string }
  await page.getByRole('checkbox', { name: 'users.read', exact: true }).check()
  await saveAndAssert(
    page,
    'Apply permissions',
    'PUT',
    `/api/v1/system/rbac/roles/${userRole.id}/permissions`,
  )

  await page.getByRole('button', { name: 'New role', exact: true }).click()
  await page
    .getByRole('textbox', { name: 'Role name', exact: true })
    .fill(`${prefix}-dictionary-reader`)
  const dictionaryRole = (await saveAndAssert(
    page,
    'Save role',
    'POST',
    '/api/v1/system/rbac/roles',
  )) as { id: string }
  await page.getByRole('checkbox', { name: 'dictionaries.read', exact: true }).check()
  await saveAndAssert(
    page,
    'Apply permissions',
    'PUT',
    `/api/v1/system/rbac/roles/${dictionaryRole.id}/permissions`,
  )

  await field(page, 'User ID').fill(created.id)
  const userBindings = page.waitForResponse(
    (response) =>
      response.request().method() === 'GET' &&
      new URL(response.url()).pathname === `/api/v1/system/rbac/users/${created.id}/roles`,
  )
  await page.getByRole('button', { name: 'Load bindings', exact: true }).click()
  expect((await userBindings).status()).toBe(200)
  await expect(
    page.getByRole('checkbox', { name: `${prefix}-users-reader`, exact: true }),
  ).toBeVisible()
  await page.getByRole('checkbox', { name: `${prefix}-users-reader`, exact: true }).check()
  await page.getByRole('checkbox', { name: `${prefix}-dictionary-reader`, exact: true }).check()
  await saveAndAssert(
    page,
    'Apply user roles',
    'PUT',
    `/api/v1/system/rbac/users/${created.id}/roles`,
  )
  await field(page, 'User ID').fill(created.id)
  await page.getByRole('button', { name: 'Load bindings', exact: true }).click()
  await expect(
    page.getByRole('checkbox', { name: `${prefix}-users-reader`, exact: true }),
  ).toBeChecked()
  await expect(
    page.getByRole('checkbox', { name: `${prefix}-dictionary-reader`, exact: true }),
  ).toBeChecked()
  await page.getByRole('checkbox', { name: `${prefix}-users-reader`, exact: true }).uncheck()
  await saveAndAssert(
    page,
    'Apply user roles',
    'PUT',
    `/api/v1/system/rbac/users/${created.id}/roles`,
  )
  await expect(
    page.getByRole('checkbox', { name: `${prefix}-users-reader`, exact: true }),
  ).not.toBeChecked()
  await expect(
    page.getByRole('checkbox', { name: `${prefix}-dictionary-reader`, exact: true }),
  ).toBeChecked()
  await page.getByRole('checkbox', { name: `${prefix}-users-reader`, exact: true }).check()
  await saveAndAssert(
    page,
    'Apply user roles',
    'PUT',
    `/api/v1/system/rbac/users/${created.id}/roles`,
  )
  await reader.getByRole('button', { name: 'Refresh navigation', exact: true }).click()
  await expect(reader.getByRole('link', { name: 'Users', exact: true })).toBeVisible()
  await expect(reader.getByRole('link', { name: 'Data dictionaries', exact: true })).toBeVisible()
  await expectDashboard(reader, 'user', ['Users', 'Data dictionaries'])
  const readerDictionaryLink = reader.locator('.overview-link').filter({
    has: reader.getByText('Data dictionaries', { exact: true }),
  })
  await readerDictionaryLink.click()
  await expect(reader).toHaveURL(/\/system\/dictionaries$/)
  await expect(
    reader.getByRole('link', { name: 'Roles and permissions', exact: true }),
  ).toHaveCount(0)
  expect((await reader.request.get('/api/v1/system/rbac/roles')).status()).toBe(403)

  await page.getByRole('button', { name: `Edit ${prefix}-users-reader`, exact: true }).click()
  await expect(page.getByRole('checkbox', { name: 'users.read', exact: true })).toBeChecked()
  await page.getByRole('checkbox', { name: 'users.read', exact: true }).uncheck()
  await saveAndAssert(
    page,
    'Apply permissions',
    'PUT',
    `/api/v1/system/rbac/roles/${userRole.id}/permissions`,
  )
  await expect(
    reader.getByRole('button', { name: 'Refresh navigation', exact: true }),
  ).toBeVisible()
  expect((await reader.request.get('/api/v1/system/users')).status()).toBe(403)
  await reader.getByRole('button', { name: 'Refresh navigation', exact: true }).click()
  await expect(reader.getByRole('link', { name: 'Users', exact: true })).toHaveCount(0)

  await page.getByRole('button', { name: `Edit ${prefix}-users-reader`, exact: true }).click()
  await page.getByRole('checkbox', { name: 'users.read', exact: true }).check()
  await saveAndAssert(
    page,
    'Apply permissions',
    'PUT',
    `/api/v1/system/rbac/roles/${userRole.id}/permissions`,
  )
  await page.getByRole('button', { name: `Edit ${prefix}-users-reader`, exact: true }).click()
  await page.getByRole('checkbox', { name: 'Enabled', exact: true }).uncheck()
  await saveAndAssert(page, 'Save role', 'PATCH', `/api/v1/system/rbac/roles/${userRole.id}`)
  await reader.getByRole('button', { name: 'Refresh navigation', exact: true }).click()
  expect((await reader.request.get('/api/v1/system/users')).status()).toBe(403)
  await expectDashboard(reader, 'user', ['Data dictionaries'])
  await expect(
    reader.locator('.overview-link').filter({
      has: reader.getByText('Users', { exact: true }),
    }),
  ).toHaveCount(0)
  await page.getByRole('button', { name: `Edit ${prefix}-users-reader`, exact: true }).click()
  await page.getByRole('checkbox', { name: 'Enabled', exact: true }).check()
  await saveAndAssert(page, 'Save role', 'PATCH', `/api/v1/system/rbac/roles/${userRole.id}`)
  await reader.getByRole('button', { name: 'Refresh navigation', exact: true }).click()
  expect((await reader.request.get('/api/v1/system/users')).status()).toBe(200)
  await expectDashboard(reader, 'user', ['Users', 'Data dictionaries'])
  const readerUsersLink = reader.locator('.overview-link').filter({
    has: reader.getByText('Users', { exact: true }),
  })
  await readerUsersLink.click()
  await expect(reader).toHaveURL(/\/system\/users$/)
  await expect(reader.getByRole('heading', { name: 'Users', level: 1, exact: true })).toBeVisible()
  await expect(reader.getByRole('row', { name: new RegExp(created.username) })).toBeVisible()
  await expect(
    reader.getByRole('link', { name: 'Roles and permissions', exact: true }),
  ).toHaveCount(0)
  await reader.goto('/dashboard')
  await expectDashboard(reader, 'user', ['Users', 'Data dictionaries'])

  await goToModule(page, 'Users', '/system/users')
  await page.getByRole('button', { name: `Edit ${created.username}`, exact: true }).click()
  drawer = await expectDrawer(page, 'Edit user')
  await saveAndAssert(
    page,
    'Revoke sessions',
    'POST',
    `/api/v1/system/users/${created.id}/revoke-sessions`,
  )
  expect(await sessionStatus()).toBe(401)
  await login(reader, created.username, resetPassword)
  expect(await sessionStatus()).toBe(200)
  await field(drawer, 'New password').fill(`${resetPassword}Again`)
  await saveAndAssert(
    page,
    'Reset password',
    'POST',
    `/api/v1/system/users/${created.id}/reset-password`,
  )
  expect(await sessionStatus()).toBe(401)

  await readerContext.close()
  await drawer.getByRole('checkbox', { name: 'Disabled', exact: true }).check()
  await saveAndAssert(page, 'Save user', 'PATCH', `/api/v1/system/users/${created.id}`)
  expect((await page.request.get('/api/v1/system/users')).status()).toBe(200)
  const secondContext = await browser.newContext({ baseURL: process.env.CM_WEB_URL })
  const disabledUser = await secondContext.newPage()
  const disabledLogin = disabledUser.waitForResponse(
    (response) =>
      response.request().method() === 'POST' &&
      new URL(response.url()).pathname === '/api/v1/auth/login',
  )
  await disabledUser.goto('/')
  await field(disabledUser, 'Username').fill(created.username)
  await field(disabledUser, 'Password').fill(`${resetPassword}Again`)
  await disabledUser.getByRole('button', { name: 'Sign in', exact: true }).click()
  expect((await disabledLogin).status()).toBe(401)
  await secondContext.close()

  await goToModule(page, 'Menus', '/system/menus')
  const menuResponse = await page.request.get('/api/v1/system/menus/manage')
  expect(menuResponse.status()).toBe(200)
  const menusBefore = (await menuResponse.json()) as {
    name: string
    label: string
    order: number
    enabled: boolean
  }[]
  const configurationMenu = menusBefore.find((menu) => menu.name === 'configuration')
  expect(configurationMenu).toBeTruthy()
  await page.getByRole('button', { name: 'Edit configuration', exact: true }).click()
  await field(page, 'Menu label').fill('R1 Settings')
  await field(page, 'Menu order').fill('-999')
  await setSwitch(page, 'Visible', false)
  await saveAndAssert(page, 'Save menu', 'PUT', '/api/v1/system/menus/configuration')
  const hiddenMenu = await page.request.get('/api/v1/system/menus/manage')
  const hiddenConfiguration = ((await hiddenMenu.json()) as typeof menusBefore).find(
    (menu) => menu.name === 'configuration',
  )
  expect(hiddenConfiguration).toMatchObject({ label: 'R1 Settings', order: -999, enabled: false })
  await page.getByRole('button', { name: 'Refresh navigation', exact: true }).click()
  await expect(page.getByRole('link', { name: 'R1 Settings', exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: 'Edit configuration', exact: true }).click()
  await setSwitch(page, 'Visible', true)
  await field(page, 'Menu label').fill('System configuration')
  await field(page, 'Menu order').fill(String(configurationMenu!.order))
  await saveAndAssert(page, 'Save menu', 'PUT', '/api/v1/system/menus/configuration')
  const restoredMenus = await page.request.get('/api/v1/system/menus/manage')
  const restoredConfiguration = ((await restoredMenus.json()) as typeof menusBefore).find(
    (menu) => menu.name === 'configuration',
  )
  expect(restoredConfiguration).toMatchObject({
    label: 'System configuration',
    order: configurationMenu!.order,
    enabled: true,
  })
  const restoredNavigation = page.waitForResponse(
    (response) =>
      response.request().method() === 'GET' &&
      new URL(response.url()).pathname === '/api/v1/system/menus',
  )
  await page.getByRole('button', { name: 'Refresh navigation', exact: true }).click()
  expect((await restoredNavigation).status()).toBe(200)
  await expect(page.getByRole('link', { name: 'System configuration', exact: true })).toBeVisible()
  await goToModule(page, 'System configuration', '/system/configuration')

  await page.getByRole('button', { name: 'New setting', exact: true }).click()
  await field(page, 'Setting key').fill(`${prefix}.count`)
  await field(page, 'Category').fill('browser-r1')
  await page.getByRole('combobox', { name: 'Value type', exact: true }).selectOption('integer')
  await field(page, 'Setting value').fill('12')
  await saveAndAssert(page, 'Save setting', 'POST', '/api/v1/system/configuration')
  await page.getByRole('button', { name: `Edit ${prefix}.count`, exact: true }).click()
  await field(page, 'Setting value').fill('"invalid-integer"')
  const invalidSetting = page.waitForResponse(
    (response) =>
      response.request().method() === 'PUT' &&
      new URL(response.url()).pathname === `/api/v1/system/configuration/${prefix}.count`,
  )
  await page.getByRole('button', { name: 'Save setting', exact: true }).click()
  expect((await invalidSetting).status()).toBe(422)
  await expect(page.getByRole('alert')).toContainText('declared type')
  await field(page, 'Setting value').fill('15')
  await saveAndAssert(page, 'Save setting', 'PUT', `/api/v1/system/configuration/${prefix}.count`)
  await saveAndAssert(
    page,
    'Restore default',
    'POST',
    `/api/v1/system/configuration/${prefix}.count/reset`,
  )
  await expect(field(page, 'Setting value')).toHaveValue('12')

  await page.getByRole('button', { name: 'New setting', exact: true }).click()
  await field(page, 'Setting key').fill(`${prefix}.secret`)
  await setSwitch(page, 'Sensitive environment reference', true)
  await field(page, 'Environment reference').fill('APP_SECRET_R1_SYNTHETIC')
  const protectedSetting = (await saveAndAssert(
    page,
    'Save setting',
    'POST',
    '/api/v1/system/configuration',
  )) as { value: unknown; default_value: unknown }
  expect(protectedSetting.value).toBeNull()
  expect(protectedSetting.default_value).toBeNull()
  await expect(field(page, 'Environment reference')).toHaveValue('')

  await goToModule(page, 'Data dictionaries', '/system/dictionaries')
  await field(page, 'Category code').fill(`${prefix}-category`)
  await field(page, 'Category label').fill('R1 synthetic category')
  const category = (await saveAndAssert(
    page,
    'Save category',
    'POST',
    '/api/v1/system/dictionaries/categories',
  )) as {
    code: string
    label: string
    enabled: boolean
  }
  expect(category).toMatchObject({
    code: `${prefix}-category`,
    label: 'R1 synthetic category',
    enabled: true,
  })
  await expect(page.getByRole('status').filter({ hasText: 'Category saved.' })).toBeVisible()
  await expect(
    page.getByRole('row', { name: new RegExp(`${prefix}-category.*R1 synthetic category`) }),
  ).toBeVisible()
  await field(page, 'Entry category code').fill(`${prefix}-category`)
  await field(page, 'Entry value').fill(`${prefix}-entry`)
  await field(page, 'Entry label').fill('R1 synthetic entry')
  await field(page, 'Entry order').fill('-100')
  const entry = (await saveAndAssert(
    page,
    'Save entry',
    'POST',
    '/api/v1/system/dictionaries/entries',
  )) as {
    id: string
    category: string
    value: string
    label: string
    order: number
    enabled: boolean
  }
  expect(entry).toMatchObject({
    category: `${prefix}-category`,
    value: `${prefix}-entry`,
    label: 'R1 synthetic entry',
    order: -100,
    enabled: true,
  })
  await page.getByRole('button', { name: `Edit entry ${prefix}-entry`, exact: true }).click()
  await expect(field(page, 'Entry category code')).toHaveValue(`${prefix}-category`)
  await expect(field(page, 'Entry value')).toHaveValue(`${prefix}-entry`)
  await expect(field(page, 'Entry label')).toHaveValue('R1 synthetic entry')
  await field(page, 'Entry label').fill('R1 edited dictionary entry')
  const editedEntry = (await saveAndAssert(
    page,
    'Save entry',
    'PUT',
    `/api/v1/system/dictionaries/entries/${entry.id}`,
  )) as typeof entry
  expect(editedEntry).toMatchObject({ id: entry.id, label: 'R1 edited dictionary entry' })
  await setSwitch(page, 'Entry enabled', false)
  await saveAndAssert(page, 'Save entry', 'PUT', `/api/v1/system/dictionaries/entries/${entry.id}`)
  const inactiveEntries = await page.request.get(
    `/api/v1/system/dictionaries/entries?category=${prefix}-category`,
  )
  expect((await inactiveEntries.json()).items).toEqual([])
  await setSwitch(page, 'Entry enabled', true)
  await saveAndAssert(page, 'Save entry', 'PUT', `/api/v1/system/dictionaries/entries/${entry.id}`)
  await setSwitch(page, 'Category enabled', false)
  await saveAndAssert(
    page,
    'Save category',
    'PUT',
    `/api/v1/system/dictionaries/categories/${prefix}-category`,
  )
  const disabledCategoryEntries = await page.request.get(
    `/api/v1/system/dictionaries/entries?category=${prefix}-category`,
  )
  expect((await disabledCategoryEntries.json()).items).toEqual([])

  await goToModule(page, 'Operation audit', '/system/audit')
  const auditSeed = await page.request.get('/api/v1/system/audit?limit=100&offset=0')
  expect(auditSeed.status()).toBe(200)
  const seedPage = (await auditSeed.json()) as {
    items: {
      id: string
      action: string
      actor_id: string
      target: string
      changes: Record<string, unknown>
    }[]
    next_offset: number | null
  }
  expect(seedPage.items.length).toBeGreaterThanOrEqual(20)
  const resetEvent = seedPage.items.find((event) => event.action === 'users.reset_password')
  expect(resetEvent).toBeTruthy()
  expect(resetEvent!.actor_id).toBeTruthy()
  expect(resetEvent!.target).toBe(created.id)
  await page.getByLabel('Filter action').fill('configuration.create')
  await page.getByRole('button', { name: 'Filter events', exact: true }).click()
  const protectedAudit = await page.request.get(
    `/api/v1/system/audit?limit=20&offset=0&action=configuration.create`,
  )
  expect(protectedAudit.status()).toBe(200)
  const protectedEvents = (await protectedAudit.json()) as {
    items: { action: string; target: string; changes: Record<string, unknown> }[]
  }
  const secretCreate = protectedEvents.items.find((event) => event.target === `${prefix}.secret`)
  expect(secretCreate).toMatchObject({
    action: 'configuration.create',
    changes: { sensitive: true },
  })
  expect(JSON.stringify(secretCreate?.changes)).not.toContain('APP_SECRET_R1_SYNTHETIC')
  await page.getByLabel('Filter action').fill('users.reset_password')
  await page.getByRole('button', { name: 'Filter events', exact: true }).click()
  await expect(
    page.getByRole('cell', { name: 'users.reset_password', exact: true }).first(),
  ).toBeVisible()
  await expect(page.getByRole('cell', { name: created.id, exact: true }).first()).toBeVisible()
  await page.getByLabel('Filter action').fill('dictionaries.update_entry')
  await page.getByRole('button', { name: 'Filter events', exact: true }).click()
  const dictionaryAudit = await page.request.get(
    `/api/v1/system/audit?limit=20&offset=0&action=dictionaries.update_entry`,
  )
  expect(dictionaryAudit.status()).toBe(200)
  const dictionaryEvents = (await dictionaryAudit.json()) as {
    items: { actor_id: string; action: string; target: string; changes: Record<string, unknown> }[]
  }
  const changedDictionaryEvent = dictionaryEvents.items.find((event) => event.target === entry.id)
  expect(changedDictionaryEvent).toMatchObject({
    actor_id: expect.any(String),
    action: 'dictionaries.update_entry',
    target: entry.id,
    changes: expect.any(Object),
  })
  expect(JSON.stringify(changedDictionaryEvent?.changes)).not.toContain(
    'R1 edited dictionary entry',
  )
  await page.getByLabel('Filter action').fill('')
  await page.getByRole('button', { name: 'Filter events', exact: true }).click()
  const auditSession = await page.request.get('/api/v1/auth/session')
  expect(auditSession.status()).toBe(200)
  const auditCsrf = ((await auditSession.json()) as { csrf_token: string }).csrf_token
  for (let index = 0; index < 22; index += 1) {
    const response = await page.request.put('/api/v1/system/menus/configuration', {
      headers: { 'X-CSRF-Token': auditCsrf, Origin: process.env.CM_WEB_URL! },
      data: {
        label: `R1 paging ${index}`,
        order: configurationMenu!.order + index + 1,
        enabled: true,
      },
    })
    expect(response.status()).toBe(200)
  }
  const pagedAudit = await page.request.get('/api/v1/system/audit?limit=20&offset=0')
  const pagedEvents = (await pagedAudit.json()) as {
    items: { action: string }[]
    next_offset: number | null
  }
  expect(pagedAudit.status()).toBe(200)
  expect(pagedEvents.items).toHaveLength(20)
  expect(pagedEvents.next_offset).toBe(20)
  const secondAuditPage = await page.request.get('/api/v1/system/audit?limit=20&offset=20')
  const secondEvents = (await secondAuditPage.json()) as {
    items: { action: string }[]
    next_offset: number | null
  }
  expect(secondAuditPage.status()).toBe(200)
  expect(secondEvents.items.length).toBeGreaterThan(0)
  expect(secondEvents.next_offset).not.toBeNull()
  const restoredMenuAfterPagination = await page.request.put('/api/v1/system/menus/configuration', {
    headers: { 'X-CSRF-Token': auditCsrf, Origin: process.env.CM_WEB_URL! },
    data: {
      label: configurationMenu!.label,
      order: configurationMenu!.order,
      enabled: configurationMenu!.enabled,
    },
  })
  expect(restoredMenuAfterPagination.status()).toBe(200)
  const restoredMenuResponse = await page.request.get('/api/v1/system/menus/manage')
  expect(restoredMenuResponse.status()).toBe(200)
  const restoredConfigurationMenu = (
    (await restoredMenuResponse.json()) as typeof menusBefore
  ).find((menu) => menu.name === 'configuration')
  expect(restoredConfigurationMenu).toMatchObject({
    label: configurationMenu!.label,
    order: configurationMenu!.order,
    enabled: configurationMenu!.enabled,
  })
  await page.reload()
  await expect(page.getByRole('link', { name: 'System configuration', exact: true })).toBeVisible()
  const auditPagination = page.getByRole('navigation', { name: 'Table pagination', exact: true })
  await expect(
    auditPagination.getByRole('button', { name: 'Next page', exact: true }),
  ).toBeEnabled()
  await auditPagination.getByRole('button', { name: 'Next page', exact: true }).click()
  await expect(
    auditPagination.getByRole('button', { name: 'Previous page', exact: true }),
  ).toBeEnabled()
  await page.getByLabel('Filter action').fill('menus.update')
  await page.getByRole('button', { name: 'Filter events', exact: true }).click()
  await expect(page.getByRole('cell', { name: 'menus.update', exact: true })).toHaveCount(20)
  await expect(auditPagination).toHaveCount(1)
  await expect(
    auditPagination.getByRole('button', { name: 'Next page', exact: true }),
  ).toBeEnabled()
  await page.getByLabel('Filter action').fill('users.reset_password')
  await page.getByRole('button', { name: 'Filter events', exact: true }).click()
  await expect(
    page.getByRole('cell', { name: 'users.reset_password', exact: true }).first(),
  ).toBeVisible()
  await field(page, 'Retention days').fill('90')
  await page.getByLabel('I understand that expired events will be permanently deleted.').check()
  await saveAndAssert(page, 'Apply retention', 'POST', '/api/v1/system/audit/retention')
  await expect(
    page.getByRole('status').filter({ hasText: 'Removed 0 expired events.' }),
  ).toBeVisible()
  await auditCurrentPage(page, 'audit')
  await page.getByRole('button', { name: 'Sign out', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Sign in', level: 1, exact: true })).toBeVisible()
  expect((await page.request.get('/api/v1/system/users')).status()).toBe(401)
})

test('System Admin R1 180 appearance states and 150 layout viewport module combinations', async ({
  page,
}) => {
  // 180 complete appearance states plus 150 route checks and five axe scans.
  test.setTimeout(900_000)
  mkdirSync(evidence, { recursive: true })
  const geometryEvidence: Record<string, unknown>[] = []
  await login(page)
  await goToModule(page, 'Users', '/system/users')
  await page.setViewportSize({ width: 390, height: 844 })
  const menuButton = page.getByRole('button', { name: 'Menu', exact: true })
  await menuButton.focus()
  await page.keyboard.press('Enter')
  const mobileDrawer = page.getByRole('dialog', {
    name: 'System administration navigation',
  })
  await expect(mobileDrawer).toBeVisible()
  await expect(mobileDrawer.getByRole('link', { name: 'Users', exact: true })).toBeVisible()
  await expect(mobileDrawer.getByRole('link', { name: 'Dashboard', exact: true })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(mobileDrawer).toBeHidden()
  await expect(menuButton).toBeFocused()

  const appearanceButton = page.getByRole('button', { name: 'Appearance', exact: true })
  await appearanceButton.focus()
  await page.keyboard.press('Enter')
  const appearanceDrawer = page.getByRole('dialog', { name: 'Appearance', exact: true })
  await expect(appearanceDrawer).toBeVisible()
  await expect
    .poll(() => appearanceDrawer.evaluate((element) => element.contains(document.activeElement)))
    .toBe(true)
  const theme = page.getByRole('combobox', { name: 'Theme Optional', exact: true })
  const colorMode = page.getByRole('combobox', { name: 'Color mode Optional', exact: true })
  const density = page.getByRole('combobox', { name: 'Density Optional', exact: true })
  const layout = page.getByRole('combobox', { name: 'Layout Optional', exact: true })
  await expect(theme).toBeVisible()
  await expect(colorMode).toBeVisible()
  await expect(density).toBeVisible()
  await expect(layout).toBeVisible()

  const appearanceMatrix: Record<string, string>[] = []
  for (const value of themes) {
    for (const mode of modes) {
      for (const densityValue of densities) {
        for (const layoutValue of layouts) {
          if (!(await appearanceDrawer.isVisible().catch(() => false))) {
            await appearanceButton.click()
            await expect(appearanceDrawer).toBeVisible()
          }
          await theme.selectOption(value)
          await colorMode.selectOption(mode)
          await density.selectOption(densityValue)
          await layout.selectOption(layoutValue)
          await expect(page.locator('html')).toHaveAttribute('data-cm-theme', value)
          await expect(page.locator('html')).toHaveAttribute('data-cm-mode', mode)
          await expect(page.locator('html')).toHaveAttribute('data-cm-density', densityValue)
          await expect(page.locator('html')).toHaveAttribute('data-cm-layout', layoutValue)
          const computedAppearance = await page.locator('html').evaluate((element) => {
            const styles = getComputedStyle(element)
            const canvasColor = styles.getPropertyValue('--cm-bg-canvas').trim()
            return {
              canvasColor,
              canvasSupported: CSS.supports('color', canvasColor),
              layoutToken: styles.getPropertyValue('--cm-layout').trim(),
            }
          })
          expect(
            computedAppearance.canvasColor,
            `${value}/${mode}/${densityValue}/${layoutValue} canvas token`,
          ).not.toBe('')
          expect(
            computedAppearance.canvasSupported,
            `${value}/${mode}/${densityValue}/${layoutValue} canvas token`,
          ).toBe(true)
          expect(computedAppearance.layoutToken).toBe(layoutValue)
          const appShell = page.locator('[data-cm-component="CmAppShell"]')
          await expect(appShell).toHaveAttribute('data-layout', layoutValue)
          await appearanceDrawer.getByRole('button', { name: 'Done', exact: true }).click()
          await expect(appearanceDrawer).toHaveCount(0)
          await expect(page).toHaveURL(/\/system\/users$/)
          await expect(
            page.getByRole('heading', { name: 'Users', level: 1, exact: true }),
          ).toBeVisible()
          await expect(page.getByRole('table', { name: 'System users' })).toBeVisible()

          const screenshot = `appearance-matrix-${value}-${mode}-${densityValue}-${layoutValue}-390x844.png`
          await page.screenshot({ path: `${evidence}/${screenshot}`, fullPage: true })
          appearanceMatrix.push({
            theme: value,
            mode,
            density: densityValue,
            layout: layoutValue,
            route: new URL(page.url()).pathname,
            content: 'Users / System users',
            canvasColor: computedAppearance.canvasColor,
            layoutToken: computedAppearance.layoutToken,
            screenshot,
          })
        }
      }
    }
  }
  expect(appearanceMatrix).toHaveLength(
    themes.length * modes.length * densities.length * layouts.length,
  )
  writeFileSync(
    `${evidence}/appearance-matrix.json`,
    `${JSON.stringify(appearanceMatrix, null, 2)}\n`,
    'utf8',
  )

  if (!(await appearanceDrawer.isVisible().catch(() => false))) {
    await appearanceButton.click()
    await expect(appearanceDrawer).toBeVisible()
  }
  await colorMode.selectOption('light')
  await density.selectOption('comfortable')
  await theme.selectOption('minimal')
  await layout.selectOption('sidebar')

  for (const value of layouts) {
    if (!(await appearanceDrawer.isVisible().catch(() => false))) {
      await appearanceButton.click()
      await expect(appearanceDrawer).toBeVisible()
    }
    await layout.selectOption(value)
    await expect(page.locator('html')).toHaveAttribute('data-cm-layout', value)
    await appearanceDrawer.getByRole('button', { name: 'Done', exact: true }).click()
    await expect(appearanceDrawer).toHaveCount(0)
    for (const viewport of viewportCases) {
      await page.setViewportSize({ width: viewport.width, height: viewport.height })
      await goToModule(page, 'Users', '/system/users')
      await expect(page.getByRole('table', { name: 'System users' })).toBeVisible()
      await checkNoHorizontalPageOverflow(page, `${value} ${viewport.name}`)
      const metrics = await page.evaluate(() => {
        const table = document.querySelector('.cm-data-table__scroll')
        const shell = document.querySelector('[data-cm-component="CmAppShell"]')
        const rect = shell?.getBoundingClientRect()
        return {
          viewportWidth: innerWidth,
          documentWidth: document.documentElement.scrollWidth,
          viewportHeight: innerHeight,
          documentHeight: document.documentElement.scrollHeight,
          tableClientWidth: table?.clientWidth ?? null,
          tableScrollWidth: table?.scrollWidth ?? null,
          shellTop: rect?.top ?? null,
        }
      })
      geometryEvidence.push({
        layout: value,
        viewport: viewport.name,
        module: '/system/users',
        ...metrics,
      })
      writeFileSync(
        `${evidence}/geometry.json`,
        `${JSON.stringify(geometryEvidence, null, 2)}\n`,
        'utf8',
      )
      if (value === 'sidebar' && viewport.width === 768) {
        await page.screenshot({ path: `${evidence}/users-sidebar-768x1024.png`, fullPage: true })
      }
      if (viewport.width <= 768) {
        expect(metrics.tableClientWidth).toBeGreaterThan(0)
      }
      if (value === 'sidebar') {
        await page.screenshot({
          path: `${evidence}/users-${value}-${viewport.name}.png`,
          fullPage: true,
        })
      }
      for (const module of modules) {
        await goToModule(page, module.label, module.path)
        const dimensions = await checkNoHorizontalPageOverflow(
          page,
          `${value} ${module.path} ${viewport.name}`,
        )
        geometryEvidence.push({
          layout: value,
          viewport: viewport.name,
          module: module.path,
          ...dimensions,
        })
      }
    }
    await goToModule(page, 'Users', '/system/users')
    await auditCurrentPage(page, `users ${value}`)
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.screenshot({
      path: `${evidence}/formal-${value}-light-1440x900.png`,
      fullPage: true,
    })
    await appearanceButton.click()
    await expect(appearanceDrawer).toBeVisible()
    await colorMode.selectOption('dark')
    await expect(page.locator('html')).toHaveAttribute('data-cm-mode', 'dark')
    await appearanceDrawer.getByRole('button', { name: 'Done', exact: true }).click()
    await expect(appearanceDrawer).toHaveCount(0)
    await page.screenshot({
      path: `${evidence}/formal-${value}-dark-1440x900.png`,
      fullPage: true,
    })
    await appearanceButton.click()
    await expect(appearanceDrawer).toBeVisible()
    await colorMode.selectOption('light')
    await appearanceDrawer.getByRole('button', { name: 'Done', exact: true }).click()
    await expect(appearanceDrawer).toHaveCount(0)
  }

  const shellOffsets = geometryEvidence.filter(
    (entry) => 'shellTop' in entry && entry.shellTop !== 0,
  )
  expect(
    shellOffsets,
    'CmAppShell top must align with the viewport in every layout/viewport',
  ).toEqual([])

  await page.setViewportSize({ width: 390, height: 844 })
  const settingsTrigger = page.locator('summary').filter({ hasText: 'Columns' })
  await settingsTrigger.click()
  const settingsDetails = settingsTrigger.locator('xpath=..')
  const columnMenu = page.locator('.cm-data-table__column-options')
  await expect(settingsDetails).toHaveAttribute('open', '')
  await expect(columnMenu).toBeVisible()
  await expect.poll(() => columnMenu.evaluate((menu) => menu.matches(':popover-open'))).toBe(true)
  const selectionCheckbox = page.getByRole('checkbox', { name: 'Select current page' })
  await expect(selectionCheckbox).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Edit ' + username })).toBeVisible()
  const actionCell = page.getByRole('cell', { name: 'Edit ' + username })
  await expect(actionCell).toBeVisible()
  const actionPosition = await actionCell.evaluate((cell) => {
    const style = getComputedStyle(cell)
    return { position: style.position, dataFixed: cell.getAttribute('data-fixed') }
  })
  expect(actionPosition.position).not.toBe('sticky')
  expect(actionPosition.position).not.toBe('fixed')
  expect(actionPosition.dataFixed).toBeNull()

  await page.keyboard.press('Escape')
  await expect(columnMenu).toBeHidden()
  await expect.poll(() => columnMenu.evaluate((menu) => menu.matches(':popover-open'))).toBe(false)
  await expect(settingsDetails).not.toHaveAttribute('open', '')
  await expect(settingsTrigger).toBeFocused()
  const usernameHeader = page.locator('th[data-column-key="username"]')
  await settingsTrigger.click()
  await page.getByRole('combobox', { name: 'Username fixed position' }).selectOption('start')
  const actionsHeader = page.locator('th[data-column-key="actions"]')
  await page.getByRole('combobox', { name: 'Actions fixed position' }).selectOption('end')
  await expect(usernameHeader).toHaveAttribute('data-fixed', 'start')
  await expect(actionsHeader).toHaveAttribute('data-fixed', 'end')
  await settingsTrigger.click()
  await expect(settingsDetails).not.toHaveAttribute('open', '')
  const pinnedCells = await page.evaluate(() => {
    const userCell = document.querySelector('tbody td[data-fixed="start"]')
    const action = document.querySelector('tbody td[data-fixed="end"]')
    const scroll = document.querySelector('.cm-data-table__scroll')
    return {
      userPosition: userCell ? getComputedStyle(userCell).position : null,
      actionPosition: action ? getComputedStyle(action).position : null,
      clientWidth: scroll?.clientWidth ?? 0,
      scrollWidth: scroll?.scrollWidth ?? 0,
    }
  })
  expect(pinnedCells.userPosition).toBe('sticky')
  expect(pinnedCells.actionPosition).toBe('sticky')
  expect(pinnedCells.clientWidth).toBeGreaterThan(0)
  expect(pinnedCells.scrollWidth).toBeGreaterThanOrEqual(pinnedCells.clientWidth)
  const tableScroll = page.getByRole('region', { name: /System users.*scroll area/ })
  await wheelScroll(
    page,
    tableScroll,
    1000,
    0,
    tableScroll.locator('tbody tr').first().locator('td').first(),
  )
  await expect.poll(() => tableScroll.evaluate((element) => element.scrollLeft)).toBeGreaterThan(0)
  const fixedPositionsAfterScroll = await page.evaluate(() => {
    const userCell = document.querySelector('tbody td[data-fixed="start"]')
    const action = document.querySelector('tbody td[data-fixed="end"]')
    const container = document.querySelector('.cm-data-table__scroll')
    const containerRect = container?.getBoundingClientRect()
    const userRect = userCell?.getBoundingClientRect()
    const actionRect = action?.getBoundingClientRect()
    const unfixedRects = Array.from(
      document.querySelectorAll('tbody tr:first-child td:not([data-fixed])'),
    ).map((cell) => {
      const rect = cell.getBoundingClientRect()
      return { left: rect.left, right: rect.right }
    })
    return {
      userLeft: userRect?.left ?? null,
      actionRight: actionRect?.right ?? null,
      containerLeft: containerRect?.left ?? null,
      containerRight: containerRect?.right ?? null,
      unfixedCellCrossesScrollportEdge: unfixedRects.some(
        (rect) =>
          rect.left < (containerRect?.left ?? 0) || rect.right > (containerRect?.right ?? 0),
      ),
    }
  })
  expect(fixedPositionsAfterScroll.userLeft).toBeGreaterThanOrEqual(
    fixedPositionsAfterScroll.containerLeft!,
  )
  expect(fixedPositionsAfterScroll.actionRight).toBeLessThanOrEqual(
    fixedPositionsAfterScroll.containerRight!,
  )
  expect(
    fixedPositionsAfterScroll.unfixedCellCrossesScrollportEdge,
    'Unfixed cells should cross the scrollport edge and be clipped while pinned cells remain in view',
  ).toBe(true)

  await goToModule(page, 'Users', '/system/users')
  const scrollViewports = [
    { name: 'desktop-1280x480', width: 1280, height: 480 },
    { name: 'mobile-390x560', width: 390, height: 560 },
  ] as const
  const shellScrollEvidence: Record<string, unknown>[] = []
  for (const viewport of scrollViewports) {
    await page.setViewportSize({ width: viewport.width, height: viewport.height })
    const content = page.locator('.cm-app-shell__content')
    const scrollRange = await content.evaluate((element) => ({
      clientHeight: element.clientHeight,
      scrollHeight: element.scrollHeight,
    }))
    expect(
      scrollRange.scrollHeight,
      `${viewport.name}: application content must use its own real scroll container`,
    ).toBeGreaterThan(scrollRange.clientHeight)
    await wheelScroll(page, content, 0, 1200)
    await expect.poll(() => content.evaluate((element) => element.scrollTop)).toBeGreaterThan(0)
    const geometry = await page.evaluate(() => {
      const header = document.querySelector('.cm-app-shell__topbar')
      const content = document.querySelector('.cm-app-shell__content')
      if (!header || !content) throw new Error('Expected the application header and content area')
      const headerRect = header.getBoundingClientRect()
      const contentRect = content.getBoundingClientRect()
      return {
        viewportWidth: innerWidth,
        viewportHeight: innerHeight,
        contentScrollTop: content.scrollTop,
        headerTop: headerRect.top,
        headerBottom: headerRect.bottom,
        headerPosition: getComputedStyle(header).position,
        contentTop: contentRect.top,
        contentBottom: contentRect.bottom,
        headerContentOverlap: Math.max(
          0,
          Math.min(headerRect.bottom, contentRect.bottom) -
            Math.max(headerRect.top, contentRect.top),
        ),
      }
    })
    expect(geometry.headerPosition).toBe('sticky')
    expect(geometry.headerTop).toBe(0)
    expect(geometry.headerBottom).toBeLessThanOrEqual(geometry.contentTop + 0.5)
    expect(geometry.headerContentOverlap).toBe(0)
    shellScrollEvidence.push({ viewport: viewport.name, ...geometry })
    writeFileSync(
      `${evidence}/shell-scroll-geometry.json`,
      `${JSON.stringify(shellScrollEvidence, null, 2)}\n`,
      'utf8',
    )
    await page.screenshot({ path: `${evidence}/shell-content-scrolled-${viewport.name}.png` })
    await wheelScroll(page, content, 0, -2400)
    await expect.poll(() => content.evaluate((element) => element.scrollTop)).toBe(0)
    await page.locator('.cm-app-shell__main').focus()
    await page.keyboard.press('PageDown')
    await expect.poll(() => content.evaluate((element) => element.scrollTop)).toBeGreaterThan(0)
    await page.keyboard.press('Home')
    await expect.poll(() => content.evaluate((element) => element.scrollTop)).toBe(0)
  }
  geometryEvidence.push({ layout: 'focus', shellContentScroll: shellScrollEvidence })
  await page.setViewportSize({ width: 1280, height: 800 })
  await page.getByRole('button', { name: 'Sign out', exact: true }).focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'Sign in', exact: true })).toBeVisible()
  expect((await page.request.get('/api/v1/system/users')).status()).toBe(401)
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Sign in', exact: true })).toBeVisible()
  writeFileSync(
    `${evidence}/geometry.json`,
    `${JSON.stringify(geometryEvidence, null, 2)}\n`,
    'utf8',
  )
})

test('System Admin mobile shell drawer and header geometry recheck', async ({ page }) => {
  test.setTimeout(120_000)
  mkdirSync(evidence, { recursive: true })
  const cases = [
    { name: '390x844', width: 390, height: 844 },
    { name: '768x1024', width: 768, height: 1024 },
    { name: '1280x800', width: 1280, height: 800 },
    { name: '1440x900', width: 1440, height: 900 },
    { name: '1920x1080', width: 1920, height: 1080 },
  ] as const
  const records: Record<string, unknown>[] = []
  const paginationViolations: Record<string, unknown>[] = []
  await page.setViewportSize({ width: 1440, height: 900 })
  await login(page)
  await expect(
    page.getByRole('heading', { name: 'Workspace at a glance', exact: true }),
  ).toBeVisible()
  await page.screenshot({
    path: `${evidence}/mobile-recheck-dashboard-1440x900.png`,
    fullPage: true,
  })
  await goToModule(page, 'Users', '/system/users')

  const shell = page.locator('[data-cm-component="CmAppShell"]')
  const sidebar = page.locator('.cm-app-shell__sidebar')
  const drawer = page.getByRole('dialog', { name: 'System administration navigation' })

  const captureGeometry = async (viewport: string, state: 'open' | 'closed') =>
    page.evaluate(
      ({ viewport, state }) => {
        const rect = (selector: string) => {
          const element = document.querySelector(selector)
          if (!element) return null
          const bounds = element.getBoundingClientRect()
          const style = getComputedStyle(element)
          return {
            left: bounds.left,
            top: bounds.top,
            right: bounds.right,
            bottom: bounds.bottom,
            width: bounds.width,
            height: bounds.height,
            position: style.position,
            transform: style.transform,
            visibility: style.visibility,
            zIndex: style.zIndex,
          }
        }
        const sidebarBounds = document
          .querySelector('.cm-app-shell__sidebar')
          ?.getBoundingClientRect()
        const headerBounds = document
          .querySelector('.cm-app-shell__topbar')
          ?.getBoundingClientRect()
        const overlap =
          sidebarBounds && headerBounds
            ? {
                width: Math.max(
                  0,
                  Math.min(sidebarBounds.right, headerBounds.right) -
                    Math.max(sidebarBounds.left, headerBounds.left),
                ),
                height: Math.max(
                  0,
                  Math.min(sidebarBounds.bottom, headerBounds.bottom) -
                    Math.max(sidebarBounds.top, headerBounds.top),
                ),
              }
            : null
        const shell = document.querySelector('[data-cm-component="CmAppShell"]')
        return {
          viewport,
          state,
          viewportWidth: innerWidth,
          viewportHeight: innerHeight,
          documentWidth: document.documentElement.scrollWidth,
          bodyWidth: document.body.scrollWidth,
          shellSidebarOpen: shell?.getAttribute('data-sidebar-open') === 'true',
          headerInert:
            document.querySelector('.cm-app-shell__topbar')?.hasAttribute('inert') ?? false,
          shell: rect('[data-cm-component="CmAppShell"]'),
          header: rect('.cm-app-shell__topbar'),
          sidebar: rect('.cm-app-shell__sidebar'),
          backdrop: rect('.cm-app-shell__backdrop'),
          sidebarHeaderOverlap: overlap,
        }
      },
      { viewport, state },
    )

  const waitForSidebarTransition = async () => {
    await sidebar.evaluate(async (element) => {
      await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()))
      await Promise.all(
        element.getAnimations().map((animation) => animation.finished.catch(() => {})),
      )
    })
  }

  for (const viewport of cases) {
    await page.setViewportSize({ width: viewport.width, height: viewport.height })
    await expect(shell).toHaveAttribute('data-layout', 'sidebar')
    const tablePagination = page.locator('nav[aria-label="Table pagination"]:visible')
    const paginationState = {
      viewport: viewport.name,
      visiblePaginationNavs: await tablePagination.count(),
      visibleTablePaginationButtons: await tablePagination.locator('button:visible').count(),
      visiblePreviousPageButtons: await tablePagination
        .getByRole('button', { name: 'Previous page', exact: true })
        .count(),
      visibleNextPageButtons: await tablePagination
        .getByRole('button', { name: 'Next page', exact: true })
        .count(),
    }
    records.push({ pagination: paginationState })
    const statusCells = page.getByRole('table', { name: 'System users' }).locator('tbody .cm-badge')
    const statusLabels = await statusCells.allTextContents()
    records.push({ viewport: viewport.name, statusLabels })
    expect
      .soft(statusLabels, 'Status cells should render business labels instead of boolean values')
      .not.toContain('true')
    expect
      .soft(statusLabels, 'Status cells should render business labels instead of boolean values')
      .not.toContain('false')
    expect
      .soft(statusLabels.every((label) => label === 'Active' || label === 'Disabled'))
      .toBe(true)
    await expect.soft(statusCells.filter({ hasText: /^Active$/ })).not.toHaveCount(0)
    if (
      paginationState.visiblePaginationNavs !== 1 ||
      paginationState.visibleTablePaginationButtons !== 2 ||
      paginationState.visiblePreviousPageButtons !== 1 ||
      paginationState.visibleNextPageButtons !== 1
    )
      paginationViolations.push(paginationState)
    if (viewport.width <= 768) {
      const menuButton = page.getByRole('button', { name: 'Menu', exact: true })
      await expect(menuButton).toBeVisible()
      await menuButton.click()
      await expect(drawer).toBeVisible()
      await waitForSidebarTransition()
      const openGeometry = await captureGeometry(viewport.name, 'open')
      expect(openGeometry.shellSidebarOpen).toBe(true)
      expect(openGeometry.headerInert).toBe(true)
      records.push(openGeometry)
      await page.keyboard.press('Escape')
      await expect(drawer).toHaveCount(0)
      await expect(shell).not.toHaveAttribute('data-sidebar-open', 'true')
      await waitForSidebarTransition()
      await expect(menuButton).toHaveAttribute('aria-expanded', 'false')
    } else {
      await expect(drawer).toHaveCount(0)
      await expect(shell).not.toHaveAttribute('data-sidebar-open', 'true')
    }

    const closedGeometry = await captureGeometry(viewport.name, 'closed')
    expect(closedGeometry.shellSidebarOpen).toBe(false)
    expect(closedGeometry.headerInert).toBe(false)
    expect(closedGeometry.documentWidth).toBeLessThanOrEqual(viewport.width)
    expect(closedGeometry.bodyWidth).toBeLessThanOrEqual(viewport.width)
    expect(closedGeometry.header).not.toBeNull()
    expect(closedGeometry.sidebar).not.toBeNull()
    expect(closedGeometry.shell?.top).toBe(0)
    expect(closedGeometry.header?.top).toBe(0)
    expect(closedGeometry.sidebarHeaderOverlap?.width).toBe(0)
    if (viewport.width <= 768) {
      expect(closedGeometry.sidebar?.visibility).toBe('hidden')
      expect(closedGeometry.sidebar?.right).toBeLessThanOrEqual(0)
    }
    records.push(closedGeometry)
    await page.screenshot({
      path: `${evidence}/mobile-recheck-${viewport.name}-drawer-closed-viewport.png`,
    })
    await page.screenshot({
      path: `${evidence}/mobile-recheck-${viewport.name}-drawer-closed-full-page.png`,
      fullPage: true,
    })
    writeFileSync(
      `${evidence}/mobile-recheck-geometry.json`,
      `${JSON.stringify(records, null, 2)}\n`,
      'utf8',
    )
  }

  await page.setViewportSize({ width: 390, height: 844 })
  const mobileSettingsTrigger = page.locator('summary').filter({ hasText: 'Columns' })
  await mobileSettingsTrigger.click()
  await page.getByRole('combobox', { name: 'Username fixed position' }).selectOption('start')
  await page.getByRole('combobox', { name: 'Actions fixed position' }).selectOption('end')
  await mobileSettingsTrigger.click()
  const usernameHeader = page.locator('th[data-column-key="username"]')
  const actionsHeader = page.locator('th[data-column-key="actions"]')
  await expect(usernameHeader).toHaveAttribute('data-fixed', 'start')
  await expect(actionsHeader).toHaveAttribute('data-fixed', 'end')
  const tableScroll = page.getByRole('region', { name: /System users.*scroll area/ })
  await wheelScroll(
    page,
    tableScroll,
    1000,
    0,
    tableScroll.locator('tbody tr').first().locator('td').first(),
  )
  await expect.poll(() => tableScroll.evaluate((element) => element.scrollLeft)).toBeGreaterThan(0)
  const pinnedGeometry = await page.evaluate(() => {
    const container = document.querySelector('.cm-data-table__scroll')?.getBoundingClientRect()
    const firstCell = document
      .querySelector('tbody td[data-fixed="start"]')
      ?.getBoundingClientRect()
    const actionCell = document.querySelector('tbody td[data-fixed="end"]')?.getBoundingClientRect()
    return {
      viewportWidth: innerWidth,
      tableScrollLeft: document.querySelector('.cm-data-table__scroll')?.scrollLeft ?? 0,
      tableScrollWidth: document.querySelector('.cm-data-table__scroll')?.scrollWidth ?? 0,
      tableClientWidth: document.querySelector('.cm-data-table__scroll')?.clientWidth ?? 0,
      containerLeft: container?.left ?? null,
      containerRight: container?.right ?? null,
      firstCellLeft: firstCell?.left ?? null,
      actionCellRight: actionCell?.right ?? null,
    }
  })
  expect(pinnedGeometry.tableScrollLeft).toBeGreaterThan(0)
  expect(pinnedGeometry.tableScrollWidth).toBeGreaterThan(pinnedGeometry.tableClientWidth)
  expect(pinnedGeometry.firstCellLeft).toBeGreaterThanOrEqual(pinnedGeometry.containerLeft!)
  expect(pinnedGeometry.actionCellRight).toBeLessThanOrEqual(pinnedGeometry.containerRight!)
  expect(pinnedGeometry.firstCellLeft).toBeLessThan(pinnedGeometry.containerRight!)
  expect(pinnedGeometry.actionCellRight).toBeGreaterThan(pinnedGeometry.containerLeft!)
  const unfixedCellsCrossScrollportEdge = await page
    .locator('tbody tr:first-child td:not([data-fixed])')
    .evaluateAll((cells) => {
      const scrollport = document.querySelector('.cm-data-table__scroll')?.getBoundingClientRect()
      if (!scrollport) return false
      return cells.some((cell) => {
        const rect = cell.getBoundingClientRect()
        return rect.left < scrollport.left || rect.right > scrollport.right
      })
    })
  expect(
    unfixedCellsCrossScrollportEdge,
    'Unfixed mobile columns should be clipped by the table scrollport at an edge',
  ).toBe(true)
  records.push({ viewport: '390x844', pinnedColumnScrollToEnd: pinnedGeometry })
  writeFileSync(
    `${evidence}/mobile-recheck-geometry.json`,
    `${JSON.stringify(records, null, 2)}\n`,
    'utf8',
  )
  const newUserButton = page.getByRole('button', { name: 'New user', exact: true })
  await expect(newUserButton).toBeVisible()
  await newUserButton.click()
  const createDrawer = page.getByRole('dialog', { name: 'Create user', exact: true })
  await expect(createDrawer).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(createDrawer).toHaveCount(0)

  const content = page.locator('.cm-app-shell__content')
  await page.setViewportSize({ width: 390, height: 560 })
  await wheelScroll(page, content, 0, 1200)
  await expect.poll(() => content.evaluate((element) => element.scrollTop)).toBeGreaterThan(0)
  await wheelScroll(page, content, 0, -2400)
  await expect.poll(() => content.evaluate((element) => element.scrollTop)).toBe(0)
  await page.locator('.cm-app-shell__main').focus()
  await page.keyboard.press('PageDown')
  await expect.poll(() => content.evaluate((element) => element.scrollTop)).toBeGreaterThan(0)
  await page.keyboard.press('Home')
  await expect.poll(() => content.evaluate((element) => element.scrollTop)).toBe(0)

  expect(
    paginationViolations,
    'Users should expose exactly one visible pagination control set at each viewport',
  ).toEqual([])
})
