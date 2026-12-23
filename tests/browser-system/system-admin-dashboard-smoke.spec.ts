import { expect, test, type Page } from '@playwright/test'
import { mkdirSync } from 'node:fs'

const username = process.env.CM_WEB_USERNAME ?? 'r1-admin'
const password = process.env.CM_WEB_PASSWORD ?? 'R1-Synthetic-Admin-Password!'
const evidence = process.env.CM_WEB_EVIDENCE ?? 'reports/p2b-r1/system-admin'
const viewports = [
  { width: 1920, height: 1080 },
  { width: 1440, height: 900 },
  { width: 1280, height: 800 },
  { width: 768, height: 1024 },
  { width: 390, height: 844 },
] as const

async function expectDashboardHealth(page: Page, state: 'online' | 'unavailable', label: string) {
  const health = page.locator('.overview-health')
  await expect(health, label).toHaveAttribute('data-state', state)
  await expect(health, label).toContainText(state === 'online' ? 'Online' : 'Unavailable')
}

async function expectNoHorizontalOverflow(page: Page, label: string) {
  const dimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    document: document.documentElement.scrollWidth,
    body: document.body.scrollWidth,
  }))
  expect(
    dimensions.document,
    `${label}: document overflow ${JSON.stringify(dimensions)}`,
  ).toBeLessThanOrEqual(dimensions.viewport)
  expect(
    dimensions.body,
    `${label}: body overflow ${JSON.stringify(dimensions)}`,
  ).toBeLessThanOrEqual(dimensions.viewport)
}

async function expectDashboardRegionsFit(page: Page, label: string) {
  const regions = await page
    .locator('.overview-heading > *, .overview-summary > *, .overview-groups > *')
    .evaluateAll((elements) => {
      const visible = elements.filter((element) => getComputedStyle(element).display !== 'none')
      return visible.map((element) => {
        const rect = element.getBoundingClientRect()
        return {
          name: element.className.toString(),
          left: rect.left,
          right: rect.right,
          top: rect.top,
          bottom: rect.bottom,
        }
      })
    })
  const viewportWidth = await page.evaluate(() => document.documentElement.clientWidth)
  for (const region of regions) {
    expect(region.left, `${label}: ${region.name} left edge`).toBeGreaterThanOrEqual(-1)
    expect(region.right, `${label}: ${region.name} right edge`).toBeLessThanOrEqual(
      viewportWidth + 1,
    )
  }
  for (let left = 0; left < regions.length; left += 1) {
    for (let right = left + 1; right < regions.length; right += 1) {
      const a = regions[left]
      const b = regions[right]
      const intersectionWidth = Math.min(a.right, b.right) - Math.max(a.left, b.left)
      const intersectionHeight = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)
      expect(
        intersectionWidth > 1 && intersectionHeight > 1,
        `${label}: ${a.name} overlaps ${b.name}`,
      ).toBe(false)
    }
  }
}

test('System Admin dashboard health and responsive viewports', async ({ page }) => {
  test.setTimeout(60_000)

  await page.goto('/')
  await page.getByLabel(/^Username(?:\s*\*|\s+Optional)?$/).fill(username)
  await page.getByLabel(/^Password(?:\s*\*|\s+Optional)?$/).fill(password)
  const loginResponse = page.waitForResponse(
    (response) =>
      response.request().method() === 'POST' &&
      new URL(response.url()).pathname === '/api/v1/auth/login',
  )
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  expect((await loginResponse).status()).toBe(200)
  await expect(page.getByRole('heading', { name: 'Dashboard', exact: true })).toBeVisible()
  await expect(
    page.getByRole('heading', { name: 'Workspace at a glance', exact: true }),
  ).toBeVisible()
  await expectDashboardHealth(page, 'online', 'healthy readiness response')

  await page.route('**/health/ready', (route) => route.abort('failed'))
  await page.goto('/dashboard')
  await expectDashboardHealth(page, 'unavailable', 'unreachable readiness endpoint')

  for (const viewport of viewports) {
    const label = `${viewport.width}x${viewport.height}`
    await page.setViewportSize(viewport)
    await expectDashboardHealth(page, 'unavailable', `${label} health badge`)
    await expect(
      page.getByRole('heading', { name: 'Workspace at a glance', exact: true }),
    ).toBeVisible()
    await expect(
      page.getByRole('heading', { name: 'Workspace modules', exact: true }),
    ).toBeVisible()
    const coreLinks = page.locator('.overview-link')
    await expect(coreLinks).toHaveCount(6)
    await expect(coreLinks.filter({ has: page.getByText('Users', { exact: true }) })).toHaveCount(1)
    await expect(
      coreLinks.filter({ has: page.getByText('Operation audit', { exact: true }) }),
    ).toHaveCount(1)
    await expectNoHorizontalOverflow(page, label)
    await expectDashboardRegionsFit(page, label)

    for (const link of [
      coreLinks.filter({ has: page.getByText('Users', { exact: true }) }),
      coreLinks.filter({ has: page.getByText('Operation audit', { exact: true }) }),
    ]) {
      await link.scrollIntoViewIfNeeded()
      await expect(link).toBeVisible()
      const bounds = await link.boundingBox()
      expect(bounds, `${label}: core module link has layout bounds`).not.toBeNull()
      expect(
        bounds!.x,
        `${label}: core module link is horizontally reachable`,
      ).toBeGreaterThanOrEqual(0)
      expect(
        bounds!.x + bounds!.width,
        `${label}: core module link fits viewport`,
      ).toBeLessThanOrEqual(viewport.width)
    }

    if (viewport.width === 1280 || viewport.width === 390) {
      mkdirSync(evidence, { recursive: true })
      await page.evaluate(() => {
        window.scrollTo(0, 0)
        document.querySelectorAll<HTMLElement>('body *').forEach((element) => {
          if (element.scrollTop > 0) element.scrollTop = 0
        })
      })
      await page.screenshot({ path: `${evidence}/dashboard-${label}.png`, fullPage: true })
    }
  }
})
