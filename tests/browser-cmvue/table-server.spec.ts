import { expect, test } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Server data table test' })).toBeVisible()
  await expect(page.getByTestId('request-count')).toHaveText('1')
  await expect(page.locator('[data-testid="summary-value"]')).toHaveText('101|777')
  await expect(page.getByTestId('request-state')).toHaveText('ready')
})

test('server page-size updates trigger one request and all-matching needs total plus summary', async ({
  page,
}) => {
  const table = page.locator('[data-cm-component="CmDataTable"]')
  const scope = table.locator('.cm-data-table__summary-scope')
  await expect(scope).toHaveText('All matching results')
  await expect(table.getByTestId('summary-value')).toHaveText('101|777')
  await expect(page.getByTestId('request-count')).toHaveText('1')

  await page.getByRole('button', { name: 'Remove server total' }).click()
  await expect(scope).toHaveText('Current page')
  await expect(table.getByTestId('summary-value')).toHaveText('current-page')

  await table.getByLabel('Rows per page').selectOption('20')
  await expect(page.getByTestId('request-count')).toHaveText('2')
  await expect(page.getByTestId('request-state')).toHaveText('loading')
  await expect(table.locator('tfoot')).toHaveCount(0)
  await expect(page.getByTestId('last-query')).toContainText('"page":1')
  await expect(page.getByTestId('last-query')).toContainText('"pageSize":20')
  await expect(page.getByTestId('request-state')).toHaveText('ready')
  await expect(scope).toHaveText('All matching results')
  await expect(table.getByTestId('summary-value')).toHaveText('101|777')
})

test('server summaries fall back to current-page when the aggregate is null', async ({ page }) => {
  const table = page.locator('[data-cm-component="CmDataTable"]')
  const scope = table.locator('.cm-data-table__summary-scope')

  await expect(scope).toHaveText('All matching results')
  await page.getByRole('button', { name: 'Clear server summary' }).click()
  await expect(scope).toHaveText('Current page')
  await expect(table.getByTestId('summary-value')).toHaveText('current-page')
})

test('server search discards stale responses and hides summaries during loading and error', async ({
  page,
}) => {
  const table = page.locator('[data-cm-component="CmDataTable"]')
  const search = table.getByRole('searchbox', { name: /search/i })
  const scope = table.locator('.cm-data-table__summary-scope')

  await search.fill('slow')
  await expect(page.getByTestId('request-count')).toHaveText('2')
  await expect(page.getByTestId('request-state')).toHaveText('loading')
  await expect(table.locator('tfoot')).toHaveCount(0)

  await search.fill('fast')
  await expect(page.getByTestId('request-count')).toHaveText('3')
  await expect(page.getByTestId('request-state')).toHaveText('ready')
  await expect(table.locator('tbody')).toContainText('result-fast')
  await page.waitForTimeout(320)
  await expect(table.locator('tbody')).toContainText('result-fast')
  await expect(table.locator('tbody')).not.toContainText('result-slow')
  await expect(scope).toHaveText('All matching results')
  await expect(table.getByTestId('summary-value')).toHaveText('101|777')

  await search.fill('failure')
  await expect(page.getByTestId('request-count')).toHaveText('4')
  await expect(page.getByTestId('request-state')).toHaveText('loading')
  await expect(table.locator('tfoot')).toHaveCount(0)
  await expect(page.getByTestId('request-state')).toHaveText('error')
  await expect(table.getByRole('alert')).toContainText('Synthetic query failure')
  await expect(table.locator('tfoot')).toHaveCount(0)
})

