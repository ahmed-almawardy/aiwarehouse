/** Live checks of the admin area by role: dashboard metrics, the catalogue (view only; Admin/Dev can select and delete) and notifications. */
import { expect, test } from '@playwright/test'
import { LIVE, signIn, skipUnlessLive } from './helpers/live'

skipUnlessLive()

test('admin dashboard presents its metrics', async ({ page }) => {
  test.setTimeout(60_000) // menu, reloads and two filter loads: ~15 s alone, more beside a busy worker
  await signIn(page, LIVE.admin)
  await page.goto('/admin/dashboard')
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()
  await expect(page.getByText('Read-only access')).toHaveCount(0)
  // Menu: Products and Product inventory are plain links; Stocks In → Stock In, Received; Stock out → Stock Out, Withdrawals.
  const menu = page.locator('.admin-sidebar')
  await expect(menu.getByRole('link', { name: 'Products', exact: true })).toBeVisible()
  await expect(menu.getByRole('link', { name: 'Product inventory' })).toBeVisible()
  await menu.getByRole('button', { name: 'Stocks In' }).click()
  await expect(menu.getByRole('link', { name: 'Stock In' })).toBeVisible()
  await expect(menu.getByRole('link', { name: 'Received from merchants' })).toBeVisible()
  await menu.getByRole('button', { name: 'Stock out' }).click()
  await expect(menu.getByRole('link', { name: 'Withdrawals' })).toBeVisible()
  // The group holding the current page opens by itself.
  await menu.getByRole('link', { name: 'Withdrawals' }).click()
  await expect(page).toHaveURL(/withdrawals/)
  await expect(menu.getByRole('button', { name: 'Stock out' })).toHaveAttribute('aria-expanded', 'true')
  // Collapse to an icon strip and back; the choice survives a reload.
  await menu.getByRole('button', { name: 'Collapse menu' }).click()
  await expect(page.locator('.admin-shell')).toHaveClass(/nav-collapsed/)
  await expect.poll(async () => (await menu.boundingBox())!.width).toBeLessThan(90) // after the slide animation
  await page.reload()
  await expect(page.locator('.admin-shell')).toHaveClass(/nav-collapsed/)
  await menu.getByRole('button', { name: 'Expand menu' }).click()
  await expect(page.locator('.admin-shell')).not.toHaveClass(/nav-collapsed/)
  await page.goto('/admin/dashboard')

  // One filter, above every statistic; by default from the previous month until today (Cairo dates).
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Africa/Cairo' }).format(new Date())
  const [year, month, day] = today.split('-').map(Number) as [number, number, number]
  const monthAgo = new Date(Date.UTC(year, month - 2, Math.min(day, new Date(Date.UTC(year, month - 1, 0)).getUTCDate()))).toISOString().slice(0, 10)
  const filter = page.getByRole('region', { name: 'Dashboard filter' })
  await expect(filter.getByLabel('From', { exact: true })).toHaveValue(monthAgo)
  await expect(filter.getByLabel('To', { exact: true })).toHaveValue(today)
  const firstSection = await page.locator('.dashboard-filter, .dashboard-section-heading, .stock-analytics-section').first().getAttribute('class')
  expect(firstSection).toContain('dashboard-filter')
  const newProducts = page.locator('.metric-new .metric-value')
  await expect(newProducts).not.toHaveText('0')
  // A range before any product existed: every card follows it.
  await filter.getByLabel('From', { exact: true }).fill('2001-01-01')
  await filter.getByLabel('To', { exact: true }).fill('2001-01-31')
  await filter.getByRole('button', { name: 'Apply' }).click()
  await expect(newProducts).toHaveText('0')
  await expect(page.locator('.metric-total .metric-value')).toHaveText('0')
  await expect(page.locator('.inventory-value-column[data-value="received"]')).toContainText('None')
  await expect(page.locator('.analytics-kpi-received strong')).toHaveText('0')
})

test('the top bar stays on one row at every desktop width', async ({ page }) => {
  await signIn(page, LIVE.admin)
  for (const width of [1440, 1280, 1180, 1024]) {
    await page.setViewportSize({ width, height: 800 })
    await page.goto('/admin/dashboard')
    const bar = page.locator('.admin-topbar')
    await expect(bar).toBeVisible()
    expect((await bar.boundingBox())!.height, `top bar at ${width}px`).toBeLessThanOrEqual(73)
    const heights = await bar.locator('.admin-topbar-actions > *').evaluateAll(items => items.map(item => item.getBoundingClientRect().height))
    expect(Math.max(...heights), `controls at ${width}px`).toBeLessThanOrEqual(48)
  }
})

