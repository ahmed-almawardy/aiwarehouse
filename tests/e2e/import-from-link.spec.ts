/**
 * Import from link (Product inventory): paste a store link, the Add product dialog opens filled in, nothing is saved
 * until the user presses Add product. The stores cannot be reached from a test run, so the two import API calls are
 * answered in the browser (page.route) with what the API returns for a store page; the importer itself is tested in
 * backend/tests/test_product_import.py. Everything else (the form, auto-save, saving the product) is real.
 */
import { expect, test, type Page, type Route } from '@playwright/test'
import { LIVE, signIn, skipUnlessLive } from './helpers/live'

/** A variant's descriptions are folded: open them (once) to read or type them. */
async function openDescriptions(page: Page) {
  const fold = page.getByRole('dialog').getByRole('button', { name: /^Descriptions \(Arabic and English\)/ })
  if (await fold.getAttribute('aria-expanded') === 'false') await fold.click()
}

skipUnlessLive()
test.describe.configure({ mode: 'serial' })

const API = 'http://127.0.0.1:8000'
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==', 'base64')
const MP4 = Buffer.concat([Buffer.from([0, 0, 0, 24]), Buffer.from('ftypmp42'), Buffer.alloc(64)])
const stamp = Date.now().toString(36).toUpperCase()
const productName = `E2E Import Box ${stamp}`
const LINK = 'https://www.amazon.eg/-/en/Lingerie-Compartments-Underwear-Organizer-Accessories/dp/B0H8QVNW89/ref=sr_1_1?th=1'
const cors = { 'access-control-allow-origin': 'http://127.0.0.1:3000', 'access-control-allow-credentials': 'true', 'access-control-allow-headers': 'content-type', 'access-control-allow-methods': 'GET, POST, OPTIONS' }

/** The store's dealer (the API creates it on import; here the import is answered in the browser, so make sure it exists). */
async function amazonDealer(page: Page) {
  await page.request.post(`${API}/api/v1/admin/merchants`, { data: { name: 'Amazon', merchant_type: 'dealer' } }) // 409 when it exists
  const { items } = await (await page.request.get(`${API}/api/v1/admin/merchants`)).json() as { items: Array<{ id: string; name: string; merchant_type: string }> }
  return items.find(item => item.name === 'Amazon')!
}

