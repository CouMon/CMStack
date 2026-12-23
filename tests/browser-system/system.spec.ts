import { test, expect, Page } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import { mkdirSync, readFileSync } from 'node:fs'
const creds = JSON.parse(readFileSync(process.env.CM_WEB_CREDENTIALS!, 'utf8'))
const prefix = 'a' + Date.now()
const password = 'Browser-p1a-password-42!'
async function login(page: Page, username = creds.username, secret = creds.password) {
  await page.goto('/')
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Password').fill(secret)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible()
}
async function nav(page: Page, name: string) {
  await page.getByRole('link', { name, exact: true }).click()
}
async function action(page: Page, button: string, method: string, path: string) {
  const pending = page.waitForResponse(
    (r) => r.request().method() === method && new URL(r.url()).pathname === path,
  )
  await page.getByRole('button', { name: button, exact: true }).click()
  const r = await pending
  expect(r.status(), await r.text()).toBeLessThan(300)
  return r.status() === 204 ? null : r.json()
}
test('six modules: real UI, permission revocation, sessions, accessibility and logout', async ({
  page,
  browser,
}) => {
  await login(page)
  await nav(page, 'Users')
  await page.getByLabel('Username', { exact: true }).fill(prefix)
  await page.getByLabel('Display name').fill('Browser account')
  await page.getByLabel('Initial password').fill(password)
  const user = await action(page, 'Save user', 'POST', '/api/v1/system/users')
  await expect(page.getByRole('status')).toHaveText('User saved.')
  await page.getByLabel('Display name').fill('Edited account')
  await action(page, 'Save user', 'PATCH', '/api/v1/system/users/' + user.id)
  await nav(page, 'Roles and permissions')
  await page.getByLabel('Role name').fill(prefix + ' reader')
  const role = await action(page, 'Save role', 'POST', '/api/v1/system/rbac/roles')
  await page.getByLabel('users.read', { exact: true }).check()
  await action(page, 'Apply permissions', 'PUT', `/api/v1/system/rbac/roles/${role.id}/permissions`)
  await page.getByRole('button', { name: 'New role', exact: true }).click()
  await page.getByLabel('Role name').fill(prefix + ' dictionary')
  const second = await action(page, 'Save role', 'POST', '/api/v1/system/rbac/roles')
  await page.getByLabel('dictionaries.read', { exact: true }).check()
  await action(
    page,
    'Apply permissions',
    'PUT',
    `/api/v1/system/rbac/roles/${second.id}/permissions`,
  )
  await page.getByLabel('User ID', { exact: true }).fill(user.id)
  await page.getByLabel(prefix + ' reader', { exact: true }).check()
  await page.getByLabel(prefix + ' dictionary', { exact: true }).check()
  await action(page, 'Apply user roles', 'PUT', `/api/v1/system/rbac/users/${user.id}/roles`)
  const isolated = await browser.newContext({
    baseURL: process.env.CM_WEB_URL,
    ignoreHTTPSErrors: true,
  })
  const reader = await isolated.newPage()
  await login(reader, prefix, password)
  await expect(reader.getByRole('link', { name: 'Users', exact: true })).toBeVisible()
  await expect(reader.getByRole('link', { name: 'Data dictionaries', exact: true })).toBeVisible()
  await expect(
    reader.getByRole('link', { name: 'Roles and permissions', exact: true }),
  ).toHaveCount(0)
  expect((await reader.request.get('/api/v1/system/rbac/roles')).status()).toBe(403)
  await page.getByRole('button', { name: 'Edit ' + prefix + ' reader', exact: true }).click()
  await expect(page.getByLabel('users.read', { exact: true })).toBeChecked()
  await page.getByLabel('users.read', { exact: true }).uncheck()
  await action(page, 'Apply permissions', 'PUT', `/api/v1/system/rbac/roles/${role.id}/permissions`)
  expect((await reader.request.get('/api/v1/system/users')).status()).toBe(403)
  await reader.getByRole('button', { name: 'Refresh navigation', exact: true }).click()
  await expect(reader.getByRole('link', { name: 'Users', exact: true })).toHaveCount(0)
  await nav(page, 'Users')
  await page.getByRole('button', { name: 'Edit ' + prefix, exact: true }).click()
  await action(page, 'Revoke sessions', 'POST', `/api/v1/system/users/${user.id}/revoke-sessions`)
  expect((await reader.request.get('/api/v1/auth/session')).status()).toBe(401)
  await login(reader, prefix, password)
  await page.getByLabel('New password', { exact: true }).fill(password + 'new')
  await action(page, 'Reset password', 'POST', `/api/v1/system/users/${user.id}/reset-password`)
  expect((await reader.request.get('/api/v1/auth/session')).status()).toBe(401)
  await login(reader, prefix, password + 'new')
  await page.getByLabel('Disabled', { exact: true }).check()
  await action(page, 'Save user', 'PATCH', `/api/v1/system/users/${user.id}`)
  expect((await reader.request.get('/api/v1/auth/session')).status()).toBe(401)
  await isolated.close()
  await nav(page, 'Menus')
  await page.getByRole('button', { name: 'Edit configuration', exact: true }).click()
  await page.getByLabel('Menu label').fill('Settings')
  await page.getByLabel('Visible', { exact: true }).uncheck()
  await action(page, 'Save menu', 'PUT', '/api/v1/system/menus/configuration')
  await page.getByRole('button', { name: 'Refresh navigation', exact: true }).click()
  await expect(page.getByRole('link', { name: 'System configuration', exact: true })).toHaveCount(0)
  await page.getByLabel('Visible', { exact: true }).check()
  await action(page, 'Save menu', 'PUT', '/api/v1/system/menus/configuration')
  await page.getByRole('button', { name: 'Refresh navigation', exact: true }).click()
  await nav(page, 'Settings')
  await page.getByLabel('Setting key').fill(prefix + '.count')
  await page.getByLabel('Category', { exact: true }).fill('browser')
  await page.getByLabel('Value type').selectOption('integer')
  await page.getByLabel('Setting value').fill('12')
  await action(page, 'Save setting', 'POST', '/api/v1/system/configuration')
  await expect(page.getByRole('status')).toHaveText('Configuration saved.')
  await page.getByLabel('Setting value').fill('true')
  const invalid = page.waitForResponse(
    (r) => r.request().method() === 'PUT' && r.url().endsWith('/' + prefix + '.count'),
  )
  await page.getByRole('button', { name: 'Save setting', exact: true }).click()
  expect((await invalid).status()).toBe(422)
  await expect(page.getByRole('alert')).toContainText('declared type')
  await page.getByLabel('Setting value').fill('15')
  await action(page, 'Save setting', 'PUT', '/api/v1/system/configuration/' + prefix + '.count')
  await action(
    page,
    'Restore default',
    'POST',
    '/api/v1/system/configuration/' + prefix + '.count/reset',
  )
  await expect(page.getByLabel('Setting value')).toHaveValue('12')
  await page.getByRole('button', { name: 'New setting', exact: true }).click()
  await page.getByLabel('Setting key').fill(prefix + '.secret')
  await page.getByLabel('Sensitive environment reference').check()
  await page.getByLabel('Environment reference', { exact: true }).fill('APP_SECRET_BROWSER')
  const setting = await action(page, 'Save setting', 'POST', '/api/v1/system/configuration')
  expect(setting.value).toBeNull()
  expect(setting.default_value).toBeNull()
  await expect(page.getByLabel('Environment reference', { exact: true })).toHaveValue('')
  await nav(page, 'Data dictionaries')
  await page.getByLabel('Category code', { exact: true }).fill(prefix)
  await page.getByLabel('Category label').fill('Browser category')
  await action(page, 'Save category', 'POST', '/api/v1/system/dictionaries/categories')
  await page.getByLabel('Entry category code').fill(prefix)
  await page.getByLabel('Entry value').fill(prefix)
  await page.getByLabel('Entry label').fill('Browser entry')
  await page.getByLabel('Entry order').fill('-100')
  const entry = await action(page, 'Save entry', 'POST', '/api/v1/system/dictionaries/entries')
  await page.getByLabel('Entry enabled').uncheck()
  await action(page, 'Save entry', 'PUT', '/api/v1/system/dictionaries/entries/' + entry.id)
  expect(
    (
      await (
        await page.request.get('/api/v1/system/dictionaries/entries?category=' + prefix)
      ).json()
    ).items,
  ).toEqual([])
  await page.getByLabel('Entry enabled').check()
  await action(page, 'Save entry', 'PUT', '/api/v1/system/dictionaries/entries/' + entry.id)
  await page.getByLabel('Category enabled').uncheck()
  await action(page, 'Save category', 'PUT', '/api/v1/system/dictionaries/categories/' + prefix)
  expect(
    (
      await (
        await page.request.get('/api/v1/system/dictionaries/entries?category=' + prefix)
      ).json()
    ).items,
  ).toEqual([])
  await nav(page, 'Operation audit')
  await page.getByRole('button', { name: 'Next events', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Previous events', exact: true })).toBeEnabled()
  await page.getByLabel('Filter action').fill('users.reset_password')
  await page.getByRole('button', { name: 'Filter events', exact: true }).click()
  await expect(
    page.getByRole('cell', { name: 'users.reset_password', exact: true }).first(),
  ).toBeVisible()
  await page.getByLabel('Retention days').fill('90')
  await action(page, 'Apply retention', 'POST', '/api/v1/system/audit/retention')
  await expect(page.getByRole('status')).toContainText('Removed 0 expired events.')
  mkdirSync('reports/p2b-cmvue', { recursive: true })
  const viewports = [
    { name: 'mobile-390', width: 390, height: 844 },
    { name: 'tablet-768', width: 768, height: 1024 },
    { name: 'desktop-1280', width: 1280, height: 900 },
  ]
  for (const name of [
    'Users',
    'Roles and permissions',
    'Menus',
    'Settings',
    'Data dictionaries',
    'Operation audit',
  ]) {
    await nav(page, name)
    expect(
      (
        await new AxeBuilder({ page })
          .withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'])
          .analyze()
      ).violations,
      name,
    ).toEqual([])
    for (const viewport of viewports) {
      await page.setViewportSize({ width: viewport.width, height: viewport.height })
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        `${name} at ${viewport.width}px`,
      ).toBe(true)
      if (name === 'Users') {
        await page.screenshot({
          path: `reports/p2b-cmvue/system-admin-${viewport.name}.png`,
          fullPage: true,
        })
      }
    }
  }
  await nav(page, 'Roles and permissions')
  await page.screenshot({
    path: process.env.CM_WEB_SCREENSHOT_PREFIX + '-desktop.png',
    fullPage: true,
  })
  await page.getByRole('button', { name: 'Sign out', exact: true }).focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'Sign in', exact: true })).toBeVisible()
  expect((await page.request.get('/api/v1/system/users')).status()).toBe(401)
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Sign in', exact: true })).toBeVisible()
})
