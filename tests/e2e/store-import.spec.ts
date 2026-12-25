/**
 * Add store: import every product of a store page for a dealer, check them on the preview page, then save them.
 * amazon.eg is served by the test (context.route): a seller's results page with two colours of one product and one
 * product the store no longer has, and the product pages of backend/tests/test_product_import.py (their codes and title
 * made unique per run). Our server cannot reach the store from a test run, so the import goes on through the person's
 * browser with the real bookmark; photos come from the store's image host through the browser too. The API, the
 * preview, Confirm, the dealer's page and the New badge are real.
 */
import { readFileSync } from 'node:fs'
import { expect, test, type BrowserContext, type Page } from '@playwright/test'
import { LIVE, searchFor, signIn, skipUnlessLive } from './helpers/live'

skipUnlessLive()
test.describe.configure({ mode: 'serial' })

const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==', 'base64')
const stamp = Date.now().toString(36).toUpperCase().slice(-8).padStart(8, '0')
const BEIGE = `B${stamp}A` // the two colours' codes, new on every run
const GREY = `B${stamp}B`
const GONE = `B${stamp}Z`
const TITLE = `E2E Store Box ${stamp}`
const DEALER = `E2E Dealer ${stamp}`
const STORE = `https://www.amazon.eg/s?me=E2E${stamp}&language=en`
const fixture = (name: string) => readFileSync(new URL(`./fixtures/${name}`, import.meta.url), 'utf8')
  .replaceAll('B0H8QVNW89', BEIGE).replaceAll('B0H8QVNW90', GREY).replaceAll('Lingerie Storage Box with 24 Compartments', TITLE)
let previewUrl = ''

const results = `<html><body><div class="s-main-slot s-result-list">${[BEIGE, GREY, GONE].map((asin, index) =>
  `<div data-asin="${asin}" data-index="${index + 1}" data-component-type="s-search-result" class="s-result-item"><a href="/-/en/Box/dp/${asin}/ref=sr_1_${index + 1}">${asin}</a></div>`).join('')}
  </div><span class="s-pagination-item s-pagination-next s-pagination-disabled">Next</span></body></html>`

/** amazon.eg as the person's browser sees it (the Arabic page wants a robot check from a visitor without cookies). */
async function serveStore(context: BrowserContext) {
  await context.addCookies([{ name: 'session-id', value: 'e2e', domain: 'www.amazon.eg', path: '/', secure: true }])
  await context.route('https://www.amazon.eg/**', async route => {
    const url = new URL(route.request().url())
    if (/^(\/-\/[a-z]{2})?\/s\/?$/.test(url.pathname)) return route.fulfill({ contentType: 'text/html; charset=utf-8', body: results })
    const asin = url.pathname.match(/\/dp\/([A-Z0-9]{10})/)?.[1] ?? ''
    const language = url.pathname.startsWith('/-/ar/') ? 'ar' : 'en'
    const cookies = Boolean((await route.request().allHeaders()).cookie)
    if (language === 'ar' && !cookies) return route.fulfill({ contentType: 'text/html', body: fixture('amazon-captcha.html') })
    const name = { [BEIGE]: 'B0H8QVNW89', [GREY]: 'B0H8QVNW90' }[asin]
    try {
      return await route.fulfill({ contentType: 'text/html; charset=utf-8', body: fixture(`amazon-${language}-${name}.html`) })
    } catch {
      return route.fulfill({ status: 404, body: '' })
    }
  })
  // The store's image host lets the browser download the photos (our server cannot reach it here).
  await context.route('https://m.media-amazon.com/**', route => route.fulfill({ headers: { 'access-control-allow-origin': '*', 'content-type': 'image/png' }, body: PNG }))
}

/** A variant's fields fold in two groups (a complete group starts folded): open both. */
async function openGroups(variant: ReturnType<Page['locator']>) {
  const closed = variant.locator('.fold-head[aria-expanded="false"]')
  for (let left = await closed.count(); left > 0; left = await closed.count()) {
    await closed.first().click()
    await expect(closed).toHaveCount(left - 1)
  }
}

/** The colour that var(--danger) is, as the browser computes it. */
const dangerColour = (page: Page) => page.evaluate(() => {
  const probe = Object.assign(document.createElement('span'), { style: 'color: var(--danger)' })
  document.body.append(probe)
  const colour = getComputedStyle(probe).color
  probe.remove()
  return colour
})

