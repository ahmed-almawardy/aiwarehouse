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

test('what is typed at sign-in before the page finishes loading is kept', async ({ page }) => {
  await page.route('**/_nuxt/*.js', async (route) => { await new Promise(done => setTimeout(done, 1500)); await route.continue() }) // a slow connection
  await page.goto('/login', { waitUntil: 'commit' })
  await page.locator('#email').fill(LIVE.admin)
  await page.locator('#password').fill(LIVE.password)
  await page.locator('button[type="submit"]').click() // enabled once the page has loaded, with nothing typed again
  await page.waitForURL('**/admin/**')
})

test('the site has its logo and its icons', async ({ page }) => {
  await page.goto('/login')
  await expect(page.locator('.brand-mark svg')).toBeVisible()
  const icons = await page.locator('link[rel="icon"], link[rel="apple-touch-icon"]').evaluateAll(links => links.map(link => link.getAttribute('href')!))
  expect(icons).toEqual(['/favicon.ico', '/favicon.svg', '/apple-touch-icon.png'])
  for (const icon of icons) {
    const file = await page.request.get(icon)
    expect(file.status(), icon).toBe(200)
    expect(file.headers()['content-type'], icon).toMatch(/^image\//)
  }
})

test('the page heading folds into the top bar, and stays folded on every page', async ({ page }) => {
  await signIn(page, LIVE.admin)
  await page.goto('/admin/products')
  const bar = page.locator('.admin-topbar')
  const heading = page.locator('.admin-page-heading')
  const title = page.getByRole('heading', { level: 1 }) // always one, in the page or in the top bar
  const list = page.locator('.wd-card')
  await expect(title).toHaveText('Products')
  await expect(list).toBeVisible()
  expect((await heading.boundingBox())!.height).toBeLessThanOrEqual(32)
  const top = (await list.boundingBox())!.y
  await page.getByRole('button', { name: 'Hide the page heading' }).press('Enter')
  await expect(heading).toBeHidden()
  const show = bar.getByRole('button', { name: 'Products', exact: true })
  await expect(show).toBeFocused() // the keyboard goes on from the button that opens it again
  await expect(show).toHaveAttribute('aria-expanded', 'false')
  await expect(title).toHaveCount(1)
  await expect.poll(async () => (await list.boundingBox())!.y).toBeLessThanOrEqual(top - 38) // the page moved up
  // Kept in a cookie: the server already sends the next page folded, and opening a menu group keeps it so.
  expect(await (await page.request.get('/admin/stock-in')).text()).toMatch(/id="admin-page-heading"[^>]*style="display:\s?none/)
  await page.goto('/admin/stock-in')
  await page.locator('.admin-sidebar').getByRole('button', { name: 'Stock out' }).click()
  await expect(heading).toBeHidden()
  await expect(title).toHaveText('Stock In')
  await bar.getByRole('button', { name: 'Stock In', exact: true }).click()
  await expect(heading).toBeVisible()
  await expect(page.getByRole('button', { name: 'Hide the page heading' })).toBeFocused()
  await expect(title).toHaveCount(1)
})

test('the top bar lets the page show through, and folds away to its arrow on every page', async ({ page }) => {
  await signIn(page, LIVE.admin)
  await page.goto('/admin/products')
  const bar = page.locator('.admin-topbar')
  const row = page.locator('#admin-topbar-row')
  const title = page.getByRole('heading', { level: 1 })
  const list = page.locator('.wd-card')
  await expect(list).toBeVisible()
  const surface = await bar.evaluate(element => {
    const style = getComputedStyle(element)
    return { solid: Number(/([\d.]+)\)$/.exec(style.backgroundColor)![1]), blur: style.backdropFilter, line: style.borderBottomWidth }
  })
  expect(surface.solid).toBeLessThan(.7)
  expect(surface).toMatchObject({ blur: 'blur(14px)', line: '0px' })
  const top = (await list.boundingBox())!.y
  await page.getByRole('button', { name: 'Hide the top bar' }).press('Enter')
  const show = page.getByRole('button', { name: /^Show the top bar/ })
  await expect(show).toBeFocused() // one button for both: the keyboard stays on it
  await expect(show).toHaveAttribute('aria-expanded', 'false')
  await expect(row).toBeHidden()
  await expect.poll(async () => (await list.boundingBox())!.y).toBeLessThanOrEqual(top - 60) // the page moved up
  // Kept in a cookie: the server already sends the next page folded.
  expect(await (await page.request.get('/admin/stock-in')).text()).toMatch(/id="admin-topbar-row"[^>]*style="display:\s?none/)
  await page.goto('/admin/stock-in')
  await expect(row).toBeHidden()
  await page.getByRole('button', { name: 'Hide the page heading' }).click()
  await expect(title).toHaveCount(1) // both folded: a screen reader still gets the title
  await expect(title).toHaveText('Stock In')
  await show.click()
  await expect(bar.getByRole('button', { name: 'Stock In', exact: true })).toBeVisible()
  await expect(title).toHaveCount(1)
  // The browser drops the cookie while the page is open: everything unfolds, and nothing breaks.
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()) })
  await page.context().clearCookies({ name: 'aiwarehouse_nav' })
  await expect(page.locator('.admin-page-heading')).toBeVisible()
  await page.getByRole('button', { name: 'Hide the top bar' }).click()
  await expect(row).toBeHidden()
  expect(errors).toEqual([])
})

