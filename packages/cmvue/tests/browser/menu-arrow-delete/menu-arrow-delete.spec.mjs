import { expect, test } from '@playwright/test'

test('ArrowDown keeps Delete focused without scrolling the table container', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 860 })
  await page.goto('/', { waitUntil: 'domcontentloaded' })

  const viewport = page.getByTestId('app-shell-content')
  const table = page.getByRole('table', { name: 'Keyboard menu regression' })
  const trigger = table.getByRole('button', { name: 'Actions for row 24' })
  await trigger.scrollIntoViewIfNeeded()
  await expect(trigger).toBeVisible()
  await trigger.click()

  const menu = page.getByRole('menu', { name: 'Row actions' })
  const edit = menu.getByRole('menuitem', { name: 'Edit' })
  const remove = menu.getByRole('menuitem', { name: 'Delete' })
  await edit.focus({ preventScroll: true })
  await expect(edit).toBeFocused()
  const scrollTopBefore = await viewport.evaluate((element) => element.scrollTop)

  await page.keyboard.press('ArrowDown')
  await expect(remove).toBeFocused()
  await expect(menu).toBeVisible()
  await expect(viewport).toHaveJSProperty('scrollTop', scrollTopBefore)

  await page.keyboard.press('Enter')
  await expect(page.getByTestId('last-action')).toHaveText('delete:24')
  await expect(table.getByRole('row')).toHaveCount(24)
  await expect(table.getByRole('button', { name: 'Actions for row 24' })).toHaveCount(0)
  await expect(menu).toHaveCount(0)
})
