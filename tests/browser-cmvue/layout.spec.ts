import { expect, test } from '@playwright/test'

for (const layout of ['sidebar', 'topbar', 'rail', 'workspace', 'focus']) {
  test(`${layout} layout keeps content, navigation and controls usable`, async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto(`/?layout=${layout}`)
    const shell = page.locator('.cm-app-shell')
    const topbar = page.locator('.cm-app-shell__topbar')
    const sidebar = page.locator('.cm-app-shell__sidebar')
    const content = page.locator('.cm-app-shell__content')
    await expect(shell).toHaveAttribute('data-layout', layout)
    await expect(page.getByRole('button', { name: 'Refresh' })).toBeVisible()
    if (layout === 'focus') await expect(sidebar).toBeHidden()
    else {
      const geometry = await Promise.all([
        topbar.boundingBox(),
        sidebar.boundingBox(),
        content.boundingBox(),
      ])
      expect(geometry[0]).not.toBeNull()
      expect(geometry[1]).not.toBeNull()
      expect(geometry[2]).not.toBeNull()
      if (layout === 'topbar') {
        expect(geometry[0]!.x).toBe(0)
        expect(geometry[1]!.y).toBeGreaterThanOrEqual(geometry[0]!.height - 1)
        expect(
          await page
            .locator('.cm-navigation__list')
            .evaluate((el) => getComputedStyle(el).flexDirection),
        ).toBe('row')
      } else {
        expect(geometry[1]!.y).toBe(0)
        expect(geometry[0]!.x).toBe(geometry[1]!.width)
        expect(geometry[2]!.x).toBe(geometry[1]!.width)
        expect(geometry[2]!.y).toBeGreaterThanOrEqual(geometry[0]!.height - 1)
      }
    }
    await page.getByRole('heading', { name: 'Navigation section 14' }).scrollIntoViewIfNeeded()
    await expect(page.locator('#section-14')).toBeInViewport()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  })
}

test('mobile page header keeps actions close to its title and description', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/?layout=sidebar')
  const geometry = await page.locator('.cm-page-header').evaluate((header) => {
    const copy = header.querySelector<HTMLElement>('.cm-page-header__copy')!
    const actions = header.querySelector<HTMLElement>('.cm-page-header__actions')!
    const copyBounds = copy.getBoundingClientRect()
    const actionsBounds = actions.getBoundingClientRect()
    return {
      copyHeight: copyBounds.height,
      actionGap: actionsBounds.top - copyBounds.bottom,
    }
  })
  expect(geometry.copyHeight).toBeLessThan(200)
  expect(geometry.actionGap).toBeLessThanOrEqual(20)
})

test('phone drawer opens by keyboard, traps focus, closes with Escape and returns focus', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/?layout=rail')
  const menu = page.getByRole('button', { name: 'Menu' })
  await expect(menu).toBeVisible()
  await menu.focus()
  await page.keyboard.press('Enter')
  await expect(page.locator('.cm-app-shell__sidebar')).toHaveAttribute('aria-modal', 'true')
  await expect(page.getByRole('link', { name: 'Navigation section 1', exact: true })).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  await expect(page.getByRole('link', { name: 'Navigation section 14', exact: true })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(menu).toBeFocused()
  await expect(page.locator('.cm-app-shell__sidebar')).not.toHaveAttribute('aria-modal', 'true')
})

