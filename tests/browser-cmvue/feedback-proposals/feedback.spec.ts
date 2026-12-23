import { expect, test } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.goto('/')
})

test('toast keeps its inline default and groups opt-in viewport notifications', async ({
  page,
}) => {
  const inlineToast = page
    .getByRole('status')
    .filter({ hasText: 'Inline notification stays in flow.' })
  await expect(inlineToast).toBeVisible()
  expect(await inlineToast.evaluate((element) => getComputedStyle(element).position)).toBe('static')
  await expect(page.locator('body > .cm-toast-viewport')).toHaveCount(0)

  await page.getByRole('button', { name: 'Show viewport toast' }).click()
  const viewportToast = page
    .locator('.cm-toast')
    .filter({ has: page.getByText('Viewport notification.', { exact: true }) })
  await expect(viewportToast).toBeVisible()
  const bodyHost = page.locator('body > .cm-toast-viewport')
  await expect(bodyHost).toHaveCount(1)
  await expect(bodyHost.locator('.cm-toast')).toHaveCount(1)
  expect(await bodyHost.evaluate((element) => getComputedStyle(element).zIndex)).toBe('70')

  await page.getByRole('button', { name: 'Show second viewport toast' }).click()
  await expect(bodyHost.locator('.cm-toast')).toHaveCount(2)
  await expect(
    viewportToast.getByRole('button', { name: 'Dismiss notification' }).first(),
  ).toBeVisible()
  await viewportToast.getByRole('button', { name: 'Dismiss notification' }).first().click()
  await expect(viewportToast).toHaveCount(0)
  await expect(bodyHost.locator('.cm-toast')).toHaveCount(1)
})

test('viewport notifications and tooltips stay in the active modal top layer', async ({ page }) => {
  await page.getByRole('button', { name: 'Show viewport toast' }).click()
  await page.getByRole('button', { name: 'Open modal' }).click()

  const modal = page.getByRole('dialog', { name: 'Feedback modal' })
  await expect(modal).toBeVisible()
  await expect(modal).toHaveAttribute('open', '')
  expect(await page.evaluate(() => document.documentElement.matches(':has(dialog:modal)'))).toBe(
    true,
  )
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).overflow)).toBe(
    'hidden',
  )
  expect(
    await page.evaluate(() => {
      const dialog = document.querySelector('dialog:modal')
      return Boolean(dialog?.contains(document.activeElement))
    }),
  ).toBe(true)

  const toast = page
    .locator('.cm-toast')
    .filter({ has: page.getByText('Viewport notification.', { exact: true }) })
  await expect(toast).toBeVisible()
  expect(await toast.evaluate((element) => Boolean(element.closest('dialog:modal')))).toBe(true)
  const modalFlow = await modal.evaluate((element) => {
    const header = element.querySelector('.cm-modal__header')?.getBoundingClientRect()
    const viewport = element.querySelector('.cm-toast-viewport')?.getBoundingClientRect()
    const body = element.querySelector('.cm-modal__body')?.getBoundingClientRect()
    return {
      viewportPosition: viewport ? getComputedStyle(element.querySelector('.cm-toast-viewport')!).position : null,
      headerBottom: header?.bottom ?? null,
      viewportTop: viewport?.top ?? null,
      viewportBottom: viewport?.bottom ?? null,
      bodyTop: body?.top ?? null,
    }
  })
  expect(modalFlow.viewportPosition).toBe('relative')
  expect(modalFlow.headerBottom).not.toBeNull()
  expect(modalFlow.viewportTop).toBeGreaterThanOrEqual(modalFlow.headerBottom!)
  expect(modalFlow.bodyTop).toBeGreaterThanOrEqual(modalFlow.viewportBottom!)
  expect(await toast.evaluate((element) => getComputedStyle(element.parentElement!).zIndex)).toBe(
    '70',
  )

  const trigger = page.getByRole('button', { name: 'Tooltip trigger' })
  await trigger.focus()
  const tooltip = page.locator('.cm-tooltip')
  await expect(tooltip).toBeVisible()
  expect(await tooltip.evaluate((element) => Boolean(element.closest('dialog:modal')))).toBe(true)
  expect(await tooltip.evaluate((element) => getComputedStyle(element).zIndex)).toBe('50')

  await page.keyboard.press('Escape')
  await expect(tooltip).toHaveCount(0)
  await expect(modal).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(modal).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Open modal' })).toBeFocused()
  await expect(toast).toBeVisible()
  expect(await toast.evaluate((element) => element.closest('dialog'))).toBeNull()
})

