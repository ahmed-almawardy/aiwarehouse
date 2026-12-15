/**
 * Prepare to stock-out: several variants, a saved quantity each (a label that can be edited), prices from the oldest
 * stock first with a note when a quantity is split, the PDF / Excel files named after the product, and the stock-out.
 */
import { readFile } from 'node:fs/promises'
import { expect, test, type Page } from '@playwright/test'
import { LIVE, signIn, skipUnlessLive } from './helpers/live'

test.describe.configure({ mode: 'serial' })
skipUnlessLive()

const API = process.env.E2E_API_BASE || 'http://127.0.0.1:8000'
const stamp = Date.now().toString(36).toUpperCase()
const name = `E2E Order ${stamp}`
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==', 'base64')
let productId = ''

/** Black: 3 units at 100 (opening stock), then 4 more at 120. White: 5 units at 80. */
async function createProduct(page: Page) {
  const merchants = await (await page.request.get(`${API}/api/v1/admin/merchants`)).json()
  const amazon = merchants.items.find((item: { name: string }) => item.name === 'Amazon Egypt')
  const variant = (color: string, hex: string, price: string, quantity: number, sku: string) => ({
    price, quantity, color_name: color, color_hex: hex, description_ar: 'وصف', description_en: 'About', photo_count: 1,
    merchant_skus: [{ merchant_id: amazon.id, sku }],
  })
  const payload = {
    name, name_ar: `طلبية ${stamp}`, brand: 'E2E', category: 'Phones', description_ar: 'منتج اختبار الصرف', description_en: 'Stock-out order product', photo_count: 1,
    variants: [variant('Black', '#000000', '100.00', 3, `ORD-BLK-${stamp}`), variant('White', '#ffffff', '80.00', 5, `ORD-WHT-${stamp}`)],
  }
  const form = new FormData()
  form.append('payload', JSON.stringify(payload))
  form.append('product_photos', new Blob([PNG], { type: 'image/png' }), 'p.png')
  for (const index of [1, 2]) form.append('variant_photos', new Blob([PNG], { type: 'image/png' }), `v${index}.png`) // one per variant
  const created = await page.request.post(`${API}/api/v1/products/inventory`, { multipart: form })
  expect(created.status(), await created.text()).toBe(201)
  const product = (await created.json()).product
  productId = product.id
  const black = product.product_props.find((item: { color_name: string }) => item.color_name === 'Black')
  await new Promise(resolve => setTimeout(resolve, 50)) // the restock is newer than the opening stock
  const stocked = await page.request.post(`${API}/api/v1/products/${productId}/props/${black.id}/stock-in`, {
    data: { merchant_id: amazon.id, quantity: 4, unit_price: '120.00' } })
  expect(stocked.status(), await stocked.text()).toBe(201)
}

async function openOrder(page: Page, search: string, button: string, details: string) {
  await page.goto('/admin/productInventory')
  await page.getByLabel(search).fill(name)
  await page.getByRole('button', { name: `${details} ${name}`, exact: true }).click()
  await page.getByRole('button', { name: button }).click()
}