async function clickBookmark(store: Page, href: string) {
  await store.evaluate(code => {
    const link = Object.assign(document.createElement('a'), { href: code, id: 'e2e-bookmark', textContent: 'bookmark' })
    document.body.prepend(link)
  }, href)
  await store.locator('#e2e-bookmark').click()
}

test('a whole store is imported through the browser, checked, fixed and saved for a new dealer', async ({ page, context }) => {
  test.setTimeout(300_000)
  await signIn(page, LIVE.admin)
  await serveStore(context)

  // The import dialog: two choices; Add store takes store pages (not a product's), a dealer and Auto-confirm.
  await page.goto('/admin/productInventory')
  await page.getByRole('button', { name: 'Import from link' }).click()
  const dialog = page.getByRole('dialog', { name: 'Import a product from a link' })
  await expect(dialog.getByRole('tab', { name: /Add product/ })).toHaveAttribute('aria-selected', 'true')
  await dialog.getByRole('tab', { name: /Add store/ }).click()
  const store = page.getByRole('dialog', { name: 'Import a whole store' })
  await store.getByRole('textbox', { name: 'Store link 1' }).fill('https://www.amazon.eg/dp/B0H8QVNW89')
  await store.getByRole('combobox').fill(DEALER)
  await expect(store.getByText(`"${DEALER}" is new: a dealer with this name will be created.`)).toBeVisible()
  // A product's link is not a store page: said under it in red, and Start does not start.
  await expect(store.getByText(/This is not an Amazon or Noon store page/)).toBeVisible()
  await expect(store.getByRole('textbox', { name: 'Store link 1' })).toHaveAttribute('aria-invalid', 'true')
  await store.getByRole('button', { name: 'Start import' }).click()
  await expect(store.getByRole('textbox', { name: 'Store link 1' })).toBeFocused()
  await store.getByRole('textbox', { name: 'Store link 1' }).fill(STORE)
  await page.screenshot({ path: test.info().outputPath('add-store-en.png') })
  await store.getByRole('button', { name: 'Start import' }).click()

  // The preview page: the store refuses our server, so the import goes on through the browser.
  await expect(page).toHaveURL(/\/admin\/merchants\/dealers\/import-products-preview\//)
  previewUrl = page.url()
  await expect(page.getByRole('navigation', { name: 'You are here' })).toContainText(`Merchants›Dealers›${DEALER}›Import preview`)
  const panel = page.getByRole('region', { name: 'Continue in your browser' })
  await expect(panel).toBeVisible({ timeout: 60_000 })
  const href = (await panel.getByRole('link', { name: 'Send to AI Warehouse' }).getAttribute('href'))!
  const [tab] = await Promise.all([page.waitForEvent('popup'), panel.getByRole('button', { name: 'Open the store page' }).click()])
  await tab.waitForLoadState()
  await clickBookmark(tab, href)
  await expect(page.locator('.ip-status')).toHaveText('Ready to check', { timeout: 150_000 })
  await expect(tab.getByRole('status')).toHaveText('Done! Go back to the AI Warehouse tab to check the products.')

  // Two colours listed apart are one product; the one the store no longer has is skipped (with the reason).
  const tabs = page.getByRole('tablist', { name: 'Products by state' })
  await expect(tabs.getByRole('tab', { name: /^Skipped/ })).toContainText('1')
  await tabs.getByRole('tab', { name: /^Skipped/ }).click()
  await page.locator('.ip-row').first().click()
  await expect(page.locator('.se-skipped')).toContainText('Read it again')
  await tabs.getByRole('tab', { name: /^Needs attention/ }).click()
  await page.locator('.ip-row', { hasText: TITLE }).click()
  const editor = page.locator('.se')
  await expect(editor.getByRole('heading', { name: TITLE })).toBeVisible()
  // Photos our server could not download came through the browser.
  await expect(editor.getByText('Not downloaded')).toHaveCount(0, { timeout: 30_000 })

  // Required and empty: the field and its message are red (the field filled light yellow); its group is open.
  const grey = editor.locator('.sv', { hasText: GREY })
  const missing = grey.locator('.sf-missing').first()
  await expect(missing).toBeVisible()
  await expect(grey.locator('.sv-count.missing')).toBeVisible()
  const danger = await dangerColour(page)
  await expect(missing.locator('.sf-note')).toHaveText('This field is required.')
  await expect(missing.locator('.sf-note')).toHaveCSS('color', danger)
  await expect(missing.locator('input, textarea').first()).toHaveCSS('border-top-color', danger)
  // Each variant links to its own page in the store.
  for (const [variant, asin] of [[grey, GREY], [editor.locator('.sv', { hasText: BEIGE }), BEIGE]] as const) {
    await expect(variant.locator('.sv-link')).toHaveAttribute('href', `https://www.amazon.eg/dp/${asin}`)
    await expect(variant.locator('.sv-link')).toHaveAttribute('target', '_blank')
  }
  await expect(page.getByRole('button', { name: 'Confirm and save' })).toBeDisabled()
  await page.screenshot({ path: test.info().outputPath('preview-en.png'), fullPage: true })

  // Red: a wrong price says why, then is fixed.
  const beige = editor.locator('.sv', { hasText: BEIGE })
  await openGroups(beige)
  await openGroups(grey)
  await beige.getByLabel(/^Price/).fill('12,5')
  await beige.getByLabel(/^Price/).blur()
  await expect(beige.locator('.sf-error')).toContainText('Enter a price such as 1499 or 1499.50.')
  await beige.getByLabel(/^Price/).fill('299.00')
  // The colour picker names the colour (as on Add / Edit product) when the name was not typed by the person.
  await grey.getByLabel(/^Colour name/).fill('')
  await grey.getByLabel('Pick a colour').fill('#1b0808')
  await expect(grey.getByLabel(/^Colour name/)).toHaveValue('أسود')
  await expect(grey.getByLabel(/^Colour \*/)).toHaveValue('#1B0808')
  await grey.getByLabel('Pick a colour').fill('#808080')
  await expect(grey.getByLabel(/^Colour name/)).toHaveValue('رمادي') // still the picker's: it follows the colour
  for (const variant of [beige, grey]) {
    for (const [label, value] of [[/^Colour \*/, '#808080'], [/^Quantity/, '5'], [/^Colour name/, 'Grey']] as const) {
      const field = variant.getByLabel(label)
      if (!(await field.inputValue())) await field.fill(value)
    }
    await variant.getByLabel(/^Quantity/).blur()
  }
  for (const field of [/^Title \(Arabic\)/, /^Description \(Arabic\)/]) {
    const input = editor.locator('.se-card').getByLabel(field)
    if (!(await input.inputValue())) await input.fill('منتج من المتجر')
    await input.blur()
  }
  for (const variant of [beige, grey]) {
    const summary = variant.locator('summary')
    if (!(await variant.locator('details').getAttribute('open'))) await summary.click()
    const arabic = variant.getByLabel(/^Description \(Arabic\)/)
    if (!(await arabic.inputValue())) { await arabic.fill('وصف النوع'); await arabic.blur() }
  }
  await expect(page.locator('.ip-bar')).toContainText('All good. Press Confirm to save.', { timeout: 20_000 })

  // Confirm: saved for the new dealer, with a New badge until the product is opened.
  await page.getByRole('button', { name: 'Confirm and save' }).click()
  await page.getByRole('alertdialog').getByRole('button', { name: 'Confirm and save' }).click()
  await expect(page.locator('.ip-status')).toHaveText('Saved', { timeout: 60_000 })
  await page.getByRole('link', { name: "Open the dealer's page" }).click()
  await expect(page.getByRole('heading', { name: DEALER })).toBeVisible()
  const product = page.locator('.dd-product', { hasText: TITLE })
  await expect(product.locator('.import-badge')).toHaveText('New')
  await page.getByRole('tab', { name: /^Imports/ }).click()
  await expect(page.locator('.dd-import').first()).toContainText('Saved')
  await page.getByRole('tab', { name: /^Products/ }).click()
  await page.screenshot({ path: test.info().outputPath('dealer-en.png') })
  await product.click()
  await expect(page).toHaveURL(/\/admin\/productInventory/)
  await expect(page.locator('#variants-panel h2')).toHaveText(TITLE) // its details opened
  // A saved variant keeps the store page it came from.
  await page.locator('.variant.columns').first().click()
  await expect(page.locator('.product-batch-link').first()).toHaveAttribute('href', new RegExp(`^https://www\\.amazon\\.eg/dp/(${BEIGE}|${GREY})$`))
  await page.goBack()
  await expect(page.locator('.dd-product', { hasText: TITLE })).toBeVisible()
  await expect(page.locator('.dd-product', { hasText: TITLE }).locator('.import-badge')).toHaveCount(0)
  // The same from the list under the search bar.
  await page.locator('.suggest input').fill(TITLE)
  await page.getByRole('listbox').getByRole('option', { name: TITLE }).locator('.option-photo img').click()
  await expect(page.locator('#variants-panel h2')).toHaveText(TITLE)

  // Dealers: the new dealer is listed under Merchants.
  await page.goto('/admin/merchants/dealers')
  await expect(page.locator('.dl-card', { hasText: DEALER })).toContainText('1 products · 1 imports')

  // Products › Reports & tools › Send to website: every ticked variant, with its product.
  await page.goto('/admin/products')
  await searchFor(page.getByLabel('Search by product, colour, SKU or barcode'), TITLE)
  await expect(page.getByText('Showing 1–1 of 1 products')).toBeVisible() // the search is in: until then its rows are the newest of the whole list
  const rows = page.locator('.vr-group', { hasText: TITLE }).locator('.wd-row')
  await expect(rows).toHaveCount(2)
  for (const row of await rows.all()) await row.locator('.vr-check').check()
  await page.getByRole('button', { name: /Reports & tools/ }).click()
  await page.getByRole('menuitem', { name: /Send to website/ }).click()
  await expect(page.getByText('Sent 2 variants to the website.')).toBeVisible()
})

test('in Arabic and on a phone: the preview, the dealer and the dealers read right to left and fit', async ({ page }) => {
  test.skip(!previewUrl, 'needs the import of the test above')
  await signIn(page, LIVE.admin, 'ar')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(previewUrl)
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
  await expect(page.getByRole('tablist', { name: 'المنتجات حسب حالتها' })).toBeVisible()
  await expect(page.locator('.ip-status')).toHaveText('اتحفظ')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  await page.screenshot({ path: test.info().outputPath('preview-ar-390.png'), fullPage: true })
  await page.locator('.ip-row').first().click()
  await expect(page.getByRole('button', { name: 'ارجع للقايمة' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  await page.screenshot({ path: test.info().outputPath('preview-item-ar-390.png'), fullPage: true })
  await page.goto('/admin/merchants/dealers')
  await expect(page.getByRole('button', { name: 'ضيف متجر' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  await page.setViewportSize({ width: 1280, height: 900 })
  await page.goto(previewUrl)
  await page.locator('.ip-row').first().click()
  await expect(page.locator('.se')).toBeVisible()
  await page.screenshot({ path: test.info().outputPath('preview-ar.png') })
})

test('independent store links keep their dealer and switch when rows change', async ({ page }) => {
  await signIn(page, LIVE.admin)
  await page.goto('/admin/productInventory')
  await page.getByRole('button', { name: 'Import from link' }).click()
  const modal = page.getByRole('dialog')
  await modal.getByRole('tab', { name: /Add store/ }).click()
  expect((await modal.boundingBox())!.width).toBeGreaterThan(800)
  const add = modal.locator('.si-add')
  const rows = modal.locator('.si-row')
  await rows.first().locator('input[type=url]').fill(STORE)
  await expect(rows.first().getByRole('combobox')).toHaveValue('Amazon')
  await rows.first().getByRole('switch').check()
  await add.click()
  await add.click()
  await rows.last().locator('input[type=url]').fill('https://www.noon.com/egypt-en/p-86264/')
  await expect(rows.last().getByRole('combobox')).toHaveValue('Noon')
  await rows.nth(1).locator('.si-remove').click()
  await expect(rows.last().getByRole('switch')).not.toBeChecked()
  await expect(rows.first().getByRole('switch')).toBeChecked()
  await rows.last().getByRole('combobox').fill(DEALER)
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await modal.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  await page.setViewportSize({ width: 1280, height: 900 })
  const post = page.waitForRequest(r => r.method() === 'POST' && r.url().endsWith('/store-imports/batch'))
  await modal.locator('.si-start').click()
  expect((await post).postDataJSON().links).toEqual([
    { url: STORE, auto_confirm: true },
    { url: 'https://www.noon.com/egypt-en/p-86264/', dealer: DEALER, auto_confirm: false },
  ])
  await expect(page.locator('.ip-summary h2')).toHaveText('Amazon')
  await page.locator('.ip-group a').last().click()
  await expect(page.locator('.ip-summary h2')).toHaveText(DEALER)

  await page.getByRole('link', { name: DEALER, exact: true }).click()
  await page.getByRole('button', { name: 'Add store', exact: true }).click()
  await expect(rows.first().getByRole('combobox')).toHaveValue(DEALER)
  await add.click()
  await rows.last().locator('input[type=url]').fill(STORE)
  await expect(rows.last().getByRole('combobox')).toHaveValue('Amazon')
  await expect(rows.first().getByRole('combobox')).toHaveValue(DEALER)
})
