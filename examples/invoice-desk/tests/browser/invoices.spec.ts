import { createHash } from 'node:crypto'
import { mkdirSync, readFileSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  expect,
  test,
  type Locator,
  type Page,
  type Request,
  type Response,
} from '@playwright/test'

function testCredentials() {
  const credentialsPath = process.env.CM_WEB_CREDENTIALS
  if (!credentialsPath)
    throw new Error(
      'CM_WEB_CREDENTIALS must point to a local JSON file with username and password.',
    )
  const value: unknown = JSON.parse(readFileSync(credentialsPath, 'utf8'))
  if (typeof value !== 'object' || value === null)
    throw new Error(
      'CM_WEB_CREDENTIALS must point to a local JSON file with username and password.',
    )
  const candidate = value as Record<string, unknown>
  if (typeof candidate.username !== 'string' || typeof candidate.password !== 'string')
    throw new Error(
      'CM_WEB_CREDENTIALS must point to a local JSON file with username and password.',
    )
  return { username: candidate.username, password: candidate.password }
}

const { username, password } = testCredentials()
const evidenceDir = process.env.CM_WEB_EVIDENCE
  ? resolve(process.env.CM_WEB_EVIDENCE)
  : fileURLToPath(new URL('../../../../reports/p2b-cmvue/', import.meta.url))
mkdirSync(evidenceDir, { recursive: true })

async function fits(page: Page) {
  const width = page.viewportSize()!.width
  const report = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    offenders: [...document.querySelectorAll<HTMLElement>('*')]
      .filter((element) => element.getBoundingClientRect().right > window.innerWidth + 1)
      .slice(0, 12)
      .map((element) => ({
        tag: element.tagName,
        className: typeof element.className === 'string' ? element.className : '',
        right: Math.round(element.getBoundingClientRect().right),
        width: Math.round(element.getBoundingClientRect().width),
        text: element.innerText?.slice(0, 60),
      })),
  }))
  expect(report.scrollWidth, JSON.stringify(report.offenders)).toBeLessThanOrEqual(width)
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

function safeJson(value: string | null) {
  if (!value) return null
  try {
    return JSON.parse(value) as unknown
  } catch {
    return { parseError: true }
  }
}