async function answerImports(page: Page, merchant: { id: string; name: string }) {
  const listing = {
    source: 'amazon', merchant_name: 'Amazon', url: 'https://www.amazon.eg/dp/B0H8QVNW89', merchant: { ...merchant, merchant_type: 'dealer', is_active: true },
    name: productName, name_ar: null, brand: 'Homely', category: 'Storage Boxes', description_en: '• 24 compartments\n• Foldable fabric\n\nA fabric drawer organizer.', description_ar: null,
    photos: ['https://m.media-amazon.com/images/I/beige1.jpg', 'https://m.media-amazon.com/images/I/beige2.jpg'], videos: ['https://m.media-amazon.com/images/S/clip.mp4'],
    skipped: ['name_ar', 'description_ar', 'quantity', 'color'], notes: ['sku_generated'],
    variants: [
      { sku: `B0H8-${stamp}`, sku_generated: false, color_name: 'Beige', color_name_ar: 'بيج', color_hex: '#D9C3A0', options: null, options_ar: null, price: '299.00', quantity: 3,
        photos: ['https://m.media-amazon.com/images/I/beige1.jpg', 'https://m.media-amazon.com/images/I/beige2.jpg'], videos: ['https://m.media-amazon.com/images/S/clip.mp4'] },
      { sku: `AMZ-${stamp}`, sku_generated: true, color_name: 'Mist Blue', color_name_ar: null, color_hex: null, options: null, options_ar: null, price: '349.50', quantity: null,
        photos: ['https://m.media-amazon.com/images/I/grey1.jpg', 'https://m.media-amazon.com/images/I/missing.jpg'], videos: [] },
    ],
  }
  const created: string[] = []
  await page.route(`${API}/api/v1/product-import**`, async (route: Route) => {
    const request = route.request()
    if (request.method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    const url = new URL(request.url())
    if (url.pathname.endsWith('/media')) {
      const source = url.searchParams.get('url') || ''
      if (source.includes('missing')) return route.fulfill({ status: 502, headers: cors, json: { detail: { reason: 'media_failed', message: 'x' } } })
      return url.searchParams.get('kind') === 'video'
        ? route.fulfill({ status: 200, headers: { ...cors, 'content-type': 'video/mp4' }, body: MP4 })
        : route.fulfill({ status: 200, headers: { ...cors, 'content-type': 'image/png' }, body: PNG })
    }
    created.push(request.postDataJSON().url)
    return route.fulfill({ status: 200, headers: cors, json: listing })
  })
  return created
}

test('a store link opens Add product filled in; the product is created only when the user adds it', async ({ page }) => {
  test.setTimeout(90_000)
  await signIn(page, LIVE.admin)
  const requested = await answerImports(page, await amazonDealer(page))
  await page.goto('/admin/productInventory')

  // An unsaved Add product draft is not replaced without asking.
  await page.getByRole('button', { name: 'Add product' }).click()
  await page.getByRole('dialog').getByLabel('Title (English) *').fill('Half-typed product')
  await page.getByRole('dialog').getByRole('button', { name: 'Close' }).click()

  await page.getByRole('button', { name: 'Import from link' }).click()
  const importer = page.getByRole('dialog', { name: 'Import a product from a link' })
  await expect(importer).toBeVisible()
  await importer.getByLabel('Product link').fill('https://example.com/item/1')
  await importer.getByRole('button', { name: 'Import', exact: true }).click()
  await expect(importer.getByRole('alert')).toHaveText('Paste a product link from Amazon Egypt, Noon or Jumia Egypt.')
  expect(requested).toEqual([]) // refused in the browser: the API was not called

  await importer.getByLabel('Product link').fill(LINK)
  await expect(importer.locator('.pi-stores li.active')).toHaveText('Amazon')
  await importer.getByRole('button', { name: 'Import', exact: true }).click()
  const replace = page.getByRole('alertdialog')
  await expect(replace).toContainText('Replace the product you are adding?')
  await replace.getByRole('button', { name: 'Replace' }).click()

  const dialog = page.getByRole('dialog', { name: 'Add product' })
  await expect(dialog).toBeVisible()
  expect(requested).toEqual([LINK])
  const note = dialog.locator('.inv-imported')
  await expect(note).toContainText('Imported from Amazon.')
  await expect(note).toContainText('Not on the store page: Arabic title, Arabic description, quantity, and colour')
  await expect(note).toContainText('The store shows no product code for some variants, so we made one for them.')
  await expect(note).toContainText('Could not download 1 of the photos and videos.')
  await expect(dialog.getByLabel('Title (English) *')).toHaveValue(productName)
  await expect(dialog.getByLabel('Brand (optional)')).toHaveValue('Homely')
  await expect(dialog.getByLabel('Title (Arabic) *')).toHaveAttribute('aria-invalid', 'true') // what the store did not show is marked
  await dialog.getByLabel('Title (Arabic) *').fill('صندوق تخزين ٢٤ جيب')
  await dialog.getByLabel('Description (Arabic) *').fill('منظم أدراج من القماش')

  await dialog.getByRole('tab', { name: 'Variant 1' }).click()
  // Each variant has its own photos only (the store's product gallery is not added to the first tab).
  await expect(dialog.locator('.inv-variant .mp-item')).toHaveCount(2)
  await expect(dialog.getByLabel(/^Price/)).toHaveValue('299.00')
  await expect(dialog.getByLabel('Quantity *')).toHaveValue('3')
  await expect(dialog.locator('input[type="color"]')).toHaveValue('#d9c3a0')
  await expect(dialog.locator('.inv-color-copy input')).toHaveValue('بيج')
  await expect(dialog.locator('.inv-sku-list')).toContainText(`B0H8-${stamp}`)
  await expect(dialog.locator('.inv-sku-list')).toContainText('Amazon')
  await expect(dialog.getByRole('button', { name: /^Descriptions \(Arabic and English\)/ })).toContainText('Same as the product’s description')
  await openDescriptions(page)
  await expect(dialog.getByLabel('Description (Arabic) *')).toHaveValue('منظم أدراج من القماش') // follows the product

  await dialog.getByRole('tab', { name: 'Variant 2' }).click()
  await expect(dialog.getByLabel('Quantity *')).toHaveAttribute('aria-invalid', 'true')
  await dialog.getByLabel('Quantity *').fill('5')
  await dialog.locator('input[type="color"]').fill('#7fa7c9')
  await expect(dialog.locator('.inv-color-copy input')).toHaveValue('Mist Blue') // the store's name stays

  // The store's category (its breadcrumb) fills the Category.
  await dialog.getByRole('tab', { name: 'Product' }).click()
  await expect(dialog.getByLabel('Category *')).toHaveValue('Storage Boxes')
  await dialog.getByRole('button', { name: 'Add product' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('button', { name: `View product details ${productName}`, exact: true })).toBeVisible({ timeout: 30_000 }) // saved in the background, then listed

  const products = await (await page.request.get(`${API}/api/v1/products?limit=20`)).json()
  const product = (products.items ?? products).find((item: { name: string }) => item.name === productName)
  expect(product.name_ar).toBe('صندوق تخزين ٢٤ جيب')
  expect(product.product_props).toHaveLength(2)
  const skus = product.product_props.flatMap((prop: { merchant_skus: Array<{ sku: string; merchant_name: string }> }) => prop.merchant_skus.map(row => `${row.sku}@${row.merchant_name}`))
  expect(skus.sort()).toEqual([`AMZ-${stamp}@Amazon`, `B0H8-${stamp}@Amazon`])
})

test('the import dialog in Arabic (RTL)', async ({ page }) => {
  await signIn(page, LIVE.admin, 'ar')
  await page.goto('/admin/productInventory')
  await page.getByRole('button', { name: 'استورد من رابط' }).click()
  const importer = page.getByRole('dialog', { name: 'استورد منتج من رابط' })
  await expect(importer).toBeVisible()
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
  await expect(importer.getByLabel('رابط المنتج')).toHaveAttribute('dir', 'ltr') // links read left to right
  await importer.getByLabel('رابط المنتج').fill('https://www.noon.com/egypt-ar/x/N70386260V/p/')
  await expect(importer.locator('.pi-stores li.active')).toHaveText('Noon')
  await page.keyboard.press('Escape')
  await expect(importer).toHaveCount(0)
})