test('modal Escape respects the controlled prop and close button restores focus', async ({
  page,
}) => {
  await page.getByRole('button', { name: 'Toggle Escape' }).click()
  const opener = page.getByRole('button', { name: 'Open modal' })
  await opener.click()
  const modal = page.getByRole('dialog', { name: 'Feedback modal' })
  await expect(modal).toBeVisible()

  await page.keyboard.press('Escape')
  await expect(modal).toBeVisible()
  await page.getByRole('button', { name: 'Close dialog' }).click()
  await expect(modal).toHaveCount(0)
  await expect(opener).toBeFocused()
  await expect(page.locator('output')).toHaveText('close-button')
})

test('drawer uses a viewport-width-safe right edge and closes from the backdrop', async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 720 })
  const opener = page.getByRole('button', { name: 'Open drawer' })
  await opener.click()
  const drawer = page.getByRole('dialog', { name: 'Feedback drawer' })
  await expect(drawer).toBeVisible()
  expect(
    await drawer.evaluate((element) => {
      const rect = element.getBoundingClientRect()
      return rect.right <= window.innerWidth && rect.left >= 0
    }),
  ).toBe(true)
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).overflow)).toBe(
    'hidden',
  )

  await drawer.evaluate((element) =>
    element.dispatchEvent(new MouseEvent('click', { bubbles: true })),
  )
  await expect(drawer).toHaveCount(0)
  await expect(opener).toBeFocused()
  await expect(page.locator('output')).toHaveText('backdrop')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  )
})

test('viewport toast does not block the drawer close action', async ({ page }) => {
  const opener = page.getByRole('button', { name: 'Open drawer' })
  await page.getByRole('button', { name: 'Show viewport toast' }).click()
  await opener.click()

  const drawer = page.getByRole('dialog', { name: 'Feedback drawer' })
  const toast = page
    .locator('.cm-toast')
    .filter({ has: page.getByText('Viewport notification.', { exact: true }) })
  const closeButton = drawer.getByRole('button', { name: 'Close panel' })
  await expect(drawer).toBeVisible()
  await expect(toast).toBeVisible()
  expect(await toast.evaluate((element) => Boolean(element.closest('dialog:modal')))).toBe(true)
  const drawerFlow = await drawer.evaluate((element) => {
    const header = element.querySelector('.cm-drawer__header')?.getBoundingClientRect()
    const viewport = element.querySelector('.cm-toast-viewport')?.getBoundingClientRect()
    const body = element.querySelector('.cm-drawer__body')?.getBoundingClientRect()
    return {
      viewportPosition: viewport ? getComputedStyle(element.querySelector('.cm-toast-viewport')!).position : null,
      headerBottom: header?.bottom ?? null,
      viewportTop: viewport?.top ?? null,
      viewportBottom: viewport?.bottom ?? null,
      bodyTop: body?.top ?? null,
    }
  })
  expect(drawerFlow.viewportPosition).toBe('relative')
  expect(drawerFlow.headerBottom).not.toBeNull()
  expect(drawerFlow.viewportTop).toBeGreaterThanOrEqual(drawerFlow.headerBottom!)
  expect(drawerFlow.bodyTop).toBeGreaterThanOrEqual(drawerFlow.viewportBottom!)
  expect(
    await closeButton.evaluate((element) => {
      const rect = element.getBoundingClientRect()
      const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2)
      return hit === element || element.contains(hit)
    }),
  ).toBe(true)

  await toast.getByRole('button', { name: 'Dismiss notification' }).click()
  await expect(toast).toHaveCount(0)
  await closeButton.click()
  await expect(drawer).toHaveCount(0)
  await expect(opener).toBeFocused()
  await expect(page.locator('output')).toHaveText('close-button')
})
test('viewport toast lets topbar controls receive pointer clicks', async ({ page }) => {
  await page.getByRole('button', { name: 'Show viewport toast' }).click()
  const toast = page
    .locator('.cm-toast')
    .filter({ has: page.getByText('Viewport notification.', { exact: true }) })
  await expect(toast).toBeVisible()

  await page.evaluate(() => {
    const button = document.createElement('button')
    button.type = 'button'
    button.textContent = 'Refresh navigation'
    button.setAttribute('aria-label', 'Refresh navigation')
    Object.assign(button.style, {
      position: 'fixed',
      insetBlockStart: '1rem',
      insetInlineEnd: '1rem',
      zIndex: '1',
    })
    button.addEventListener('click', () => {
      document.querySelector('output')!.textContent = 'navigation refreshed'
    })
    document.body.append(button)
  })

  const refresh = page.getByRole('button', { name: 'Refresh navigation', exact: true })
  await expect(refresh).toBeVisible()
  expect(
    await refresh.evaluate((element) => {
      const rect = element.getBoundingClientRect()
      const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2)
      return hit === element || element.contains(hit)
    }),
  ).toBe(true)
  await refresh.click()
  await expect(page.locator('output')).toHaveText('navigation refreshed')
  await expect(toast.getByRole('button', { name: 'Dismiss notification' })).toBeVisible()
})