test('mobile topbar and action controls wrap without horizontal overflow', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 })
  await page.goto('/?layout=topbar')
  await expect(page.getByRole('button', { name: 'Menu' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Refresh' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})

test('closed mobile drawer does not intercept menu clicks during its exit transition', async ({
  page,
}) => {
  await page.setViewportSize({ width: 360, height: 780 })
  await page.goto('/?layout=rail')
  const menu = page.getByRole('button', { name: 'Menu' })
  const drawer = page.locator('.cm-app-shell__sidebar')

  await menu.click()
  await expect(drawer).toHaveAttribute('aria-modal', 'true')
  await page.keyboard.press('Escape')
  await expect(menu).toBeFocused()

  const menuBounds = await menu.boundingBox()
  expect(menuBounds).not.toBeNull()
  const point = {
    x: menuBounds!.x + menuBounds!.width / 2,
    y: menuBounds!.y + menuBounds!.height / 2,
  }
  const menuReceivesHit = await page.evaluate(({ x, y }) => {
    const menu = document.elementFromPoint(x, y)
    const trigger = document.querySelector('.cm-app-shell__menu-button')
    return Boolean(trigger && menu && (trigger === menu || trigger.contains(menu)))
  }, point)
  expect(menuReceivesHit).toBe(true)

  await page.mouse.click(point.x, point.y)
  await expect(drawer).toHaveAttribute('aria-modal', 'true')
})

test('closing the mobile drawer during its focus delay keeps focus on the menu button', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/?layout=rail')
  const menu = page.getByRole('button', { name: 'Menu' })
  const drawer = page.locator('.cm-app-shell__sidebar')

  await menu.focus()
  await page.keyboard.press('Enter')
  await expect(drawer).toHaveAttribute('aria-modal', 'true')
  await page.keyboard.press('Escape')
  await expect(menu).toBeFocused()

  await page.waitForTimeout(250)
  await expect(menu).toBeFocused()
  await expect(drawer).not.toHaveAttribute('aria-modal', 'true')
  expect(await drawer.evaluate((element) => element.contains(document.activeElement))).toBe(false)
})
test('navigation focus does not scroll the application shell off the viewport', async ({
  page,
}) => {
  await page.setViewportSize({ width: 768, height: 1024 })
  await page.goto('/?layout=sidebar')
  const shell = page.locator('.cm-app-shell')
  const menu = page.getByRole('button', { name: 'Menu' })
  const drawer = page.locator('.cm-app-shell__sidebar')
  await expect(shell).toHaveAttribute('data-layout', 'sidebar')
  await expect(menu).toBeVisible()
  await menu.click()
  await expect(drawer).toHaveAttribute('aria-modal', 'true')

  await page
    .locator('.cm-navigation__list a')
    .first()
    .evaluate((link) => {
      link.addEventListener('click', (event) => event.preventDefault(), { once: true })
      link.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }))
    })
  await expect(drawer).not.toHaveAttribute('aria-modal', 'true')
  await expect.poll(async () => (await shell.boundingBox())?.y).toBe(0)
  await expect(
    page.getByRole('heading', { name: 'Navigation section 1', exact: true }),
  ).toBeVisible()
})
for (const viewport of [
  { name: 'tablet', width: 768, height: 1024 },
  { name: 'desktop', width: 1280, height: 800 },
  { name: 'phone', width: 390, height: 844 },
]) {
  test(`focus layout keeps its shell fixed and navigation reachable at ${viewport.name}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height })
    await page.goto('/?layout=focus')
    const shell = page.locator('.cm-app-shell')
    const content = page.locator('.cm-app-shell__content')
    const menu = page.getByRole('button', { name: 'Menu' })
    const drawer = page.getByRole('dialog', { name: 'Test navigation' })

    await expect(shell).toHaveAttribute('data-layout', 'focus')
    await expect(menu).toBeVisible()
    await expect(page.locator('.cm-app-shell__sidebar')).toBeHidden()
    await content.evaluate((element) => {
      element.scrollTop = element.scrollHeight
    })
    await expect.poll(() => content.evaluate((element) => element.scrollTop)).toBeGreaterThan(0)
    await expect.poll(async () => (await shell.boundingBox())?.y).toBe(0)
    expect(await page.evaluate(() => document.documentElement.scrollHeight)).toBeLessThanOrEqual(
      viewport.height,
    )

    await menu.click()
    await expect(drawer).toBeVisible()
    const navigationLink = drawer.getByRole('link', { name: 'Navigation section 1', exact: true })
    await expect(navigationLink).toBeVisible()
    await navigationLink.click()
    await expect(page).toHaveURL(/#section-1$/)
    await expect(page.locator('#section-1')).toBeInViewport()
    await expect.poll(async () => (await shell.boundingBox())?.y).toBe(0)
  })
}
for (const layout of ['sidebar', 'topbar', 'rail', 'workspace', 'focus']) {
  for (const viewport of [
    { name: 'tablet', width: 768, height: 1024 },
    { name: 'phone', width: 390, height: 844 },
  ]) {
    test(`${layout} layout keeps viewport top and navigation reachable at ${viewport.name}`, async ({
      page,
    }) => {
      await page.setViewportSize({ width: viewport.width, height: viewport.height })
      await page.goto(`/?layout=${layout}`)
      const shell = page.locator('.cm-app-shell')
      const content = page.locator('.cm-app-shell__content')
      const menu = page.getByRole('button', { name: 'Menu' })

      await expect(shell).toHaveAttribute('data-layout', layout)
      await content.evaluate((element) => {
        element.scrollTop = element.scrollHeight
      })
      await expect.poll(() => content.evaluate((element) => element.scrollTop)).toBeGreaterThan(0)
      await expect.poll(async () => (await shell.boundingBox())?.y).toBe(0)
      expect(await page.evaluate(() => document.documentElement.scrollHeight)).toBeLessThanOrEqual(
        viewport.height,
      )

      const targetLink = page.getByRole('link', {
        name: 'Navigation section 14',
        exact: true,
      })
      if (!(await targetLink.isVisible())) {
        await expect(menu).toBeVisible()
        await menu.click()
        await expect(page.getByRole('dialog', { name: 'Test navigation' })).toBeVisible()
      }
      await expect(targetLink).toBeVisible()
      await targetLink.click()
      await expect(page).toHaveURL(/#section-14$/)
      await expect(page.locator('#section-14')).toBeInViewport()
      await expect.poll(async () => (await shell.boundingBox())?.y).toBe(0)
    })
  }
}

test('CmDescriptions responds to container widths for five and six columns', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 })
  await page.goto('/?descriptionsTest=1')
  const columnsControl = page.getByLabel('Descriptions columns')
  const widthControl = page.getByLabel('Descriptions container width')
  const grid = page.locator('[data-testid="descriptions-host"] .cm-descriptions__grid')
  const expectedLayouts = [
    { width: '800', columns: null },
    { width: '700', columns: 3 },
    { width: '500', columns: 2 },
    { width: '360', columns: 1 },
  ]

  for (const configuredColumns of [5, 6]) {
    await columnsControl.selectOption(String(configuredColumns))
    for (const layout of expectedLayouts) {
      await widthControl.selectOption(layout.width)
      const geometry = await grid.evaluate((element) => {
        const tracks = getComputedStyle(element).gridTemplateColumns.trim().split(/\s+/).length
        const gridWidth = element.getBoundingClientRect().width
        const items = Array.from(element.querySelectorAll<HTMLElement>('.cm-descriptions__item'))
        return {
          tracks,
          gridWidth,
          wideItemWidth: items[0]!.getBoundingClientRect().width,
          mediumItemWidth: items[1]!.getBoundingClientRect().width,
        }
      })
      const expectedColumns = layout.columns ?? configuredColumns
      expect(geometry.tracks).toBe(expectedColumns)
      expect(Math.abs(geometry.gridWidth - geometry.wideItemWidth)).toBeLessThanOrEqual(1)

      if (layout.width !== '800') {
        expect(Math.abs(geometry.gridWidth - geometry.mediumItemWidth)).toBeLessThanOrEqual(1)
      } else {
        expect(geometry.mediumItemWidth).toBeLessThan(geometry.gridWidth)
      }
    }
  }
})
