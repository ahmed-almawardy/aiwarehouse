/**
 * Categories have a table of their own: the form searches them by name and saves the id. The lists it suggests from show a photo
 * of a product beside each name that has one.
 */
import { expect, test, type Page } from '@playwright/test'
import { LIVE, searchFor, signIn, skipUnlessLive } from './helpers/live'

test.describe.configure({ mode: 'serial' })
skipUnlessLive()

const API = process.env.E2E_API_BASE || 'http://127.0.0.1:8000'
const stamp = Date.now().toString(36).toUpperCase()
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==', 'base64')
const lamps = `Lamps ${stamp}`
let product = { id: '', category_id: '' }
let empty = { id: '', name: '' }

const field = (page: Page) => page.getByRole('dialog').getByLabel('Category *', { exact: true })
const option = (page: Page, name: string) => page.getByRole('listbox').getByRole('option').filter({ hasText: name })
const lists = async (page: Page) => await (await page.request.get(`${API}/api/v1/products/categories`)).json() as
  { items: Array<{ id: string; name: string; photo_url: string | null }>; subcategories: Array<{ id: string; name: string; category_id: string }> }

/** Saves the open dialog, and gives back what it sent for the product. */
async function save(page: Page) {
  const sent = new Promise<Record<string, unknown>>(done => { sending = done })
  await page.getByRole('dialog').getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  return sent
}
let sending: ((body: Record<string, unknown>) => void) | undefined
/** Edits go over the live connection, or as a request. */
function watchEdits(page: Page) {
  page.on('websocket', socket => socket.on('framesent', ({ payload }) => { if (String(payload).includes('"products.update"')) sending?.(JSON.parse(String(payload))) }))
  page.on('request', request => { if (request.method() === 'PATCH' && request.url().endsWith(`/products/${product.id}`)) sending?.(request.postDataJSON()) })
}
const current = async (page: Page) => (await (await page.request.get(`${API}/api/v1/admin/products?search=${encodeURIComponent(`Desk lamp ${stamp}`)}`)).json()).items[0]

async function openProduct(page: Page) {
  await page.goto('/admin/productInventory')
  await searchFor(page.getByPlaceholder(/search/i).first(), `Desk lamp ${stamp}`)
  await page.getByRole('button', { name: new RegExp(`Desk lamp ${stamp}`) }).first().click()
  await page.getByRole('button', { name: 'Edit product' }).first().click()
  await expect(field(page)).toBeVisible()
}

test('one row for each category, whatever its capitals, and products and subcategories have its id', async ({ page }) => {
  await signIn(page, LIVE.admin)
  const seller = (await (await page.request.get(`${API}/api/v1/admin/merchants`)).json()).items.find((item: { name: string }) => item.name === 'Noon').id
  const add = (data: object) => page.request.post(`${API}/api/v1/products/detail-options`, { data }).then(answer => answer.json())
  const subcategory = await add({ kind: 'subcategory', name: 'Desk', category: lamps })
  empty = await add({ kind: 'category', name: `Lanterns ${stamp}` })
  const form = new FormData()
  form.append('payload', JSON.stringify({
    name: `Desk lamp ${stamp}`, name_ar: `أباجورة ${stamp}`, brand: 'E2E', category: lamps.toUpperCase(), subcategory_id: subcategory.id, description_ar: 'وصف', description_en: 'About',
    variants: [{ price: '90.00', quantity: 4, color_name: 'Red', color_hex: '#ff0000', description_ar: 'وصف', description_en: 'About', photo_count: 1, merchant_skus: [{ merchant_id: seller, sku: `L-${stamp}` }] }],
  }))
  form.append('variant_photos', new Blob([PNG], { type: 'image/png' }), 'v.png')
  const created = await page.request.post(`${API}/api/v1/products/inventory`, { multipart: form })
  expect(created.status(), await created.text()).toBe(201)
  product = (await created.json()).product
  expect(product).toMatchObject({ category: lamps, category_id: subcategory.category_id, subcategory_name: 'Desk' })
  const { items, subcategories } = await lists(page)
  expect(items.filter(item => item.name.toLowerCase() === lamps.toLowerCase())).toHaveLength(1)
  expect(subcategories.every(item => items.some(({ id }) => id === item.category_id))).toBe(true)
})

