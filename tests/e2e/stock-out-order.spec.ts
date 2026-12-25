/**
 * Reports & tools (Products page, Admin / Dev): variants are ticked on their rows, of one product or several; the menu then
 * prepares a stock-out order (a saved quantity each, prices from the oldest stock first with a note when a quantity is
 * split, PDF / Excel files without prices, one stock-out for every product) or downloads their barcodes as a PDF to print.
 * Also (Product inventory): the product description is folded until opened, and the style, size and FN SKU fields.
 */
import { readFile } from 'node:fs/promises'
import { expect, test, type Page } from '@playwright/test'
import { LIVE, searchFor, signIn, skipUnlessLive } from './helpers/live'

test.describe.configure({ mode: 'serial' })
skipUnlessLive()

const API = process.env.E2E_API_BASE || 'http://127.0.0.1:8000'
const stamp = Date.now().toString(36).toUpperCase()
const name = `E2E Order ${stamp}`
const second = `E2E Order ${stamp} Two`
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==', 'base64')
const SEARCH = { en: 'Search by name, brand, product code, barcode or number', ar: 'دوّر بالاسم أو الماركة أو كود المنتج أو الباركود أو الرقم' }
const VARIANT_SEARCH = { en: 'Search by product, colour, SKU or barcode', ar: 'دوّر بالمنتج أو اللون أو الكود أو الباركود' }
const DETAILS = { en: 'View product details', ar: 'اعرض تفاصيل المنتج' }

async function create(page: Page, title: string, variants: Array<Record<string, unknown>>, extra: Record<string, unknown> = {}) {
  const form = new FormData()
  form.append('payload', JSON.stringify({
    name: title, name_ar: `طلبية ${title}`, brand: 'E2E', category: 'Phones', description_ar: 'منتج اختبار الصرف',
    description_en: 'Stock-out order product', photo_count: 1, variants, ...extra,
  }))
  for (const index of variants.keys()) form.append('variant_photos', new Blob([PNG], { type: 'image/png' }), `v${index}.png`) // one per variant
  const created = await page.request.post(`${API}/api/v1/products/inventory`, { multipart: form })
  expect(created.status(), await created.text()).toBe(201)
  return (await created.json()).product
}

/** The first product. Black: 3 units at 100 (opening stock), then 4 more at 120. White: 5 units at 80.
 *  The second: Red, 2 units at 50, with a style, a size and FN SKUs. */
async function createProducts(page: Page) {
  const merchants = await (await page.request.get(`${API}/api/v1/admin/merchants`)).json()
  const amazon = merchants.items.find((item: { name: string }) => item.name === 'Amazon Egypt')
  const variant = (color: string, hex: string, price: string, quantity: number, sku: string, more = {}) => ({
    price, quantity, color_name: color, color_hex: hex, description_ar: 'وصف', description_en: 'About', photo_count: 1,
    merchant_skus: [{ merchant_id: amazon.id, sku }], ...more,
  })
  const product = await create(page, name, [variant('Black', '#000000', '100.00', 3, `ORD-BLK-${stamp}`), variant('White', '#ffffff', '80.00', 5, `ORD-WHT-${stamp}`)])
  await create(page, second, [variant('Red', '#ff0000', '50.00', 2, `ORD-RED-${stamp}`, { style: 'Slim', size: 'XL', fn_sku: `X00${stamp}` })], { fn_sku: `X00P${stamp}` })
  const black = product.product_props.find((item: { color_name: string }) => item.color_name === 'Black')
  await new Promise(resolve => setTimeout(resolve, 50)) // the restock is newer than the opening stock
  const stocked = await page.request.post(`${API}/api/v1/products/${product.id}/props/${black.id}/stock-in`, {
    data: { merchant_id: amazon.id, quantity: 4, unit_price: '120.00' } })
  expect(stocked.status(), await stocked.text()).toBe(201)
}

async function search(page: Page, lang: 'en' | 'ar') {
  await page.goto('/admin/productInventory')
  await searchFor(page.getByLabel(SEARCH[lang]), name)
}
/** The Products page (one row per variant), searched for both test products. */
async function variants(page: Page, lang: 'en' | 'ar') {
  await page.goto('/admin/products')
  await searchFor(page.getByLabel(VARIANT_SEARCH[lang]), name)
  await expect(page.locator('.wd-row')).toHaveCount(3)
}
const tickBox = (page: Page, label: string) => page.getByRole('checkbox', { name: `Select this variant: ${label}`, exact: true })
const details = (page: Page, lang: 'en' | 'ar', title: string) =>
  page.getByRole('button', { name: `${DETAILS[lang]} ${title}`, exact: true }).click()

