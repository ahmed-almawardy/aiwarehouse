/**
 * A product's photo is the first photo of its first variant; the variants are independently searchable in the comparison pane with no product-level photo, video or AI sections; a stock-in's
 * unit price may be negative (a credit).
 */
import { expect, test, type Page } from '@playwright/test'
import { LIVE, searchFor, signIn, skipUnlessLive } from './helpers/live'

test.describe.configure({ mode: 'serial' })
skipUnlessLive()

const API = process.env.E2E_API_BASE || 'http://127.0.0.1:8000'
const stamp = Date.now().toString(36).toUpperCase()
const name = `E2E Variants ${stamp} with a long title that would otherwise push the album controls outside the viewport`
const RED = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==', 'base64')
let firstPhoto = ''

async function createProduct(page: Page) {
  const merchants = await (await page.request.get(`${API}/api/v1/admin/merchants`)).json()
  const amazon = merchants.items.find((item: { name: string }) => item.name === 'Amazon Egypt')
  const variant = (color: string, hex: string, sku: string) => ({
    price: '10.00', quantity: color === 'Blue' ? 0 : 2, color_name: color, color_hex: hex, description_ar: 'وصف', description_en: 'About', photo_count: 6,
    merchant_skus: [{ merchant_id: amazon.id, sku }],
  })
  const payload = {
    name, name_ar: `أنواع ${stamp}`, brand: 'E2E', category: 'Phones', description_ar: 'منتج', description_en: 'Product',
    variants: [variant('Red', '#ff0000', `VR-R-${stamp}`), variant('Green', '#00ff00', `VR-G-${stamp}`), variant('Blue', '#0000ff', `VR-B-${stamp}`)],
  }
  const form = new FormData()
  form.append('payload', JSON.stringify(payload))
  for (let index = 0; index < 18; index++) form.append('variant_photos', new Blob([RED], { type: 'image/png' }), `v${index}.png`)
  const created = await page.request.post(`${API}/api/v1/products/inventory`, { multipart: form })
  expect(created.status(), await created.text()).toBe(201)
  const product = (await created.json()).product
  firstPhoto = product.product_props[0].photos[0].url
  expect(product.cover_url).toBe(firstPhoto) // the first photo of the first variant
}

async function checkPhotos(page: Page, rtl = false) {
  await page.locator('.variant-sheet .ma-mini').first().click()
  const album = page.locator('.ma-sheet')
  await expect(album.locator('.ma-tile')).toHaveCount(6)
  await expect(album.locator('.ma-close')).toBeInViewport()
  await expect(album.locator('.ma-tile').first()).toBeInViewport({ ratio: 0.98 })
  const track = album.locator('.ma-grid.photo')
  await track.hover()
  const width = await track.evaluate(el => el.clientWidth)
  await page.mouse.wheel(rtl ? -width : width, 0)
  await expect(album.locator('.ma-tile').nth(1)).toBeInViewport({ ratio: 0.98 })
  await album.locator('.ma-controls button').first().click()
  await expect(album.locator('.ma-head span')).toHaveText('1 / 6')
  await album.locator('.ma-controls button').last().click()
  await expect(album.locator('.ma-head span')).toHaveText('2 / 6')
  await page.keyboard.press(rtl ? 'ArrowRight' : 'ArrowLeft')
  await expect(album.locator('.ma-head span')).toHaveText('1 / 6')
  await album.locator('.ma-controls button').first().click()
  await expect(album.locator('.ma-tile').last()).toBeInViewport({ ratio: 0.98 })
  await album.locator('.ma-tile').last().click()
  await expect(page.locator('.lightbox-count')).toHaveText('6 / 6')
  await page.locator('.lightbox-nav.next').click()
  await expect(page.locator('.lightbox-count')).toHaveText('1 / 6')
  await page.keyboard.press('Escape')
  await album.locator('.ma-close').click()
}

