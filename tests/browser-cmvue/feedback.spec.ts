import { expect, test } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.goto('/')
})

test('toast keeps its inline default and groups opt-in viewport notifications', async ({ page }) => {
  const inlineToast = page.locator('main > .cm-toast')
  await expect(inlineToast).toBeVisible()
  expect(await inlineToast.evaluate((element) => getComputedStyle(element).position)).toBe('static')
  await expect(page.locator('body > .cm-toast-viewport')).toHaveCount(0)

  await page.getByRole('button', { name: 'Show viewport toast' }).click()
  const viewportToast = page.locator('.cm-toast').filter({
    has: page.getByText('Viewport notification.', { exact: true }),
  })
  await expect(viewportToast).toBeVisible()
  const bodyHost = page.locator('body > .cm-toast-viewport')
  await expect(bodyHost).toHaveCount(1)
  await expect(bodyHost.locator('.cm-toast')).toHaveCount(1)
  expect(await bodyHost.evaluate((element) => getComputedStyle(element).zIndex)).toBe('70')

  await page.getByRole('button', { name: 'Show second viewport toast' }).click()
  await expect(bodyHost.locator('.cm-toast')).toHaveCount(2)
  await expect(viewportToast.getByRole('button', { name: 'Dismiss notification' })).toBeVisible()
  await viewportToast.getByRole('button', { name: 'Dismiss notification' }).click()
  await expect(viewportToast).toHaveCount(0)
  await expect(bodyHost.locator('.cm-toast')).toHaveCount(1)
  await bodyHost.getByRole('button', { name: 'Dismiss notification' }).click()
  await expect(bodyHost).toHaveCount(0)
})

test('viewport notifications and tooltips stay in the active modal top layer', async ({ page }) => {
  await page.getByRole('button', { name: 'Show viewport toast' }).click()
  await page.getByRole('button', { name: 'Open modal' }).click()

  const modal = page.locator('dialog.cm-modal')
  await expect(modal).toBeVisible()
  await expect(modal).toHaveAttribute('open', '')
  expect(
    await page.evaluate(() => document.documentElement.matches(':has(dialog:modal)')),
  ).toBe(true)
  expect(
    await page.evaluate(() => getComputedStyle(document.documentElement).overflow),
  ).toBe('hidden')
  expect(
    await page.evaluate(() => {
      const dialog = document.querySelector('dialog:modal')
      return Boolean(dialog?.contains(document.activeElement))
    }),
  ).toBe(true)

  const toast = page.locator('.cm-toast').filter({
    has: page.getByText('Viewport notification.', { exact: true }),
  })
  await expect(toast).toBeVisible()
  expect(await toast.evaluate((element) => Boolean(element.closest('dialog:modal')))).toBe(true)
  expect(
    await toast.evaluate((element) => getComputedStyle(element.parentElement!).zIndex),
  ).toBe('70')

  const trigger = page.getByRole('button', { name: 'Tooltip trigger' })
  await trigger.focus()
  const tooltip = page.locator('.cm-tooltip')
  await expect(tooltip).toBeVisible()
  await expect(page.getByRole('tooltip')).toHaveCount(1)
  expect(await tooltip.evaluate((element) => Boolean(element.closest('dialog:modal')))).toBe(true)
  expect(await tooltip.evaluate((element) => getComputedStyle(element).zIndex)).toBe('50')

  await page.keyboard.press('Escape')
  await expect(tooltip).toHaveCount(0)
  await expect(modal).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(modal).toHaveCount(0)
  await expect(page.getByTestId('close-reason')).toHaveText('escape')
  await expect(page.getByRole('button', { name: 'Open modal' })).toBeFocused()
  await expect(toast).toBeVisible()
  expect(await toast.evaluate((element) => element.closest('dialog'))).toBeNull()
})

test('modal Escape respects the controlled prop and close button restores focus', async ({ page }) => {
  await page.getByRole('button', { name: 'Toggle Escape' }).click()
  const opener = page.getByRole('button', { name: 'Open modal' })
  await opener.click()
  const modal = page.locator('dialog.cm-modal')
  await expect(modal).toBeVisible()

  await page.keyboard.press('Escape')
  await expect(modal).toBeVisible()
  await page.getByRole('button', { name: 'Close dialog' }).click()
  await expect(modal).toHaveCount(0)
  await expect(opener).toBeFocused()
  await expect(page.getByTestId('close-reason')).toHaveText('close-button')
})

test('drawer uses a viewport-width-safe right edge and closes from the backdrop', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 })
  const opener = page.getByRole('button', { name: 'Open drawer' })
  await opener.click()
  const drawer = page.locator('dialog.cm-drawer')
  await expect(drawer).toBeVisible()
  await expect(page.getByRole('button', { name: 'Drawer content' })).toBeFocused()
  await expect(page.getByRole('textbox', { name: 'Drawer first field' })).not.toBeFocused()
  expect(
    await drawer.evaluate((element) => {
      const rect = element.getBoundingClientRect()
      return rect.right <= window.innerWidth && rect.left >= 0
    }),
  ).toBe(true)
  expect(
    await page.evaluate(() => getComputedStyle(document.documentElement).overflow),
  ).toBe('hidden')

  await drawer.evaluate((element) =>
    element.dispatchEvent(new MouseEvent('click', { bubbles: true })),
  )
  await expect(drawer).toHaveCount(0)
  await expect(opener).toBeFocused()
  await expect(page.getByTestId('close-reason')).toHaveText('backdrop')
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
  ).toBe(true)
})