test('the category is searched by its name and saved by its id, with a photo beside each that has one', async ({ page }) => {
  watchEdits(page)
  await signIn(page, LIVE.admin)
  await openProduct(page)
  await expect(field(page)).toHaveValue(lamps)
  await expect(page.getByRole('dialog').locator('.inv-category .option-photo img')).toHaveCount(1) // the chosen one's, in the field

  await field(page).fill(stamp.toLowerCase()) // any part of the name
  await expect(option(page, stamp)).toHaveCount(3) // the two, and "add it as a category"
  const shown = option(page, lamps).locator('.option-photo img')
  await expect(shown).toBeVisible()
  await expect.poll(() => shown.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(0)
  await expect(option(page, empty.name).locator('.option-photo svg')).toBeVisible() // no product yet: a picture sign, the names stay in line
  await option(page, empty.name).click()
  await expect(field(page)).toHaveValue(empty.name)
  await expect(page.getByLabel('Subcategory', { exact: true })).toHaveValue('') // "Desk" belongs to the lamps

  const body = await save(page)
  expect(body.category_id).toBe(empty.id)
  expect(body).not.toHaveProperty('category')
  expect(body.subcategory_id).toBeNull()
  await expect.poll(async () => (await current(page)).category).toBe(empty.name)
})

test('every search for products shows their photos in what it finds', async ({ page }) => {
  await signIn(page, LIVE.admin)
  for (const path of ['/admin/products', '/admin/productInventory', '/admin/stock-in', '/admin/stock-out', '/admin/receivedFromMerchants']) {
    await page.goto(path)
    await searchFor(page.locator('.admin-content').locator('input[type=search], input[placeholder*="earch"]').first(), `Desk lamp ${stamp}`)
    const found = page.locator('.wd-row, .so-product-row, .product-list li, .product-card, tbody tr, article, button').filter({ hasText: `Desk lamp ${stamp}` }).first()
    await expect(found, path).toBeVisible()
    const photo = page.locator('.admin-content img[src*="/media/"]').first()
    await expect(photo, path).toBeVisible()
    await expect.poll(() => photo.evaluate((image: HTMLImageElement) => image.naturalWidth), path).toBeGreaterThan(0)
  }
})

test('a new category is added to the table from the field, and its subcategories are its own', async ({ page }) => {
  watchEdits(page)
  await signIn(page, LIVE.admin)
  await openProduct(page)
  await expect(field(page)).toHaveValue(empty.name)
  const name = `Torches ${stamp}`
  await field(page).fill(name)
  await option(page, name).click()
  await expect.poll(async () => (await lists(page)).items.some(item => item.name === name)).toBe(true)
  const made = (await lists(page)).items.find(item => item.name === name)!
  const sub = page.getByRole('dialog').getByLabel('Subcategory', { exact: true })
  await sub.click()
  await expect(page.getByRole('listbox').getByRole('option')).toHaveText(['General']) // the one every category starts with
  await sub.fill('Camping')
  await page.getByRole('option', { name: /Camping/ }).click()
  await expect(sub).toHaveValue('Camping')
  expect((await lists(page)).subcategories.find(item => item.category_id === made.id && item.name === 'Camping')).toBeTruthy()

  // Typed without choosing it from the list, in other capitals: the same category, by its id.
  await field(page).fill(lamps.toLowerCase())
  await field(page).press('Tab')
  expect(await save(page)).toMatchObject({ category_id: product.category_id, subcategory_id: null })
  await expect.poll(async () => (await current(page)).category).toBe(lamps)
  expect((await page.request.delete(`${API}/api/v1/products/${product.id}`)).ok()).toBe(true)
})