test('the product photo is its first variant\'s first photo; all variants are visible immediately', async ({ page }) => {
  await signIn(page, LIVE.admin)
  await createProduct(page)
  await page.goto('/admin/productInventory')
  await searchFor(page.getByLabel('Search by name, brand, product code, barcode or number'), name)
  const row = page.locator('.product-thumb img').first()
  await expect(row).toHaveAttribute('src', new RegExp(`${firstPhoto.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}$`))
  // One view at a time and no tabs: the products, then the one opened from them.
  const panel = page.locator('#variants-panel')
  const products = panel.getByRole('button', { name: 'Products', exact: true })
  await expect(panel).toHaveCount(0)
  await expect(page.getByRole('tab')).toHaveCount(0)
  await page.locator('.item').first().click()
  await expect(page.locator('#products-panel')).toHaveCount(0)
  await expect(products).toBeFocused()
  const cards = page.locator('.variant.columns')
  await expect(cards).toHaveCount(3)
  await expect(cards.first()).toContainText('Red')
  await expect(cards.nth(1)).toContainText('Green')
  await expect(cards.nth(2)).toContainText('Blue')
  await page.screenshot({ path: test.info().outputPath('variants-open-en.png') })
  const filter = page.locator('.tools input')
  await filter.fill(`VR-G-${stamp}`)
  await expect(cards).toHaveCount(1)
  await cards.first().click()
  await expect(page.locator('#variants-panel .identity, #variants-panel .stats, #variants-panel .variant-heading')).toHaveCount(0)
  expect(await page.locator('.variant-sheet').evaluate(el => // it fills the pane under the bar with the way back
    el.offsetWidth === el.parentElement!.clientWidth && el.offsetHeight + el.parentElement!.querySelector<HTMLElement>('.record-bar')!.offsetHeight === el.parentElement!.clientHeight
  )).toBe(true)
  await expect(page.locator('.product-batch-skus')).toContainText('Amazon Egypt')
  await expect(page.locator('.variant-prices')).toContainText('Average stock price')
  await expect(page.locator('.variant-prices dd').last()).toContainText('10.00')
  const separators = page.locator('.variant-sheet [data-slot="border"]')
  expect(await separators.count()).toBeGreaterThanOrEqual(6)
  await expect(separators.first()).toBeVisible()
  const code = await page.locator('.product-batch-barcode code').innerText()
  const pending = page.waitForEvent('download')
  await page.locator('.variant-download').click()
  const file = await pending
  expect(file.suggestedFilename()).toBe(code + '.svg')
  expect(await file.failure()).toBeNull()
  await checkPhotos(page)
  await page.locator('.back-variants').click()
  await expect(filter).toHaveValue(`VR-G-${stamp}`)
  await products.click()
  await expect(panel).toHaveCount(0)
  await expect(page.locator('.toolbar input')).toHaveValue(name)
  await expect(page.locator('.item').first()).toBeFocused() // back on the product that was open
  await page.keyboard.press('Enter')
  await expect(filter).toHaveValue(`VR-G-${stamp}`) // the same product: its variants are filtered as they were
  await filter.clear()
  await page.locator('.tools select').selectOption('sold_out')
  await expect(cards).toHaveCount(1)
  await expect(cards.first()).toContainText('Blue')
  await expect(cards.first()).toContainText('10.00')
  await page.locator('.tools select').selectOption('')
  await page.locator('.tools .icon').click()
  await expect(cards.first()).toContainText('Blue')
  await filter.fill('no-such-variant')
  await expect(cards).toHaveCount(0)
  await page.locator('.comparison .message button').click()
  await expect(cards).toHaveCount(3)
  await expect(cards.first()).toContainText('Red')
  await page.locator('.info-toggle').click()
  await expect(page.locator('.sheet')).toContainText('Product')
  // No product-level photo, video or AI-image sections: they belong to the variants.
  await expect(page.getByText('Original product photo')).toHaveCount(0)
  await expect(page.getByText('Generated images', { exact: true })).toHaveCount(0)
})