test('client filters, pagination, selection and row actions work with real rows', async ({
  page,
}) => {
  await page.goto('/features')
  const table = page.locator('[data-cm-component="CmDataTable"]')
  await expect(table.getByRole('table')).toHaveAccessibleName('People')
  await expect(table.locator('tbody tr')).toHaveCount(10)
  expect(
    await table.evaluate((element) => {
      const filters = element.querySelector('.cm-data-table__filters')
      const actions = element.querySelector('.cm-data-table__actions')
      return Boolean(
        filters &&
        actions &&
        filters.compareDocumentPosition(actions) & Node.DOCUMENT_POSITION_FOLLOWING,
      )
    }),
  ).toBe(true)

  const filter = table.getByRole('searchbox', { name: 'Filter Team' })
  await filter.fill('Design')
  await expect(table.locator('.cm-data-table__footer')).toContainText('30 results')
  await expect(table.locator('tbody tr')).toHaveCount(10)
  await expect(table.locator('tbody')).not.toContainText('Engineering')
  await table.getByRole('button', { name: 'Next page' }).click()
  await expect(table.locator('.cm-data-table__footer')).toContainText('Page 2 of 3')
  await expect(table.locator('tbody')).toContainText('Person 22')

  await table.getByLabel('Select row 22').check()
  await expect(page.getByTestId('selected-keys')).toHaveText('22')
  const selectedRow = table.locator('tbody tr.cm-data-table__row--selected')
  await expect(selectedRow).toHaveCount(1)
  await expect(selectedRow).toHaveClass(/cm-data-table__row--selected/)
  await expect(selectedRow).not.toHaveCSS('font-weight', '700')
  await table.getByTestId('clear-selection').click()
  await expect(page.getByTestId('selected-keys')).toHaveText('')

  await table.getByText('Person 22').click({ button: 'right' })
  await page.getByRole('menuitem', { name: 'Open record' }).click()
  await expect(page.getByTestId('action-result')).toHaveText('open:22')
})

test('column visibility and density preferences persist across reloads', async ({ page }) => {
  await page.goto('/features')
  const table = page.locator('[data-cm-component="CmDataTable"]')
  const displaySettings = table.locator('.cm-data-table__filters details').first()
  await displaySettings.locator('summary').click()
  await displaySettings.getByLabel('Amount').uncheck()
  await expect(table.getByRole('columnheader', { name: /Amount/ })).toHaveCount(0)
  await displaySettings.getByLabel('Density').selectOption('compact')
  await expect(table).toHaveAttribute('data-density', 'compact')

  await page.reload()
  const reloadedTable = page.locator('[data-cm-component="CmDataTable"]')
  await expect(reloadedTable).toHaveAttribute('data-density', 'compact')
  await expect(reloadedTable.getByRole('columnheader', { name: /Amount/ })).toHaveCount(0)
})

test('sorting, column reordering, pinning and keyboard resizing work', async ({ page }) => {
  await page.goto('/features')
  const table = page.locator('[data-cm-component="CmDataTable"]')
  await table.getByRole('button', { name: 'Amount' }).click()
  await table.getByRole('button', { name: 'Amount' }).click()
  await expect(table.locator('tbody tr').first()).toContainText('Person 60')

  const nameHeader = table.getByRole('columnheader', { name: /Name/ })
  const teamHeader = table.getByRole('columnheader', { name: /Team/ })
  await teamHeader.dragTo(nameHeader)
  const columnNames = await table.locator('thead th').allTextContents()
  expect(columnNames[1]).toContain('Team')
  expect(columnNames[2]).toContain('Name')

  await table.getByLabel('Team column options').click()
  await table.getByRole('button', { name: 'Pin start' }).click()
  await expect(table.getByRole('columnheader', { name: /Team/ })).toHaveCSS('position', 'sticky')
  const resizeHandle = table.getByRole('separator', { name: 'Resize Team column' })
  await resizeHandle.focus()
  await resizeHandle.press('ArrowRight')
  await expect(resizeHandle).toHaveAttribute('aria-valuenow', '152')
})

test('virtual scrolling limits rendered rows and exposes later records on scroll', async ({
  page,
}) => {
  await page.goto('/features?virtual=1')
  const table = page.locator('[data-cm-component="CmDataTable"]')
  expect(await table.locator('tbody tr').count()).toBeLessThan(60)
  const scroll = table.locator('.cm-data-table__scroll')
  await scroll.evaluate((element) => {
    element.scrollTop = element.scrollHeight
    element.dispatchEvent(new Event('scroll'))
  })
  await expect(table.locator('tbody')).toContainText('Person 60')
  expect(await table.locator('tbody tr').count()).toBeLessThan(60)
})

test('loading and error states hide data summaries and expose retry', async ({ page }) => {
  await page.goto('/features')
  const table = page.locator('[data-cm-component="CmDataTable"]')
  await page.getByRole('button', { name: 'Toggle loading' }).click()
  await expect(table.getByRole('status')).toContainText('Loading')
  await expect(table).toHaveAttribute('aria-busy', 'true')
  await page.getByRole('button', { name: 'Toggle error' }).click()
  await expect(table.getByRole('alert')).toContainText('Synthetic table error')
  await expect(table).not.toHaveAttribute('aria-busy', 'true')
  await expect(table.getByRole('button', { name: 'Retry' })).toBeVisible()
})