test('variants of two products make one order: oldest stock first, files without prices, one stock-out; then barcodes', async ({ page }) => {
  test.setTimeout(150_000)
  await signIn(page, LIVE.admin)
  await createProducts(page)

  // Product inventory: the first product's description is folded until opened; the second's variant shows its style,
  // size and FN SKU, and the product its FN SKU. Reports & tools is no longer here.
  await search(page, 'en')
  await details(page, 'en', name)
  await expect(page.getByText('Stock-out order product')).toBeHidden()
  await page.locator('.info-toggle').click()
  await expect(page.getByText('Stock-out order product')).toBeVisible()
  await page.locator('#variants-panel').getByRole('button', { name: 'Products', exact: true }).click()
  await details(page, 'en', second)
  await expect(page.locator('.detail-fn-sku')).toContainText(`X00P${stamp}`)
  await page.locator('.variant.columns').first().click()
  await expect(page.locator('.product-batch-facts')).toContainText(`StyleSlim`)
  await expect(page.locator('.product-batch-facts')).toContainText(`X00${stamp}`)
  await expect(page.getByRole('button', { name: 'Reports & tools' })).toHaveCount(0)
  await expect(page.getByRole('checkbox')).toHaveCount(0)

  // Products page. Nothing ticked: the menu says what to do first.
  await variants(page, 'en')
  const tools = page.getByRole('button', { name: 'Reports & tools' })
  await tools.click()
  await expect(page.locator('.tools-empty')).toHaveText(/Tick variants first/)
  await expect(page.getByRole('menuitem', { name: 'Prepare to stock-out' })).toBeDisabled()
  await expect(page.getByRole('menuitem', { name: /Download barcodes/ })).toBeDisabled()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('menu')).toHaveCount(0)

  // The header box ticks (and unticks) every variant on the page.
  const pageBox = page.getByRole('checkbox', { name: 'Select every variant on this page' })
  await pageBox.check()
  await expect(page.locator('.tools-selected')).toContainText('3 selected')
  await pageBox.uncheck()
  await expect(page.locator('.tools-selected')).toHaveCount(0)

  // A box on each row ticks one variant, of one product or several, without opening the row's details.
  await tickBox(page, `${name} · Black`).check()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(pageBox).toHaveJSProperty('indeterminate', true)
  await tickBox(page, `${name} · White`).check()
  await tickBox(page, `${second} · Red · Slim · XL`).check()
  await expect(pageBox).toBeChecked()
  await expect(page.locator('.vr-ticked')).toHaveCount(3)
  await expect(page.locator('.tools-selected')).toContainText('3 selected')
  await expect(tools.locator('.tools-count')).toHaveText('3')
  await page.screenshot({ path: test.info().outputPath('products-ticked-en.png') })

  await tools.click()
  await page.getByRole('menuitem', { name: 'Prepare to stock-out' }).click()
  const dialog = page.getByRole('dialog', { name: 'Prepare to stock-out' })
  await expect(dialog.getByRole('checkbox')).toHaveCount(3)
  await expect(dialog.locator('small').filter({ hasText: second })).toHaveCount(1) // several products: each variant says whose
  const quantities = dialog.getByLabel('Quantity *')
  await expect(quantities).toHaveCount(3) // every ticked variant waits for its quantity
  await expect(quantities.first()).toBeFocused()

  // Black: 9 is more than the 7 available; 5 is saved (Enter) into a label, and it is split over two stocks.
  const black = quantities.first()
  await expect(black).toHaveAttribute('max', '7')
  await black.fill('9')
  await black.press('Enter')
  await expect(dialog.getByRole('alert').first()).toHaveText('Enter a whole number from 1 to 7.')
  await black.fill('5')
  await black.press('Enter')
  const fifo = dialog.locator('.sod-fifo')
  await expect(fifo.first()).toContainText('The oldest stock isn’t enough, so the quantity is split')
  await expect(fifo.first().locator('li').first()).toContainText(/^3 at EGP\s?100\.00 \(stock received/)
  await expect(fifo.first().locator('li').nth(1)).toContainText(/^2 at EGP\s?120\.00/)
  await quantities.first().fill('2') // now White's input is the first one left
  await quantities.first().press('Enter')
  await quantities.first().fill('1') // Red
  await quantities.first().press('Enter')
  await expect(quantities).toHaveCount(0)
  await expect(dialog.locator('.sod-total')).toHaveText(/Total: 8 units · EGP\s?750\.00/)
  await page.screenshot({ path: test.info().outputPath('order-en.png') })

  // Export: PDF and Excel; several products: named after the order and the date.
  for (const [label, extension] of [['PDF', 'pdf'], ['Excel (xlsx)', 'xlsx']] as const) {
    await dialog.getByRole('button', { name: 'Export' }).click()
    const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('menuitem', { name: label }).click()])
    expect(download.suggestedFilename()).toMatch(new RegExp(`^Stock-out order \\d{4}-\\d{2}-\\d{2}\\.${extension}$`))
    const bytes = await readFile((await download.path())!)
    expect(bytes.subarray(0, 4).toString('latin1')).toBe(extension === 'pdf' ? '%PDF' : 'PK\u0003\u0004')
    if (extension === 'xlsx') expect(bytes.toString('latin1').match(/xl\/media\/image\d+\.png/g)?.length).toBeGreaterThanOrEqual(6) // a photo and a barcode each
  }

  // Stock out needs the merchant; then every product's units come off the stock in one go, and the selection is cleared.
  await dialog.getByRole('button', { name: 'Stock out', exact: true }).click()
  await expect(dialog.getByRole('alert')).toHaveText('Choose the merchant to stock out to.')
  await dialog.locator('.entity-autocomplete input').fill('Amazon')
  await page.getByRole('option', { name: /Amazon Egypt/ }).first().click()
  await dialog.getByRole('button', { name: 'Stock out', exact: true }).click()
  const sure = page.getByRole('alertdialog', { name: 'Stock out this order?' })
  await expect(sure).toContainText('8 units of 2 products go to Amazon Egypt')
  const [response] = await Promise.all([
    page.waitForResponse(answer => answer.url().endsWith('/api/v1/stock-out-orders') && answer.request().method() === 'POST'),
    sure.getByRole('button', { name: 'Stock out' }).click(),
  ])
  expect(response.status()).toBe(201)
  await expect(dialog).toHaveCount(0)
  const left = Object.fromEntries((await response.json()).products.flatMap((product: { product_props: Array<{ color_name: string; quantity: number }> }) =>
    product.product_props.map(item => [item.color_name, item.quantity])))
  expect(left).toEqual({ Black: 2, White: 3, Red: 1 })
  await expect(page.locator('.tools-selected')).toHaveCount(0)
  const withdrawals = await (await page.request.get(`${API}/api/v1/admin/withdrawals`, { params: { search: `E2E Order ${stamp}` } })).json()
  expect(withdrawals.items.map((item: { quantity: number; unit_price: string }) => `${item.quantity}@${item.unit_price}`).sort())
    .toEqual(['1@50.00', '2@120.00', '2@80.00', '3@100.00'])

  // Download barcodes: one PDF for the ticked variants.
  await tickBox(page, `${second} · Red · Slim · XL`).check()
  await tools.click()
  const [labels] = await Promise.all([page.waitForEvent('download'), page.getByRole('menuitem', { name: /Download barcodes/ }).click()])
  expect(labels.suggestedFilename()).toMatch(/^Barcodes \d{4}-\d{2}-\d{2}\.pdf$/)
  expect((await readFile((await labels.path())!)).subarray(0, 4).toString('latin1')).toBe('%PDF')
})