test('in Arabic the variant workspace fits a phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await signIn(page, LIVE.admin, 'ar')
  await page.goto('/admin/productInventory')
  await page.getByLabel('دوّر بالاسم أو الماركة أو كود المنتج أو الباركود أو الرقم').fill(name)
  await page.getByRole('button', { name: `اعرض تفاصيل المنتج ${name}`, exact: true }).click()
  await expect(page.locator('.catalog')).toBeHidden()
  await expect(page.locator('.variant.columns')).toHaveCount(3)
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
  await page.screenshot({ path: test.info().outputPath('variants-open-ar.png'), fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.locator('.variant.columns').first().click()
  await expect(page.locator('.identity')).toHaveCount(0)
  await checkPhotos(page, true)
  await page.keyboard.press('Escape')
  await expect(page.locator('.identity')).toBeVisible()
  await page.getByRole('button', { name: 'المنتجات', exact: true }).click()
  await expect(page.locator('.item').first()).toBeVisible()
})

test('the products fade out before the opened one fades in, and come back where they were left', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 330 }) // low enough to scroll past the page heading
  await signIn(page, LIVE.admin)
  await page.goto('/admin/productInventory')
  await searchFor(page.getByLabel('Search by name, brand, product code, barcode or number'), name)
  const rows = page.locator('.item')
  await expect(rows).toHaveCount(1)
  await page.evaluate(() => {
    const seen: string[] = []
    const note = () => {
      const now = [...document.querySelectorAll('#products-panel, #variants-panel')]
        .map(view => view.id + (view.className.includes('leave') ? ' out' : view.className.includes('enter') ? ' in' : '')).join(' + ')
      if (now !== seen.at(-1)) seen.push(now)
    }
    note()
    new MutationObserver(note).observe(document.querySelector('.workspace')!, { childList: true, subtree: true, attributeFilter: ['class'] })
    Object.assign(window, { viewsSeen: seen })
  })
  await page.mouse.wheel(0, 90)
  await rows.first().hover()
  const left = await page.evaluate(() => scrollY)
  expect(left).toBeGreaterThan(40)
  await rows.first().click()
  const bar = page.locator('.record-bar')
  await expect(bar).toBeVisible()
  const under = async () => (await bar.boundingBox())!.y - (await page.locator('.admin-topbar').boundingBox())!.height
  await expect.poll(under).toBeLessThanOrEqual(10) // it starts at its top…
  await page.mouse.wheel(0, 200)
  await expect.poll(under).toBe(0) // …and the way back stays under the top bar
  await page.getByRole('button', { name: 'Hide the top bar' }).click()
  await expect.poll(async () => (await bar.boundingBox())!.y).toBeLessThanOrEqual(24) // folded: it moves up with the page
  await page.mouse.wheel(0, 300)
  await expect.poll(async () => (await bar.boundingBox())!.y).toBe(0)
  await page.getByRole('button', { name: /^Show the top bar/ }).click()
  await page.locator('.variant.columns').first().click()
  await bar.getByRole('button', { name: 'Products', exact: true }).click() // from a variant too
  await expect(rows.first()).toBeFocused()
  expect(await page.evaluate(() => scrollY)).toBe(left)
  await expect.poll(() => page.evaluate(() => (window as unknown as { viewsSeen: string[] }).viewsSeen)).toEqual([
    'products-panel', 'products-panel out', 'variants-panel in', 'variants-panel', 'variants-panel out', 'products-panel in', 'products-panel',
  ])
})

test('a stock-in may have a negative unit price (a credit)', async ({ page }) => {
  await signIn(page, LIVE.admin)
  await page.goto('/admin/stock-in')
  await searchFor(page.getByLabel('Search by name, brand, product code, barcode or number'), name)
  await page.locator('.so-product-row').filter({ hasText: name }).click()
  const red = page.locator('.si-variant').filter({ hasText: 'Red' })
  await red.locator('.so-color').click() // stock is added from the variant's pop-up
  const stocks = page.locator('.vs-modal')
  await stocks.getByRole('button', { name: 'Add stock' }).click()
  const dialog = page.getByRole('dialog', { name: 'Add stock to variant' })
  await expect(dialog).toContainText('It can be negative (a credit from the merchant).')
  await dialog.getByLabel(/^Received from merchant/).selectOption({ label: `Amazon Egypt · VR-R-${stamp}` })
  await dialog.getByLabel(/^Quantity received/).fill('1')
  await dialog.getByLabel(/^Unit price/).fill('-50')
  await dialog.getByRole('button', { name: 'Add stock' }).click()
  await expect(dialog).toHaveCount(0)
  // The credit is the newest stock: the first tab, chosen.
  await expect(stocks.getByRole('tab').first()).toHaveAttribute('aria-selected', 'true')
  await expect(stocks.getByRole('tabpanel')).toContainText(/-EGP\s?50\.00/)
  await page.keyboard.press('Escape')
  await expect(stocks).toHaveCount(0)
})