test('on a phone the menu starts closed and no page is wider than the screen', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  for (const lang of ['en', 'ar'] as const) {
    await page.context().clearCookies()
    await signIn(page, LIVE.admin, lang)
    for (const path of ['/admin/dashboard', '/admin/accounting/new']) {
      await page.goto(path)
      await expect(page.locator('.admin-content')).toBeVisible()
      const menu = page.locator('.admin-nav')
      await expect(menu).toBeHidden() // the page is on the first screen, not below the whole menu
      const toggle = page.locator('.admin-sidebar-toggle')
      await toggle.click()
      await expect(menu).toBeVisible()
      await expect(toggle).toHaveAttribute('aria-expanded', 'true')
      await toggle.click()
      await expect(menu).toBeHidden()
      await page.waitForTimeout(800) // charts and their hidden tables render after the data arrives
      const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
      expect(wide, `${lang} ${path} wider than the screen by`).toBe(0)
    }
  }
})

test('products list every variant with its barcode and date added, read-only for every role', async ({ page }) => {
  await signIn(page, LIVE.admin)
  await page.goto('/admin/products')
  const first = page.locator('.wd-row').first()
  await expect(first).toBeVisible()
  await first.click()
  const details = page.getByRole('dialog')
  for (const title of ['Date added', 'Added by', 'Barcode', 'Quantity', 'Price', 'Average price']) {
    await expect(details.getByText(title, { exact: true }).first()).toBeVisible()
  }
  await page.keyboard.press('Escape')
  for (const name of ['Add product', 'Edit product', 'Delete']) {
    await expect(page.getByRole('button', { name, exact: true })).toHaveCount(0)
  }
})

test('admin selects variants on Products and nothing is deleted without a confirmation', async ({ page }) => {
  await signIn(page, LIVE.admin)
  await page.goto('/admin/products')
  const first = page.locator('.wd-row').first()
  await expect(first).toBeVisible()
  await expect(page.getByRole('button', { name: /^Delete\b/ })).toHaveCount(0) // nothing ticked yet
  await first.locator('.vr-check').check()
  await page.getByRole('button', { name: /^Delete\b/ }).click()
  const confirmation = page.getByRole('alertdialog')
  await expect(confirmation).toBeVisible()
  await confirmation.getByRole('button', { name: 'Cancel' }).click() // Cancel only closes it
  await expect(confirmation).toHaveCount(0)
  await expect(first).toBeVisible()
  // Select all ticks every variant of the search, on every page; the same button then clears them.
  await page.getByRole('button', { name: 'Select all', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Deselect all', exact: true })).toBeVisible()
  await expect(page.locator('.tools-selected')).toBeVisible()
  await page.getByRole('button', { name: 'Deselect all', exact: true }).click()
  await expect(page.locator('.tools-selected')).toHaveCount(0)
})

test('moderators see metrics; normal users read products but not the dashboard', async ({ page }) => {
  test.skip(!LIVE.moderator || !LIVE.normal, 'Set E2E_MODERATOR_EMAIL and E2E_NORMAL_EMAIL')
  await signIn(page, LIVE.moderator)
  await page.goto('/admin/dashboard')
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()
  await expect(page.getByText('Read-only access')).toHaveCount(0)

  await page.context().clearCookies()
  await signIn(page, LIVE.normal)
  await page.goto('/admin/products')
  await expect(page.locator('.wd-card')).toBeVisible()
  await expect(page.locator('.admin-nav-link', { hasText: 'Dashboard' })).toHaveCount(0)
  await page.goto('/admin/dashboard')
  await expect(page.getByText('Read-only access').first()).toBeVisible()
})

test('the notification inbox opens from the top bar', async ({ page }) => {
  await signIn(page, LIVE.admin)
  await page.goto('/admin/products')
  await page.getByRole('button', { name: 'Notifications' }).click()
  await expect(page.locator('.admin-notification-panel')).toBeVisible()
  // The panel is capped in height and only its list scrolls (header and footer stay).
  await expect(page.locator('.admin-notification-panel .notification-list')).toBeVisible()
  const capped = await page.locator('.admin-notification-panel').evaluate(panel => panel.getBoundingClientRect().height <= window.innerHeight * 0.75 + 1)
  expect(capped).toBe(true)
})