test('in Arabic: the menu on Products, the folded description and the order read right to left; Edit product has the new fields', async ({ page }) => {
  await signIn(page, LIVE.admin, 'ar')
  await variants(page, 'ar')
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
  await page.getByRole('checkbox', { name: `حدد النوع ده: طلبية ${second} · Red · Slim · XL`, exact: true }).check()
  await expect(page.locator('.tools-selected')).toContainText('1 نوع متحدد')
  await page.getByRole('button', { name: 'التقارير والأدوات' }).click()
  await expect(page.getByRole('menuitem', { name: /نزّل الباركود/ })).toBeVisible()
  await page.screenshot({ path: test.info().outputPath('tools-ar.png') })
  await page.getByRole('menuitem', { name: 'تحرير الطلبية (للصرف)' }).click()
  const dialog = page.getByRole('dialog', { name: 'تحرير الطلبية (للصرف)' })
  await dialog.getByLabel('الكمية *').fill('1')
  await dialog.getByLabel('الكمية *').press('Enter')
  await expect(dialog.locator('.sod-chip')).toContainText('1 وحدة')
  await dialog.getByRole('button', { name: 'تصدير' }).click()
  await expect(page.getByRole('menuitem', { name: 'إكسل (xlsx)' })).toBeVisible()
  await page.screenshot({ path: test.info().outputPath('order-ar.png') })
  await page.keyboard.press('Escape')
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)

  // Product inventory: the description is folded.
  await search(page, 'ar')
  await details(page, 'ar', second)
  await page.locator('.info-toggle').click()
  await expect(page.getByRole('heading', { name: 'وصف المنتج' })).toBeVisible()

  // Edit product: the FN SKU on the product tab; the style and size beside the colour; the descriptions folded.
  await page.getByRole('button', { name: 'عدّل المنتج' }).click()
  const modal = page.getByRole('dialog').filter({ has: page.getByRole('tab', { name: 'المنتج' }) })
  await expect(modal.getByLabel('FN SKU (اختياري)')).toHaveValue(`X00P${stamp}`)
  await modal.getByRole('tab', { name: 'نوع 1' }).click()
  await expect(modal.getByLabel('الشكل (اختياري)')).toHaveValue('Slim')
  await expect(modal.getByLabel('المقاس (اختياري)')).toHaveValue('XL')
  await expect(modal.getByLabel('FN SKU (اختياري)')).toHaveValue(`X00${stamp}`)
  const fold = modal.getByRole('button', { name: /الوصف بالعربي والإنجليزي/ })
  await expect(fold).toHaveAttribute('aria-expanded', 'false')
  await expect(modal.getByLabel('الوصف بالعربي *')).toHaveCount(0)
  await fold.click()
  await expect(modal.getByLabel('الوصف بالعربي *')).toHaveValue('وصف')
  await page.screenshot({ path: test.info().outputPath('edit-ar.png') })
})
