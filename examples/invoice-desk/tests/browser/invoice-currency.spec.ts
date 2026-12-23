import { expect, test } from '@playwright/test'
import { readFileSync } from 'node:fs'

function testCredentials() {
  const credentialsPath = process.env.CM_WEB_CREDENTIALS
  if (!credentialsPath) throw new Error('CM_WEB_CREDENTIALS is required.')
  const value: unknown = JSON.parse(readFileSync(credentialsPath, 'utf8'))
  if (typeof value !== 'object' || value === null) {
    throw new Error('CM_WEB_CREDENTIALS must contain a username and password.')
  }
  const candidate = value as Record<string, unknown>
  if (typeof candidate.username !== 'string' || typeof candidate.password !== 'string') {
    throw new Error('CM_WEB_CREDENTIALS must contain a username and password.')
  }
  return { username: candidate.username, password: candidate.password }
}

function invoiceResponseBody(value: unknown): Record<string, unknown> {
  if (typeof value !== 'object' || value === null) throw new Error('Invoice response was not an object.')
  const envelope = value as Record<string, unknown>
  const body = envelope.data ?? envelope
  if (typeof body !== 'object' || body === null) throw new Error('Invoice response had no record body.')
  return body as Record<string, unknown>
}

const { username, password } = testCredentials()

test('configured EUR renders integer cents through invoice create, list, detail, and update', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 860 })
  const session = page.waitForResponse((response) => response.url().endsWith('/api/v1/auth/session'))
  await page.goto('/invoices')
  expect((await session).status()).toBe(401)
  await page.locator('#username').fill(username)
  await page.locator('#password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('main', { name: 'Invoice workspace' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Invoice register' })).toBeVisible()
  await expect(page.getByText('No invoices on this page')).toBeVisible()

  const formatted = (cents: number) =>
    new Intl.NumberFormat(undefined, {
      style: 'currency',
      currency: 'EUR',
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(cents / 100)

  await page.getByRole('button', { name: 'Create invoice' }).click()
  const createDialog = page.getByRole('dialog', { name: 'Create invoice', exact: true })
  await expect(createDialog).toBeVisible()
  await expect(page.getByText('Enter whole cents. Currency display uses EUR.')).toBeVisible()
  await page.locator('#invoices-number').fill('INV-EUR-RENDER')
  await page.locator('#invoices-customer').fill('Synthetic EUR customer')
  await page.locator('#invoices-amount_cents').fill('12345')

  const createResponse = page.waitForResponse(
    (response) => response.request().method() === 'POST' && response.url().endsWith('/api/v1/invoices'),
  )
  await page.getByRole('button', { name: 'Save invoice' }).click()
  const created = await createResponse
  expect(created.status()).toBe(201)
  const createRequest = created.request().postDataJSON() as Record<string, unknown>
  expect(createRequest.amount_cents).toBe(12345)
  const createdInvoice = invoiceResponseBody(await created.json())
  expect(createdInvoice.amount_cents).toBe(12345)
  expect(typeof createdInvoice.id).toBe('string')

  const row = page.getByRole('row').filter({ hasText: 'INV-EUR-RENDER' })
  await expect(row).toContainText(formatted(12345))
  await expect(row).not.toContainText('$123.45')

  const detailResponse = page.waitForResponse(
    (response) => response.request().method() === 'GET' && response.url().endsWith(`/api/v1/invoices/${createdInvoice.id}`),
  )
  await row.getByRole('link', { name: 'INV-EUR-RENDER' }).click()
  const detail = await detailResponse
  expect(detail.status()).toBe(200)
  expect(invoiceResponseBody(await detail.json()).amount_cents).toBe(12345)
  await expect(page.getByText(formatted(12345), { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Edit invoice' }).click()
  await expect(page).toHaveURL(/\/invoices\?edit=/)
  await expect(page.getByRole('heading', { name: 'Edit invoice' })).toBeVisible()
  await expect(page.locator('#invoices-amount_cents')).toHaveValue('12345')
  await expect(page.getByText('Enter whole cents. Currency display uses EUR.')).toBeVisible()
  await page.locator('#invoices-amount_cents').fill('23456')

  const updateResponse = page.waitForResponse(
    (response) => response.request().method() === 'PATCH' && response.url().endsWith(`/api/v1/invoices/${createdInvoice.id}`),
  )
  await page.getByRole('button', { name: 'Save invoice' }).click()
  const updated = await updateResponse
  expect(updated.status()).toBe(200)
  expect((updated.request().postDataJSON() as Record<string, unknown>).amount_cents).toBe(23456)
  const updatedInvoice = invoiceResponseBody(await updated.json())
  expect(updatedInvoice.amount_cents).toBe(23456)
  expect(updatedInvoice.version).toBe(2)

  await expect(row).toContainText(formatted(23456))
  await expect(row).not.toContainText('$234.56')
  const updatedDetailResponse = page.waitForResponse(
    (response) => response.request().method() === 'GET' && response.url().endsWith(`/api/v1/invoices/${createdInvoice.id}`),
  )
  await row.getByRole('link', { name: 'INV-EUR-RENDER' }).click()
  const updatedDetail = await updatedDetailResponse
  expect(updatedDetail.status()).toBe(200)
  expect(invoiceResponseBody(await updatedDetail.json()).amount_cents).toBe(23456)
  await expect(page.getByText(formatted(23456), { exact: true })).toBeVisible()
})