test('an order takes the oldest stock first, exports, and stocks out', async ({ page }) => {
  test.setTimeout(120_000)
  await signIn(page, LIVE.admin)
  await createProduct(page)
  await openOrder(page, 'Search by name, brand, product code, barcode or number', 'Prepare to stock-out', 'View product details')
  const dialog = page.getByRole('dialog', { name: 'Prepare to stock-out' })
  await expect(dialog.getByRole('checkbox')).toHaveCount(2)

  // Black: 9 is more than the 7 available; 5 is saved (Enter) into a label, and it is split over two stocks.
  await dialog.getByRole('checkbox', { name: 'Black' }).check()
  const quantity = dialog.getByLabel('Quantity *')
  await expect(quantity).toBeFocused()
  await expect(quantity).toHaveAttribute('max', '7')
  await quantity.fill('9')
  await dialog.getByRole('button', { name: 'Save the quantity' }).click()
  await expect(dialog.getByRole('alert')).toHaveText('Enter a whole number from 1 to 7.')
  await quantity.fill('5')
  await quantity.press('Enter')
  await expect(dialog.locator('.sod-chip')).toContainText('5 units')
  const fifo = dialog.locator('.sod-fifo')
  await expect(fifo).toContainText('The oldest stock isn’t enough, so the quantity is split')
  await expect(fifo.locator('li')).toHaveCount(2)
  await expect(fifo.locator('li').first()).toContainText(/^3 at EGP\s?100\.00 \(stock received/)
  await expect(fifo.locator('li').nth(1)).toContainText(/^2 at EGP\s?120\.00/)

  // The label can be edited: 3 fits the oldest stock (no split), then back to 5.
  await dialog.getByRole('button', { name: 'Change the quantity' }).click()
  await expect(quantity).toHaveValue('5')
  await quantity.fill('3')
  await quantity.press('Enter')
  await expect(fifo).not.toHaveClass(/split/)
  await expect(fifo).toContainText(/3 at EGP\s?100\.00/)
  await dialog.getByRole('button', { name: 'Change the quantity' }).click()
  await quantity.fill('5')
  await quantity.press('Enter')

  await dialog.getByRole('checkbox', { name: 'White' }).check()
  await quantity.fill('2')
  await dialog.getByRole('button', { name: 'Save the quantity' }).click()
  await expect(dialog.locator('.sod-total')).toHaveText(/Total: 7 units · EGP\s?700\.00/)
  await page.screenshot({ path: test.info().outputPath('order-en.png') })

  // Export: PDF and Excel, named after the product.
  for (const [label, extension] of [['PDF', 'pdf'], ['Excel (xlsx)', 'xlsx']] as const) {
    await dialog.getByRole('button', { name: 'Export' }).click()
    const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('menuitem', { name: label }).click()])
    expect(download.suggestedFilename()).toBe(`${name}.${extension}`)
    const bytes = await readFile((await download.path())!)
    expect(bytes.subarray(0, 4).toString('latin1')).toBe(extension === 'pdf' ? '%PDF' : 'PK\u0003\u0004')
  }

  // Stock out needs the merchant; then it takes the units off the stock.
  await dialog.getByRole('button', { name: 'Stock out', exact: true }).click()
  await expect(dialog.getByRole('alert')).toHaveText('Choose the merchant to stock out to.')
  await dialog.locator('.entity-autocomplete input').fill('Amazon')
  await page.getByRole('option', { name: /Amazon Egypt/ }).first().click()
  await dialog.getByRole('button', { name: 'Stock out', exact: true }).click()
  const sure = page.getByRole('alertdialog', { name: 'Stock out this order?' })
  await expect(sure).toContainText(`7 units of ${name} go to Amazon Egypt`)
  const [response] = await Promise.all([
    page.waitForResponse(answer => answer.url().endsWith(`/products/${productId}/stock-out-order`) && answer.request().method() === 'POST'),
    sure.getByRole('button', { name: 'Stock out' }).click(),
  ])
  expect(response.status()).toBe(201)
  await expect(dialog).toHaveCount(0)
  const { product } = await response.json()
  expect(Object.fromEntries(product.product_props.map((item: { color_name: string; quantity: number }) => [item.color_name, item.quantity]))).toEqual({ Black: 2, White: 3 })
  const withdrawals = await (await page.request.get(`${API}/api/v1/admin/withdrawals`, { params: { search: name } })).json()
  expect(withdrawals.items.map((item: { quantity: number; unit_price: string }) => `${item.quantity}@${item.unit_price}`).sort()).toEqual(['2@120.00', '2@80.00', '3@100.00'])
})

test('in Arabic the button and the dialog read right to left', async ({ page }) => {
  await signIn(page, LIVE.admin, 'ar')
  await openOrder(page, 'دوّر بالاسم أو الماركة أو كود المنتج أو الباركود أو الرقم', 'تحرير الطلبية (للصرف)', 'اعرض تفاصيل المنتج')
  const dialog = page.getByRole('dialog', { name: 'تحرير الطلبية (للصرف)' })
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
  await dialog.getByRole('checkbox', { name: 'Black' }).check()
  await dialog.getByLabel('الكمية *').fill('2')
  await dialog.getByLabel('الكمية *').press('Enter')
  await expect(dialog.locator('.sod-chip')).toContainText('2 وحدة')
  await expect(dialog.locator('.sod-fifo')).toContainText('2 وحدة بسعر')
  await dialog.getByRole('button', { name: 'تصدير' }).click()
  await expect(page.getByRole('menuitem', { name: 'إكسل (xlsx)' })).toBeVisible()
  await page.screenshot({ path: test.info().outputPath('order-ar.png') })
})