async function assertBuiltCurrencyContract() {
  const staticDir = process.env.CM_WEB_STATIC_DIR
  if (!staticDir)
    throw new Error('CM_WEB_STATIC_DIR must point to the isolated built static directory.')
  const root = resolve(staticDir)
  const html = readFileSync(join(root, 'index.html'), 'utf8')
  const entryReference = html.match(/<script\b[^>]*\bsrc=["']([^"']+\.js)["']/i)?.[1]
  if (!entryReference) throw new Error('Built JavaScript entry was not found in index.html.')

  const visited = new Map<string, string>()
  const pending = [entryReference]
  const resolveBuiltModule = (reference: string, importer: string) => {
    const relativePath = reference.startsWith('/')
      ? reference.slice(1)
      : reference.startsWith('assets/')
        ? reference
        : join(dirname(importer), reference)
    const path = resolve(root, relativePath)
    const relativePathFromRoot = relative(root, path)
    if (relativePathFromRoot.startsWith('..')) {
      throw new Error(`Built module reference escapes the static directory: ${reference}`)
    }
    return relativePathFromRoot
  }
  const importPattern = /(?:import|from)\s*(?:\(\s*)?["']([^"']+\.js)["']/g
  while (pending.length) {
    const relativePath = resolveBuiltModule(pending.pop()!, '')
    if (visited.has(relativePath)) continue
    const source = readFileSync(join(root, relativePath), 'utf8')
    visited.set(relativePath, source)
    for (const match of source.matchAll(importPattern)) {
      pending.push(resolveBuiltModule(match[1], relativePath))
    }
    for (const match of source.matchAll(/["'](assets\/[^"']+\.js)["']/g)) {
      pending.push(match[1])
    }
  }

  const candidates = [...visited.entries()].filter(
    ([, source]) =>
      source.includes('minimumFractionDigits!==2') &&
      source.includes('maximumFractionDigits!==2') &&
      /export\s*\{[^}]*\}/.test(source),
  )
  if (candidates.length !== 1) {
    throw new Error(`Expected one exported built money module, found ${candidates.length}.`)
  }
  const [modulePath, originalSource] = candidates[0]
  const defaultCurrency = originalSource.match(/([A-Za-z_$][\w$]*)=([A-Za-z_$][\w$]*)\(void 0\)/)
  if (!defaultCurrency) throw new Error('Could not locate the built currency initialization.')
  const initializer = `${defaultCurrency[2]}(void 0)`
  const outcomes: Record<string, unknown> = {}

  for (const currency of ['USD', 'EUR', 'JPY', 'KWD', 'INVALID']) {
    const configuredCurrency = currency === 'INVALID' ? 'not-a-currency' : currency
    const source = originalSource.replace(
      initializer,
      `${defaultCurrency[2]}(${JSON.stringify(configuredCurrency)})`,
    )
    if (source === originalSource) throw new Error('Could not configure the built currency module.')
    try {
      const dataUrl = `data:text/javascript;base64,${Buffer.from(source).toString('base64')}`
      const namespace = (await import(dataUrl)) as Record<string, unknown>
      const resolvedCurrency = Object.values(namespace).find(
        (value): value is string => value === currency,
      )
      const format = Object.values(namespace).find(
        (value): value is (cents: number) => string => typeof value === 'function',
      )
      if (!format || resolvedCurrency !== currency) {
        throw new Error(`Built module did not export the configured ${currency} formatter.`)
      }
      const formatted = [1, 12345, -12345].map((cents) => {
        const text = format(cents)
        const expectedFormatter = new Intl.NumberFormat(undefined, {
          style: 'currency',
          currency,
          minimumFractionDigits: 2,
          maximumFractionDigits: 2,
        })
        const expected = expectedFormatter.format(cents / 100)
        if (text !== expected) {
          throw new Error(`${currency} formatter disagreed for ${cents} integer cents.`)
        }
        const parts = expectedFormatter.formatToParts(cents / 100)
        const fraction = parts.find((part) => part.type === 'fraction')?.value
        if (fraction?.length !== 2) {
          throw new Error(`${currency} did not format exactly two minor-unit digits.`)
        }
        return { cents, text, fraction }
      })
      outcomes[currency] = { accepted: true, exportedCurrency: resolvedCurrency, formatted }
    } catch (error) {
      if (currency === 'USD' || currency === 'EUR') throw error
      if (
        !(error instanceof Error) ||
        !/must use exactly two minor-unit digits|Unsupported invoice currency|Invalid invoice currency/.test(
          error.message,
        )
      ) {
        throw error
      }
      outcomes[currency] = { accepted: false, error: error.message }
    }
  }
  const evidence = {
    modulePath,
    moduleSha256: createHash('sha256').update(originalSource).digest('hex'),
    outcomes,
  }
  expect(evidence.outcomes).toMatchObject({
    USD: { accepted: true, exportedCurrency: 'USD' },
    EUR: { accepted: true, exportedCurrency: 'EUR' },
    JPY: { accepted: false },
    KWD: { accepted: false },
    INVALID: { accepted: false },
  })
  return evidence
}

test('Direct invoice route survives session restore', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 860 })
  const session = page.waitForResponse((response) =>
    response.url().endsWith('/api/v1/auth/session'),
  )
  await page.goto('/invoices')
  expect((await session).status()).toBe(401)
  await expect(page.locator('#username')).toBeVisible()
  await page.locator('#username').fill(username)
  await page.locator('#password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('main', { name: 'Invoice workspace' })).toBeVisible()
  await expect(page).toHaveURL(/\/invoices$/)
  await expect(page.getByRole('heading', { name: 'Invoice register' })).toBeVisible()
})

test('Hard navigation to invoices survives authenticated session restore', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 860 })
  const initialSession = page.waitForResponse((response) =>
    response.url().endsWith('/api/v1/auth/session'),
  )
  await page.goto('/dashboard')
  expect((await initialSession).status()).toBe(401)
  await page.locator('#username').fill(username)
  await page.locator('#password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).toHaveURL(/\/dashboard$/)
  await expect(page.getByRole('main', { name: 'Invoice workspace' })).toBeVisible()

  const restoredSession = page.waitForResponse((response) =>
    response.url().endsWith('/api/v1/auth/session'),
  )
  await page.goto('/invoices')
  expect((await restoredSession).status()).toBe(200)
  await expect(page).toHaveURL(/\/invoices$/)
  await expect(page.getByRole('heading', { name: 'Invoice register' })).toBeVisible()
})

