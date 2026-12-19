/**
 * A product's photo is the first photo of its first variant; its details list the variants as a drop-down (the first
 * one opens the others, another click closes them) with no product-level photo, video or AI sections; a stock-in's
 * unit price may be negative (a credit).
 */
import { expect, test, type Page } from '@playwright/test'
import { LIVE, signIn, skipUnlessLive } from './helpers/live'

test.describe.configure({ mode: 'serial' })
skipUnlessLive()

const API = process.env.E2E_API_BASE || 'http://127.0.0.1:8000'
const stamp = Date.now().toString(36).toUpperCase()
const name = `E2E Variants ${stamp}`
const RED = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==', 'base64')
let firstPhoto = ''

async function createProduct(page: Page) {
  const merchants = await (await page.request.get(`${API}/api/v1/admin/merchants`)).json()
  const amazon = merchants.items.find((item: { name: string }) => item.name === 'Amazon Egypt')
  const variant = (color: string, hex: string, sku: string) => ({
    price: '10.00', quantity: 2, color_name: color, color_hex: hex, description_ar: 'وصف', description_en: 'About', photo_count: 2,
    merchant_skus: [{ merchant_id: amazon.id, sku }],
  })
  const payload = {
    name, name_ar: `أنواع ${stamp}`, brand: 'E2E', category: 'Phones', description_ar: 'منتج', description_en: 'Product',
    variants: [variant('Red', '#ff0000', `VR-R-${stamp}`), variant('Green', '#00ff00', `VR-G-${stamp}`), variant('Blue', '#0000ff', `VR-B-${stamp}`)],
  }
  const form = new FormData()
  form.append('payload', JSON.stringify(payload))
  for (let index = 0; index < 6; index++) form.append('variant_photos', new Blob([RED], { type: 'image/png' }), `v${index}.png`)
  const created = await page.request.post(`${API}/api/v1/products/inventory`, { multipart: form })
  expect(created.status(), await created.text()).toBe(201)
  const product = (await created.json()).product
  firstPhoto = product.product_props[0].photos[0].url
  expect(product.cover_url).toBe(firstPhoto) // the first photo of the first variant
}

test('the product photo is its first variant\'s first photo; the variants open as a drop-down', async ({ page }) => {
  await signIn(page, LIVE.admin)
  await createProduct(page)
  await page.goto('/admin/productInventory')
  await page.getByLabel('Search by name, brand, product code, barcode or number').fill(name)
  const row = page.locator('.product-thumb img').first()
  await expect(row).toHaveAttribute('src', new RegExp(`${firstPhoto.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}$`))
  await page.getByRole('button', { name: `View product details ${name}`, exact: true }).click()

  const cards = page.locator('.product-batch-card')
  const toggle = page.getByRole('button', { name: /Show the other variants \(2\)/ })
  await expect(cards).toHaveCount(1)
  await expect(cards.first()).toContainText('Red')
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await toggle.click()
  await expect(cards).toHaveCount(3)
  await expect(cards.nth(1)).toContainText('Green')
  await expect(cards.nth(2)).toContainText('Blue')
  const hide = page.getByRole('button', { name: /Hide the other variants/ })
  await expect(hide).toHaveAttribute('aria-expanded', 'true')
  await page.screenshot({ path: test.info().outputPath('variants-open-en.png') })
  await hide.click()
  await expect(cards).toHaveCount(1)
  // No product-level photo, video or AI-image sections: they belong to the variants.
  await expect(page.getByText('Original product photo')).toHaveCount(0)
  await expect(page.getByText('Generated images', { exact: true })).toHaveCount(0)
})

test('in Arabic the drop-down reads right to left', async ({ page }) => {
  await signIn(page, LIVE.admin, 'ar')
  await page.goto('/admin/productInventory')
  await page.getByLabel('دوّر بالاسم أو الماركة أو كود المنتج أو الباركود أو الرقم').fill(name)
  await page.getByRole('button', { name: `اعرض تفاصيل المنتج ${name}`, exact: true }).click()
  await page.getByRole('button', { name: /اعرض باقي الأنواع \(2\)/ }).click()
  await expect(page.locator('.product-batch-card')).toHaveCount(3)
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
  await page.screenshot({ path: test.info().outputPath('variants-open-ar.png') })
})

test('a stock-in may have a negative unit price (a credit)', async ({ page }) => {
  await signIn(page, LIVE.admin)
  await page.goto('/admin/stock-in')
  await page.getByLabel('Search by name, brand, product code, barcode or number').fill(name)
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
