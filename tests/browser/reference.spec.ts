import { test, expect } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import { readFileSync } from 'node:fs'
const creds = JSON.parse(
  readFileSync(process.env.CM_WEB_CREDENTIALS ?? '.local/credentials.json', 'utf8'),
)
test('real login, CRUD, logout, keyboard, accessibility and mobile layout', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
  await page.getByLabel('Username').fill(creds.username)
  await page.getByLabel('Password', { exact: true }).fill(creds.password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Your items' })).toBeVisible()
  const title = 'Browser test ' + Date.now()
  await page.getByLabel('Title', { exact: true }).fill(title)
  await page.getByLabel('Description').fill('Persisted through the real API')
  await page.getByRole('button', { name: 'Save item' }).click()
  await expect(page.getByRole('status')).toHaveText('Item saved.')
  const createdItem = page.getByRole('button', { name: 'Edit ' + title, exact: true })
  while ((await createdItem.count()) === 0) {
    const nextPage = page.getByRole('button', { name: 'Next', exact: true })
    await expect(nextPage).toBeEnabled()
    await Promise.all([
      page.waitForResponse(
        (response) =>
          response.request().method() === 'GET' &&
          new URL(response.url()).pathname === '/api/v1/items',
      ),
      nextPage.click(),
    ])
    await expect(page.getByRole('button', { name: 'New item', exact: true })).toBeEnabled()
  }
  await createdItem.click()
  await expect(page.getByLabel('Description')).toHaveValue('Persisted through the real API')
  await page.getByLabel('Title', { exact: true }).fill(title + ' updated')
  await page.getByLabel('Status', { exact: true }).selectOption('done')
  await page.getByRole('button', { name: 'Save item' }).click()
  await page.getByRole('button', { name: 'Edit ' + title + ' updated', exact: true }).click()
  expect(
    (
      await new AxeBuilder({ page })
        .withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'])
        .analyze()
    ).violations,
  ).toEqual([])
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  )
  await page.screenshot({
    path: (process.env.CM_WEB_SCREENSHOT_PREFIX ?? 'reports/reference') + '-mobile.png',
    fullPage: true,
  })
  await page.setViewportSize({ width: 1280, height: 900 })
  await page.screenshot({
    path: (process.env.CM_WEB_SCREENSHOT_PREFIX ?? 'reports/reference') + '-desktop.png',
    fullPage: true,
  })
  page.once('dialog', (dialog) => dialog.accept())
  await page.getByRole('button', { name: 'Delete item', exact: true }).click()
  await expect(page.getByRole('status')).toHaveText('Item deleted.')
  await page.getByRole('button', { name: 'Sign out' }).focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
})