test('Invoice register navigation works in all five layouts', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 860 })
  const session = page.waitForResponse((response) =>
    response.url().endsWith('/api/v1/auth/session'),
  )
  await page.goto('/')
  expect((await session).status()).toBe(401)
  await page.locator('#username').fill(username)
  await page.locator('#password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('main', { name: 'Invoice workspace' })).toBeVisible()

  const menuButton = page.getByRole('button', { name: 'Menu' })
  for (const value of ['sidebar', 'topbar', 'rail', 'workspace', 'focus']) {
    const appearance = await openAppearance(page)
    const layout = appearance.getByLabel('Layout')
    await layout.selectOption(value)
    await expect(page.locator('html')).toHaveAttribute('data-cm-layout', value)
    await expect(page.locator('.cm-app-shell')).toHaveAttribute('data-layout', value)
    await closeAppearance(appearance)

    if (value === 'focus') {
      await menuButton.click()
      const navigation = page.getByRole('dialog', { name: 'Invoice navigation', exact: true })
      await expect(navigation).toBeVisible()
      await page.screenshot({
        path: join(evidenceDir, `invoice-layout-${value}-navigation-1280.png`),
        fullPage: true,
        animations: 'disabled',
      })
    }

    const invoiceLink = page.getByRole('link', { name: 'Invoices', exact: true })
    await expect(invoiceLink).toBeVisible()
    await invoiceLink.click()
    await expect(page).toHaveURL(/\/invoices$/)
    await expect(page.getByRole('heading', { name: 'Invoice register' })).toBeVisible()
    await fits(page)
    await page.screenshot({
      path: join(evidenceDir, `invoice-layout-${value}-1280.png`),
      fullPage: true,
      animations: 'disabled',
    })

    if (value !== 'focus') {
      await page.getByRole('link', { name: 'Overview', exact: true }).click()
      await expect(page).toHaveURL(/\/dashboard$/)
    }
  }
})

