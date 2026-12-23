import { expect, test } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 })
  await page.goto('/')
})

test('descriptions preserve semantic slots and adapt five/six columns to container width', async ({
  page,
}) => {
  const host = page.getByTestId('details-host')
  const grid = host.locator('.cm-descriptions__grid')
  const count = async () =>
    grid.evaluate(
      (element) => getComputedStyle(element).gridTemplateColumns.trim().split(/\s+/).length,
    )

  await expect(page.getByText('Invoice reference', { exact: true })).toBeVisible()
  await expect(page.locator('.cm-descriptions__value strong')).toHaveText('$1,234.56')
  for (const columns of [5, 6]) {
    await page.getByLabel('Column count').selectOption(String(columns))
    for (const width of [700, 500, 360]) {
      await page.getByLabel('Detail width').selectOption(String(width))
      await expect.poll(count).toBe(width === 700 ? 3 : width === 500 ? 2 : 1)
      const availableWidth = await host.evaluate((element) => element.clientWidth)
      const itemWidths = await grid
        .locator('.cm-descriptions__item')
        .evaluateAll((items) => items.map((item) => item.getBoundingClientRect().width))
      expect(
        itemWidths.every((itemWidth) => itemWidth > 0 && itemWidth <= availableWidth + 1),
      ).toBe(true)
    }
  }

  await page.getByLabel('Descriptions state').selectOption('loading')
  await expect(page.locator('.cm-descriptions [role="status"]')).toHaveText('Loading invoice…')
  await expect(page.locator('.cm-descriptions')).toHaveAttribute('aria-busy', 'true')
  await page.getByLabel('Descriptions state').selectOption('error')
  await expect(page.locator('.cm-descriptions [role="alert"]')).toHaveText(
    'Unable to load invoice details.',
  )
  await page.getByLabel('Descriptions state').selectOption('empty')
  await expect(page.locator('.cm-descriptions [role="status"]')).toHaveText('No invoice details.')
})

test('drawer honors side, Escape control, close event, focus return and toast semantics', async ({
  page,
}) => {
  const success = page.locator('.cm-toast[data-tone="success"]')
  const error = page.locator('.cm-toast[data-tone="error"]')
  await expect(success).toHaveAttribute('role', 'status')
  await expect(success.getByRole('button', { name: 'Dismiss notification' })).toHaveCount(0)
  await expect(error).toHaveAttribute('role', 'alert')

  const opener = page.getByRole('button', { name: 'Open test drawer' })
  await opener.click()
  const drawer = page.getByRole('dialog', { name: 'Invoice actions' })
  await expect(drawer).toBeVisible()
  await expect(drawer).toHaveAttribute('data-side', 'left')
  const bounds = await drawer.boundingBox()
  expect(bounds).not.toBeNull()
  expect(bounds!.x).toBe(0)
  expect(bounds!.height).toBe(900)
  await page.keyboard.press('Escape')
  await expect(drawer).toBeVisible()
  await page.getByRole('button', { name: 'Close panel' }).click()
  await expect(drawer).toHaveCount(0)
  await expect(page.getByTestId('drawer-close-reason')).toHaveText('close-button')
  await expect(opener).toBeFocused()

  await page.getByLabel('Drawer Escape setting').check()
  await page.getByLabel('Drawer side').selectOption('right')
  await opener.click()
  const rightDrawer = page.getByRole('dialog', { name: 'Invoice actions' })
  await expect(rightDrawer).toHaveAttribute('data-side', 'right')
  const rightBounds = await rightDrawer.boundingBox()
  expect(rightBounds).not.toBeNull()
  expect(rightBounds!.x + rightBounds!.width).toBe(1280)
  await page.keyboard.press('Escape')
  await expect(rightDrawer).toHaveCount(0)
  await expect(page.getByTestId('drawer-close-reason')).toHaveText('escape')
  await expect(opener).toBeFocused()
})

test('shell navigation changes the hash and scrolls the target into view', async ({ page }) => {
  const shell = page.locator('.cm-app-shell')
  await expect(shell).toHaveAttribute('data-layout', 'sidebar')
  await page.getByRole('link', { name: 'Invoices', exact: true }).click()
  await expect(page).toHaveURL(/#invoices$/)
  await expect(page.getByRole('heading', { name: 'Feedback and drawer' })).toBeInViewport()
  await expect(page.getByRole('navigation', { name: 'Business sections' })).toBeVisible()
})

test('CmEmpty preserves its default h2 and supports nested h2 through h6 headings', async ({ page }) => {
  await expect(page.getByRole('heading', { name: 'Default empty state', level: 2 })).toBeVisible()

  const level = page.getByLabel('Empty heading level')
  for (const headingLevel of [2, 3, 4, 5, 6]) {
    await level.selectOption(String(headingLevel))
    await expect(
      page.getByRole('heading', { name: 'Nested empty state', level: headingLevel }),
    ).toBeVisible()
  }
})
