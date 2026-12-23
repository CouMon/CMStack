import AxeBuilder from '@axe-core/playwright'
import { readFileSync } from 'node:fs'
import { expect, test, type Page } from '@playwright/test'

function credentials() {
  const credentialsPath = process.env.CM_WEB_CREDENTIALS
  if (!credentialsPath) throw new Error('CM_WEB_CREDENTIALS is required.')
  const value: unknown = JSON.parse(readFileSync(credentialsPath, 'utf8'))
  if (typeof value !== 'object' || value === null) throw new Error('Invalid credentials file.')
  const candidate = value as Record<string, unknown>
  if (typeof candidate.username !== 'string' || typeof candidate.password !== 'string') {
    throw new Error('Invalid credentials file.')
  }
  return { username: candidate.username, password: candidate.password }
}

async function signIn(page: Page) {
  const account = credentials()
  await page.setViewportSize({ width: 1280, height: 860 })
  const session = page.waitForResponse((response) =>
    response.url().endsWith('/api/v1/auth/session'),
  )
  await page.goto('/')
  expect((await session).status()).toBe(401)
  await page.locator('#username').fill(account.username)
  await page.locator('#password').fill(account.password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('main', { name: 'Invoice workspace' })).toBeVisible()
}

async function expectNoA11yViolations(page: Page, testName: string) {
  const results = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
    .analyze()
  const summary = results.violations.map((violation) => ({
    id: violation.id,
    impact: violation.impact,
    help: violation.help,
    nodes: violation.nodes.map((node) => ({
      target: node.target,
      summary: node.failureSummary,
    })),
  }))
  await test.info().attach(`${testName}-axe.json`, {
    body: JSON.stringify(summary, null, 2),
    contentType: 'application/json',
  })
  expect(summary, JSON.stringify(summary, null, 2)).toEqual([])
}

test('Dashboard has no WCAG 2.1 A/AA axe violations', async ({ page }) => {
  await signIn(page)
  await expect(page.getByRole('heading', { name: 'Invoice workspace' })).toBeVisible()
  await expectNoA11yViolations(page, 'dashboard')
})

test('Invoice register has no WCAG 2.1 A/AA axe violations', async ({ page }) => {
  await signIn(page)
  await page.getByRole('link', { name: 'Invoices', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Invoice register' })).toBeVisible()
  await expectNoA11yViolations(page, 'invoice-register')
})

test('Create invoice dialog has no WCAG 2.1 A/AA axe violations', async ({ page }) => {
  await signIn(page)
  await page.getByRole('link', { name: 'Invoices', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Invoice register' })).toBeVisible()
  await page.getByRole('button', { name: 'Create invoice' }).click()
  await expect(page.getByRole('dialog', { name: 'Create invoice', exact: true })).toBeVisible()
  await expectNoA11yViolations(page, 'create-invoice-dialog')
})

test('Invoice detail has no WCAG 2.1 A/AA axe violations', async ({ page }) => {
  await signIn(page)
  await page.getByRole('link', { name: 'Invoices', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Invoice register' })).toBeVisible()
  const invoiceNumber = 'INV-A11Y-R1'
  await page.getByRole('button', { name: 'Create invoice' }).click()
  await expect(page.getByRole('dialog', { name: 'Create invoice', exact: true })).toBeVisible()
  await page.locator('#invoices-number').fill(invoiceNumber)
  await page.locator('#invoices-customer').fill('Synthetic Accessibility Test')
  await page.locator('#invoices-amount_cents').fill('12345')
  await page.getByRole('button', { name: 'Save invoice' }).click()
  const row = page.getByRole('row').filter({ hasText: invoiceNumber })
  await expect(row).toBeVisible()
  await row.getByRole('link', { name: invoiceNumber }).click()
  await expect(page.getByRole('heading', { name: invoiceNumber })).toBeVisible()
  await expectNoA11yViolations(page, 'invoice-detail')
})