for (const width of [360, 390, 768, 1280, 1440, 1920]) {
  test(`Invoice workflow and layout at ${width}px`, async ({ page }, testInfo) => {
    const errors: string[] = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.setViewportSize({ width, height: 860 })

    const session = page.waitForResponse((response) =>
      response.url().endsWith('/api/v1/auth/session'),
    )
    await page.goto('/')
    expect((await session).status()).toBe(401)
    await page.locator('#username').fill(username)
    await page.locator('#password').fill(password)
    await page.getByRole('button', { name: 'Sign in' }).click()
    await expect(page.getByRole('heading', { name: 'Invoice workspace' })).toBeVisible()

    let appearance = await openAppearance(page)
    const layout = appearance.getByLabel('Layout')
    for (const value of ['topbar', 'rail', 'workspace', 'sidebar', 'focus']) {
      await layout.selectOption(value)
      await expect(page.locator('html')).toHaveAttribute('data-cm-layout', value)
      await expect(page.locator('.cm-app-shell')).toHaveAttribute('data-layout', value)
      await expect
        .poll(() =>
          page.evaluate(
            () => JSON.parse(localStorage.getItem('cmvue:preferences:v1') ?? '{}').layout,
          ),
        )
        .toBe(value)
    }
    await page.reload()
    await expect(page.locator('html')).toHaveAttribute('data-cm-layout', 'focus')
    appearance = await openAppearance(page)
    await appearance.getByLabel('Layout').selectOption('sidebar')
    await expect(page.locator('.cm-app-shell')).toHaveAttribute('data-layout', 'sidebar')
    await closeAppearance(appearance)

    if (width <= 768) {
      const menuButton = page.getByRole('button', { name: 'Menu' })
      await menuButton.click()
      const navigation = page.getByRole('dialog', { name: 'Invoice navigation', exact: true })
      await expect(navigation).toBeVisible()
      if (width === 360) {
        const links = navigation.getByRole('link')
        const firstLink = links.first()
        const lastLink = links.last()
        await expect(firstLink).toBeFocused()
        await lastLink.focus()
        await page.keyboard.press('Tab')
        await expect(firstLink).toBeFocused()
        await page.keyboard.press('Shift+Tab')
        await expect(lastLink).toBeFocused()
        await page.keyboard.press('Escape')
        await expect(navigation).toBeHidden()
        await expect(menuButton).toBeFocused()
        const focusTarget = await menuButton.evaluate((element) => {
          const rect = element.getBoundingClientRect()
          const x = rect.left + rect.width / 2
          const y = rect.top + rect.height / 2
          const hit = document.elementFromPoint(x, y)
          return {
            button: { x, y, width: rect.width, height: rect.height },
            hitTag: hit?.tagName ?? null,
            hitText: hit?.textContent?.trim() ?? null,
            hitIsButton: Boolean(hit && (hit === element || element.contains(hit))),
            inert: Boolean(element.closest('[inert]')),
            ariaHidden: Boolean(element.closest('[aria-hidden="true"]')),
            pointerEvents: getComputedStyle(element).pointerEvents,
          }
        })
        expect(focusTarget).toMatchObject({
          hitIsButton: true,
          inert: false,
          ariaHidden: false,
          pointerEvents: 'auto',
        })
        await menuButton.click()
        await expect(navigation).toBeVisible()
      }
    }
    await page.getByRole('link', { name: 'Invoices' }).click()
    await expect(page.getByRole('heading', { name: 'Invoice register' })).toBeVisible()
    const currencyEvidence = await assertBuiltCurrencyContract()
    await testInfo.attach('built-currency-contract.json', {
      body: JSON.stringify(currencyEvidence, null, 2),
      contentType: 'application/json',
    })
    await expect(page.getByText('No invoices on this page')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Create invoice' })).toBeVisible()
    await fits(page)

    if (width === 390 || width === 1440) {
      let appearance = await openAppearance(page)
      const mode = appearance.getByLabel('Color mode')
      for (const colorMode of ['light', 'dark']) {
        await mode.selectOption(colorMode)
        await expect(page.locator('html')).toHaveAttribute('data-cm-mode', colorMode)
        await closeAppearance(appearance)
        await page.screenshot({
          path: join(evidenceDir, `invoice-register-${colorMode}-${width}.png`),
          fullPage: true,
          animations: 'disabled',
        })
        if (colorMode === 'light') appearance = await openAppearance(page)
      }
      appearance = await openAppearance(page)
      await appearance.getByLabel('Color mode').selectOption('light')
      await closeAppearance(appearance)
    }

    const invoiceNumber = `INV-${width}`
    const createInvoiceButton = page.getByRole('button', { name: 'Create invoice' })
    if (width === 390) {
      await createInvoiceButton.click()
      const createDialog = page.getByRole('dialog', { name: 'Create invoice', exact: true })
      await expect(createDialog).toBeVisible()
      await expect(page.locator('#invoices-number')).toBeFocused()
      await page.keyboard.press('Escape')
      await expect(createDialog).toHaveCount(0)
      await expect(createInvoiceButton).toBeFocused()
    }
    await createInvoiceButton.scrollIntoViewIfNeeded()
    const createInvoiceTarget = await createInvoiceButton.evaluate((button) => {
      const rect = button.getBoundingClientRect()
      const x = rect.left + rect.width / 2
      const y = rect.top + rect.height / 2
      const hit = document.elementFromPoint(x, y)
      return {
        x,
        y,
        hitIsButton: Boolean(hit && (hit === button || button.contains(hit))),
        hitTag: hit?.tagName ?? null,
        hitClass: typeof hit?.className === 'string' ? hit.className : '',
        hitText: hit?.textContent?.trim()?.slice(0, 80) ?? null,
        buttonRect: { left: rect.left, top: rect.top, width: rect.width, height: rect.height },
        pointerEvents: getComputedStyle(button).pointerEvents,
      }
    })
    expect(createInvoiceTarget.hitIsButton, JSON.stringify(createInvoiceTarget)).toBe(true)
    await page.mouse.click(createInvoiceTarget.x, createInvoiceTarget.y)
    await expect(page.getByRole('dialog', { name: 'Create invoice', exact: true })).toBeVisible()
    await page.locator('#invoices-number').fill(invoiceNumber)
    await page.locator('#invoices-customer').fill('Northwind Studio')
    await page.locator('#invoices-amount_cents').fill('12345')
    await page.locator('#invoices-memo').fill('Created in the browser flow')
    await page.getByRole('button', { name: 'Save invoice' }).click()

    const row = page.getByRole('row').filter({ hasText: invoiceNumber })
    await expect(row).toContainText('$123.45')
    await expect(row).toContainText('Northwind Studio')
    if (width === 390) {
      const savedStatus = page.getByRole('status').filter({ hasText: 'Record saved.' })
      await expect(savedStatus).toBeVisible()
      expect(
        await savedStatus.locator('button, a[href], input, select, textarea, [tabindex]').count(),
      ).toBe(0)
      await expect(page.locator('nav[aria-label="Table pagination"]')).toHaveCount(1)

      const scrollArea = page.getByRole('region', { name: /Invoice register.*scroll area/ })
      await scrollArea.scrollIntoViewIfNeeded()
      const initialGeometry = await scrollArea.evaluate((element) => {
        const area = element as HTMLElement
        const bounds = area.getBoundingClientRect()
        const first = area.querySelector<HTMLElement>('thead th[data-column-key="number"]')!
        const last = area.querySelector<HTMLElement>('thead th[data-column-key="memo"]')!
        return {
          clientWidth: area.clientWidth,
          scrollWidth: area.scrollWidth,
          viewportLeft: bounds.left,
          viewportRight: bounds.right,
          firstLeft: first.getBoundingClientRect().left,
          lastRight: last.getBoundingClientRect().right,
        }
      })
      expect(initialGeometry.scrollWidth).toBeGreaterThan(initialGeometry.clientWidth)
      expect(initialGeometry.firstLeft).toBeGreaterThanOrEqual(initialGeometry.viewportLeft - 1)
      expect(initialGeometry.firstLeft).toBeLessThanOrEqual(initialGeometry.viewportLeft + 2)
      expect(initialGeometry.lastRight).toBeGreaterThan(initialGeometry.viewportRight + 1)

      const scrollBounds = await scrollArea.boundingBox()
      if (!scrollBounds) throw new Error('Invoice table scroll area has no browser bounds.')
      await page.mouse.move(
        scrollBounds.x + scrollBounds.width / 2,
        scrollBounds.y + scrollBounds.height / 2,
      )
      await page.mouse.wheel(420, 0)
      await expect
        .poll(() => scrollArea.evaluate((element) => (element as HTMLElement).scrollLeft))
        .toBeGreaterThan(0)
      await scrollArea.focus()
      const wheelPosition = await scrollArea.evaluate(
        (element) => (element as HTMLElement).scrollLeft,
      )
      await page.keyboard.press('ArrowRight')
      await expect
        .poll(() => scrollArea.evaluate((element) => (element as HTMLElement).scrollLeft))
        .toBeGreaterThan(wheelPosition)
      // End is vertical navigation; set the exact horizontal edge for geometry checks.
      const maxScrollLeft = await scrollArea.evaluate((element) => {
        const area = element as HTMLElement
        return area.scrollWidth - area.clientWidth
      })
      await scrollArea.evaluate((element) => {
        const area = element as HTMLElement
        area.scrollLeft = area.scrollWidth - area.clientWidth
      })
      await expect
        .poll(() => scrollArea.evaluate((element) => (element as HTMLElement).scrollLeft))
        .toBeGreaterThanOrEqual(maxScrollLeft - 1)
      const endGeometry = await scrollArea.evaluate((element) => {
        const area = element as HTMLElement
        const bounds = area.getBoundingClientRect()
        const first = area.querySelector<HTMLElement>('thead th[data-column-key="number"]')!
        const last = area.querySelector<HTMLElement>('thead th[data-column-key="memo"]')!
        return {
          maxScrollLeft: area.scrollWidth - area.clientWidth,
          scrollLeft: area.scrollLeft,
          viewportLeft: bounds.left,
          viewportRight: bounds.right,
          firstLeft: first.getBoundingClientRect().left,
          lastRight: last.getBoundingClientRect().right,
        }
      })
      expect(endGeometry.scrollLeft).toBeGreaterThanOrEqual(endGeometry.maxScrollLeft - 1)
      expect(endGeometry.firstLeft).toBeGreaterThanOrEqual(endGeometry.viewportLeft - 1)
      expect(endGeometry.firstLeft).toBeLessThanOrEqual(endGeometry.viewportLeft + 2)
      expect(endGeometry.lastRight).toBeLessThanOrEqual(endGeometry.viewportRight + 1)

      const actionGeometry = await scrollArea.evaluate((element, number) => {
        const area = element as HTMLElement
        const bounds = area.getBoundingClientRect()
        const header = area.querySelector<HTMLElement>('thead th.cm-data-table__action-cell')
        const invoiceRow = [...area.querySelectorAll<HTMLTableRowElement>('tbody tr')].find(
          (candidate) => candidate.querySelector('a')?.textContent?.trim() === number,
        )
        const cell = invoiceRow?.querySelector<HTMLElement>('td.cm-data-table__action-cell')
        const trigger = cell?.querySelector<HTMLButtonElement>('.cm-data-table__row-action-trigger')
        if (!header || !cell || !trigger) {
          throw new Error('Invoice row action area was not rendered in the table.')
        }
        const rect = (target: HTMLElement) => {
          const value = target.getBoundingClientRect()
          return { left: value.left, right: value.right }
        }
        return {
          viewportLeft: bounds.left,
          viewportRight: bounds.right,
          header: rect(header),
          cell: rect(cell),
          trigger: rect(trigger),
        }
      }, invoiceNumber)
      expect(actionGeometry.header.left).toBeGreaterThanOrEqual(actionGeometry.viewportLeft - 1)
      expect(actionGeometry.header.right).toBeLessThanOrEqual(actionGeometry.viewportRight + 1)
      expect(actionGeometry.cell.left).toBeGreaterThanOrEqual(actionGeometry.viewportLeft - 1)
      expect(actionGeometry.cell.right).toBeLessThanOrEqual(actionGeometry.viewportRight + 1)
      expect(actionGeometry.trigger.left).toBeGreaterThanOrEqual(actionGeometry.cell.left - 1)
      expect(actionGeometry.trigger.right).toBeLessThanOrEqual(actionGeometry.cell.right + 1)
      expect(actionGeometry.trigger.left).toBeGreaterThanOrEqual(actionGeometry.viewportLeft - 1)
      expect(actionGeometry.trigger.right).toBeLessThanOrEqual(actionGeometry.viewportRight + 1)

      await page.setViewportSize({ width: 390, height: 480 })
      const content = page.locator('.cm-app-shell__content')
      const topbar = page.locator('.cm-app-shell__topbar')
      const initialTopbarTop = await topbar.evaluate(
        (element) => element.getBoundingClientRect().top,
      )
      await content.hover()
      await page.mouse.wheel(0, 1600)
      await expect
        .poll(() => content.evaluate((element) => (element as HTMLElement).scrollTop))
        .toBeGreaterThan(0)
      await expect
        .poll(() =>
          content.evaluate((element) => {
            const region = element as HTMLElement
            return region.scrollTop + region.clientHeight >= region.scrollHeight - 1
          }),
        )
        .toBe(true)
      await expect
        .poll(() => topbar.evaluate((element) => element.getBoundingClientRect().top))
        .toBe(initialTopbarTop)
      await page.mouse.wheel(0, -1800)
      await expect
        .poll(() => content.evaluate((element) => (element as HTMLElement).scrollTop))
        .toBe(0)
      await expect
        .poll(() => topbar.evaluate((element) => element.getBoundingClientRect().top))
        .toBe(initialTopbarTop)
    }
    await fits(page)
    await page.screenshot({
      path: join(evidenceDir, `invoice-desk-${width}.png`),
      fullPage: true,
      animations: 'disabled',
    })

    if (width === 1280) {
      await row.getByRole('button', { name: /Actions for row/ }).click()
      const rowMenu = page.getByRole('menu', { name: 'Row actions' })
      const editAction = rowMenu.getByRole('menuitem', { name: 'Edit', exact: true })
      await expect(editAction).toBeFocused()
      await page.keyboard.press('Enter')
      const rowEditor = page.getByRole('dialog', { name: 'Edit invoice', exact: true })
      await expect(rowEditor).toBeVisible()
      await expect(page.locator('#invoices-number')).toHaveValue(invoiceNumber)
      await page.keyboard.press('Escape')
      await expect(rowEditor).toHaveCount(0)
    }

    await row.getByRole('link', { name: invoiceNumber }).click()
    await expect(page.getByRole('heading', { name: invoiceNumber })).toBeVisible()
    await expect(page.getByText('Created in the browser flow')).toBeVisible()
    await page.screenshot({
      path: join(evidenceDir, `invoice-detail-${width}.png`),
      fullPage: true,
      animations: 'disabled',
    })
    await page.getByRole('button', { name: 'Edit invoice' }).click()
    await expect(page).toHaveURL(/\/invoices\?edit=/)
    await expect(page.getByRole('heading', { name: 'Edit invoice' })).toBeVisible()
    await expect(page.locator('#invoices-number')).toHaveValue(invoiceNumber)
    await expect(page.locator('#invoices-memo')).toHaveValue('Created in the browser flow')
    await page.locator('#invoices-memo').fill('Edited from invoice details')

    const invoiceResponses: Promise<unknown>[] = []
    if (width === 1280) {
      const requests = new WeakMap<Request, { method: string; url: string; requestBody: unknown }>()
      page.on('request', (request) => {
        const method = request.method()
        const pathname = new URL(request.url()).pathname
        const isInvoiceRequest =
          (method === 'PATCH' && /^\/api\/v1\/invoices\/[^/]+$/.test(pathname)) ||
          (method === 'GET' && pathname === '/api/v1/invoices') ||
          (method === 'GET' && /^\/api\/v1\/invoices\/[^/]+$/.test(pathname))
        if (isInvoiceRequest) {
          requests.set(request, {
            method,
            url: request.url(),
            requestBody: safeJson(request.postData()),
          })
        }
      })
      page.on('response', (response: Response) => {
        const request = response.request()
        const metadata = requests.get(request)
        if (metadata) {
          invoiceResponses.push(
            response
              .json()
              .catch(() => ({ bodyUnavailable: true }))
              .then((body) => ({ ...metadata, status: response.status(), responseBody: body })),
          )
        }
      })
    }

    const attachDiagnostics = async () => {
      if (width === 1280) {
        await testInfo.attach('invoice-update-http-diagnostics.json', {
          body: JSON.stringify(await Promise.all(invoiceResponses), null, 2),
          contentType: 'application/json',
        })
      }
    }

    const patchResponse = page.waitForResponse(
      (response) =>
        response.request().method() === 'PATCH' &&
        /^\/api\/v1\/invoices\/[^/]+$/.test(new URL(response.url()).pathname),
    )
    await page.getByRole('button', { name: 'Save invoice' }).click()
    try {
      const response = await patchResponse
      expect(response.status()).toBe(200)
      const requestBody = safeJson(response.request().postData()) as Record<string, unknown> | null
      expect(requestBody).toMatchObject({ memo: 'Edited from invoice details', version: 1 })
      const responseBody = (await response.json()) as Record<string, unknown>
      const updatedInvoice = (responseBody.data ?? responseBody) as Record<string, unknown>
      expect(updatedInvoice).toMatchObject({
        memo: 'Edited from invoice details',
        version: 2,
      })
      await expect(row).toContainText('Edited from invoice details')
      await row.getByRole('link', { name: invoiceNumber }).click()
      await expect(page.getByText('Edited from invoice details')).toBeVisible()
      await expect(page.getByRole('button', { name: 'Edit invoice' })).toBeVisible()
    } finally {
      await attachDiagnostics()
    }

    await page.getByRole('link', { name: 'Back to register', exact: true }).click()
    await expect(page).toHaveURL(/\/invoices$/)
    const deleteConfirmation = page.waitForEvent('dialog').then(async (dialog) => {
      expect(dialog.type()).toBe('confirm')
      const message = dialog.message()
      await dialog.accept()
      return message
    })
    const deleteResponse = page.waitForResponse(
      (response) =>
        response.request().method() === 'DELETE' &&
        /^\/api\/v1\/invoices\/[^/]+$/.test(new URL(response.url()).pathname),
    )
    await row.getByRole('button', { name: /Actions for row/ }).click()
    const rowMenu = page.getByRole('menu', { name: 'Row actions' })
    const editAction = rowMenu.getByRole('menuitem', { name: 'Edit', exact: true })
    const deleteAction = rowMenu.getByRole('menuitem', { name: 'Delete', exact: true })
    await expect(editAction).toBeFocused()
    await page.keyboard.press('ArrowDown')
    await expect(deleteAction).toBeVisible()
    await expect(deleteAction).toBeFocused()
    await page.keyboard.press('Enter')
    expect(await deleteConfirmation).toContain('Delete this record?')
    expect((await deleteResponse).status()).toBe(204)
    await expect(page.getByText('No invoices on this page')).toBeVisible()

    await page.getByRole('button', { name: 'Sign out' }).click()
    await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible()
    expect(errors).toEqual([])
  })
}