test('the top bar stays on one row at every desktop width, with nothing over anything', async ({ page }) => {
  await signIn(page, LIVE.admin)
  await page.goto('/admin/products')
  const bar = page.locator('.admin-topbar')
  await expect(bar.locator('.admin-account')).toBeVisible()
  for (const width of [1440, 1366, 1280, 1180, 1024]) {
    await page.setViewportSize({ width, height: 800 })
    expect((await bar.boundingBox())!.height, `top bar at ${width}px`).toBeLessThanOrEqual(73)
    const heights = await bar.locator('.admin-topbar-actions > *').evaluateAll(items => items.map(item => item.getBoundingClientRect().height))
    expect(Math.max(...heights), `controls at ${width}px`).toBeLessThanOrEqual(48)
    const overlaps = await bar.evaluate(element => {
      const items = [...element.querySelectorAll<HTMLElement>('.admin-breadcrumb > *, .admin-topbar-actions > *, .admin-account > *, .admin-topbar-fold')]
        .filter(item => item.offsetParent).map(item => ({ name: item.className || item.tagName, box: item.getBoundingClientRect() }))
      return items.flatMap((a, index) => items.slice(index + 1)
        .filter(b => Math.min(a.box.right, b.box.right) - Math.max(a.box.left, b.box.left) > 1 && Math.min(a.box.bottom, b.box.bottom) - Math.max(a.box.top, b.box.top) > 1)
        .map(b => `${a.name} / ${b.name}`))
    })
    expect(overlaps, `overlaps at ${width}px`).toEqual([])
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
  await expect(page.getByRole('button', { name: 'Deselect all', exact: true })).toBeVisible({ timeout: 30_000 }) // 100 variants at a time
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
  // Products is their only page: signing in after an old link, a typed address and a page that does not exist all lead there.
  await page.context().clearCookies()
  await page.goto('/admin/dashboard')
  await expect(page).toHaveURL(/\/login\?next=/)
  await page.locator('#email').fill(LIVE.normal)
  await page.locator('#password').fill(LIVE.password)
  await page.locator('button[type="submit"]').click()
  await expect(page).toHaveURL(/\/admin\/products$/)
  await expect(page.locator('.wd-card')).toBeVisible()
  await expect(page.getByText('Read-only access')).toHaveCount(0)
  for (const path of ['/', '/admin/dashboard', '/admin/users', '/assistant', '/admin/accounting']) {
    await page.goto(path)
    await expect(page, path).toHaveURL(/\/admin\/products$/)
  }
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
