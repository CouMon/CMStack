import { expect, test } from '@playwright/test'

async function contrastRatio(element) {
  return element.evaluate((node) => {
    const channels = (color) =>
      color
        .match(/[\d.]+/g)
        .slice(0, 3)
        .map(Number)
    const luminance = (color) => {
      const [red, green, blue] = channels(color).map((value) => {
        const channel = value / 255
        return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4
      })
      return 0.2126 * red + 0.7152 * green + 0.0722 * blue
    }
    const foreground = luminance(getComputedStyle(node).color)
    const background = luminance(getComputedStyle(node.closest('td')).backgroundColor)
    const lighter = Math.max(foreground, background)
    const darker = Math.min(foreground, background)
    return (lighter + 0.05) / (darker + 0.05)
  })
}

test('remote defaults stay unchanged and current-page transforms never alter server pagination', async ({
  page,
}) => {
  await page.goto('/', { waitUntil: 'domcontentloaded' })
  const table = page.locator('[data-cm-component="CmDataTable"]').first()
  const names = table.locator('tbody tr:not(.cm-data-table__empty) td:nth-child(2)')
  const footer = table.locator('.cm-data-table__footer')
  const queryCount = page.getByTestId('query-count')
  const latestQuery = page.getByTestId('latest-query')
  const latestSearch = page.getByTestId('latest-search')
  const latestFilters = page.getByTestId('latest-filters')
  const latestSort = page.getByTestId('latest-sort')

  const remoteDefault = page.getByTestId('remote-default')
  const remoteSearch = remoteDefault.getByRole('searchbox', { name: 'Search table' })
  await remoteSearch.fill('alpha')
  await expect(remoteDefault.locator('tbody')).toContainText('Gamma')
  await expect(remoteDefault.locator('tbody')).toContainText('Beta')
  await expect(remoteDefault.locator('.cm-data-table__footer')).toContainText('3 rows on this page')
  await expect(queryCount).toHaveText('1')
  await expect(latestQuery).toHaveText(
    JSON.stringify({ page: 1, pageSize: 20, search: 'alpha', filters: {}, sort: null }),
  )

  // Unknown totals and the API continuation flag remain authoritative.
  await expect(table.locator('tbody')).toContainText('Gamma')
  await expect(table.locator('tbody')).toContainText('Alpha')
  await expect(footer).toContainText('Page 2')
  await expect(footer).toContainText('3 results')
  await expect(table.getByRole('button', { name: 'Next page' })).toBeDisabled()
  await expect(queryCount).toHaveText('1')

  await table.getByRole('searchbox', { name: 'Search table' }).fill('alpha')
  await expect(table.locator('tbody')).toContainText('Alpha')
  await expect(table.locator('tbody')).not.toContainText('Gamma')
  await expect(footer).toContainText('Page 2')
  await expect(footer).toContainText('1 results')
  await expect(latestSearch).toHaveText('alpha')
  await expect(queryCount).toHaveText('1')
  await expect(names).toHaveCount(1)

  await table.getByRole('searchbox', { name: 'Search table' }).fill('')
  await table.getByRole('searchbox', { name: 'Filter Status' }).fill('Open')
  await expect(table.locator('tbody')).toContainText('Gamma')
  await expect(table.locator('tbody')).toContainText('Beta')
  await expect(table.locator('tbody')).not.toContainText('Alpha')
  await expect(footer).toContainText('Page 2')
  await expect(footer).toContainText('2 results')
  await expect(latestFilters).toHaveText(JSON.stringify({ status: 'Open' }))
  await expect(queryCount).toHaveText('1')

  await table.getByRole('button', { name: 'Name' }).click()
  await expect(names.nth(0)).toContainText('Beta')
  await expect(names.nth(1)).toContainText('Gamma')
  await expect(latestSort).toHaveText(JSON.stringify({ key: 'name', direction: 'asc' }))
  await expect(table.locator('.cm-data-table__summary-scope')).toHaveText('Current page')
  await expect(
    contrastRatio(table.locator('.cm-data-table__summary-scope')),
  ).resolves.toBeGreaterThanOrEqual(4.5)
  await expect(page.getByTestId('current-page-summary-scope')).toHaveText('current-page')
  await expect(footer).toContainText('Page 2')
  await expect(queryCount).toHaveText('1')

  await table.getByRole('button', { name: 'Previous page' }).click()
  await expect(footer).toContainText('Page 1')
  await expect(queryCount).toHaveText('2')
  await expect(latestQuery).toHaveText(
    JSON.stringify({ page: 1, pageSize: 3, search: '', filters: {}, sort: null }),
  )

  await table.getByLabel('Rows per page').selectOption('10')
  await expect(queryCount).toHaveText('3')
  await expect(latestQuery).toHaveText(
    JSON.stringify({ page: 1, pageSize: 10, search: '', filters: {}, sort: null }),
  )
  await expect(footer).toContainText('Page 1')
})

test('column display controls stay keyboard accessible and signal mobile overflow only when needed', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/', { waitUntil: 'domcontentloaded' })

  const table = page.locator('[data-cm-component="CmDataTable"]').nth(0)
  await expect(table.locator('.cm-data-table__heading details')).toHaveCount(0)
  const columnsTrigger = table.locator('.cm-data-table__filters details summary')
  await expect(columnsTrigger).toHaveAccessibleName('Columns')
  await columnsTrigger.focus()
  await page.keyboard.press('Enter')
  await expect(table.locator('details').first()).toHaveAttribute('open', '')

  const nameVisibility = table.getByRole('checkbox', { name: 'Name', exact: true })
  await page.keyboard.press('Tab')
  await expect(nameVisibility).toBeFocused()
  await page.keyboard.press('Tab')
  const nameFixedPosition = table.getByRole('combobox', { name: 'Name fixed position' })
  await expect(nameFixedPosition).toBeFocused()
  await page.keyboard.press('ArrowDown')
  await page.keyboard.press('Enter')
  await expect(nameFixedPosition).toHaveValue('start')
  await expect(table.locator('thead th[data-column-key="name"]')).toHaveAttribute(
    'data-fixed',
    'start',
  )
  await expect(nameFixedPosition).toBeFocused()

  await nameVisibility.focus()
  await page.keyboard.press('Space')
  await expect(table.locator('thead th[data-column-key="name"]')).toHaveCount(0)
  await page.keyboard.press('Space')
  await expect(table.locator('thead th[data-column-key="name"]')).toHaveAttribute(
    'data-fixed',
    'start',
  )

  await page.keyboard.press('Escape')
  await expect(columnsTrigger).toBeFocused()
  await expect(table.locator('details').first()).not.toHaveAttribute('open', '')

  const overflowTable = page.locator('[data-cm-component="CmDataTable"]').nth(2)
  await expect(overflowTable.locator('.cm-data-table__scroll-hint')).toBeVisible()
  const dimensions = await overflowTable.locator('.cm-data-table__scroll').evaluate((element) => ({
    clientWidth: element.clientWidth,
    scrollWidth: element.scrollWidth,
  }))
  expect(dimensions.scrollWidth).toBeGreaterThan(dimensions.clientWidth)

  await page.setViewportSize({ width: 1280, height: 900 })
  await expect(overflowTable.locator('.cm-data-table__scroll-hint')).toHaveCount(0)
})
