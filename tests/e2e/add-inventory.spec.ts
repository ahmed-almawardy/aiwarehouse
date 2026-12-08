/**
 * Live end-to-end checks for the read-only Products page, the Add inventory page and auto-save.
 *
 * Live tests (see helpers/live.ts for the accounts and environment variables). Merchants named "Jumia",
 * "Amazon Egypt" and "Cairo Dealer" must exist and be active.
 */
import { expect, test, type Page } from '@playwright/test'
import { LIVE, signIn, skipUnlessLive } from './helpers/live'

const ADMIN = LIVE.admin
const MODERATOR = LIVE.moderator
const NORMAL = LIVE.normal

skipUnlessLive()
test.describe.configure({ mode: 'serial' })

// 1×1 PNGs (red and blue) used as product and variant photos.
const PNG_RED = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==', 'base64')
const PNG_BLUE = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPj/HwADBwIAMCbHYQAAAABJRU5ErkJggg==', 'base64')
const photo = (name: string, buffer = PNG_RED) => ({ name, mimeType: 'image/png', buffer })

const stamp = Date.now().toString(36).toUpperCase()
const productName = `E2E Phone ${stamp}`

async function pickMerchant(page: Page, name: string) {
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('combobox').last().fill(name)
  await page.getByRole('option', { name: new RegExp(name) }).first().click()
}

async function addSku(page: Page, sku: string, merchant: string) {
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('SKU *').fill(sku)
  await pickMerchant(page, merchant)
  await dialog.getByRole('button', { name: 'Save SKU' }).click()
  await expect(dialog.locator('.inv-sku-list')).toContainText(sku)
}

async function fillVariant(page: Page, v: { skus: Array<[string, string]>; price: string; quantity: string; color: string; arabic: string; description: string; photo: ReturnType<typeof photo> }) {
  const dialog = page.getByRole('dialog')
  for (const [index, [sku, merchant]] of v.skus.entries()) {
    if (index > 0) await dialog.getByRole('button', { name: 'Add another SKU' }).click()
    await addSku(page, sku, merchant)
  }
  await dialog.getByLabel(/^Price/).fill(v.price)
  await dialog.getByLabel('Quantity *').fill(v.quantity)
  await dialog.locator('input[type="color"]').fill(v.color)
  await expect(dialog.locator('.inv-color-copy strong')).toHaveText(v.arabic)
  await dialog.getByLabel('Description *').fill(v.description)
  await dialog.locator('.inv-variant input[type="file"]').setInputFiles(v.photo)
}

test('admin adds a product with two variants; the draft (photos included) survives a refresh', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/addInventory')
  await expect(page.getByRole('heading', { name: 'Add inventory' })).toBeVisible()
  await page.getByRole('button', { name: 'Add product' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('heading', { name: 'Add product' })).toBeVisible()

  // Every field is required: submitting an empty form explains what is missing.
  await dialog.getByRole('button', { name: 'Add product' }).click()
  await expect(dialog.getByRole('alert')).toHaveText('Add at least one variant.')

  await dialog.getByLabel('Product name *').fill(productName)
  await dialog.getByLabel('Brand *').fill('Samsung')
  await dialog.getByLabel('Description *').fill('Flagship phone added by the e2e suite.')
  await dialog.locator('.inv-grid input[type="file"]').setInputFiles(photo('product.png', PNG_BLUE))

  await dialog.getByRole('button', { name: 'Add variant' }).click()
  // A SKU needs a merchant chosen from the list before ✓ accepts it.
  await dialog.getByLabel('SKU *').fill(`E2E-${stamp}-BLK`)
  await dialog.getByRole('button', { name: 'Save SKU' }).click()
  await expect(dialog.getByRole('alert')).toHaveText('Choose a merchant from the list.')
  await dialog.getByLabel('SKU *').fill('')
  await fillVariant(page, {
    skus: [[`E2E-${stamp}-BLK`, 'Jumia'], [`AMZ-${stamp}-BLK`, 'Amazon Egypt']],
    price: '1499.50', quantity: '5', color: '#000000', arabic: 'أسود', description: '128 GB', photo: photo('black.png'),
  })

  // "Add variant" keeps the first variant as a draft chip with its photo thumbnail.
  await dialog.getByRole('button', { name: 'Add variant' }).click()
  await expect(dialog.getByRole('tab', { name: 'Variant 1' }).locator('img')).toBeVisible()
  await fillVariant(page, {
    skus: [[`CD-${stamp}-WHT`, 'Cairo Dealer']],
    price: '1599', quantity: '3', color: '#FFFFFF', arabic: 'أبيض', description: '256 GB', photo: photo('white.png', PNG_BLUE),
  })

  // Refresh: the modal, both variants, their SKUs and photos come back — nothing is in the database yet.
  await page.waitForTimeout(700)
  await page.reload()
  const restored = page.getByRole('dialog')
  await expect(restored.getByText('Your unsaved draft was restored.')).toBeVisible()
  await expect(restored.getByRole('tab', { name: 'Variant 1' }).locator('img')).toBeVisible()
  await expect(restored.getByRole('tab', { name: 'Variant 2' }).locator('img')).toBeVisible()
  await restored.getByRole('tab', { name: 'Product' }).click()
  await expect(restored.getByLabel('Product name *')).toHaveValue(productName)
  await restored.getByRole('tab', { name: 'Variant 1' }).click()
  await expect(restored.locator('.inv-sku-list')).toContainText(`AMZ-${stamp}-BLK`)
  await expect(restored.locator('.inv-color-copy strong')).toHaveText('أسود')

  await restored.getByRole('button', { name: 'Add product' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('status').filter({ hasText: `${productName} was added.` })).toBeVisible()

  // The new product is opened in the list with both variants, their merchant SKUs and Arabic colour names.
  await expect(page.getByRole('button', { name: `Hide product details ${productName}` })).toBeVisible()
  const details = page.locator('.product-detail-panel')
  await expect(details.locator('.product-batch-card')).toHaveCount(2)
  await expect(details).toContainText(`E2E-${stamp}-BLK`)
  await expect(details).toContainText('Amazon Egypt')
  await expect(details).toContainText('أبيض')

  // After submit the draft is gone: a new "Add product" starts empty.
  await page.reload()
  await page.getByRole('button', { name: 'Add product' }).click()
  const next = page.getByRole('dialog')
  await expect(next.getByLabel('Product name *')).toHaveValue('')
  await expect(next.getByText('Your unsaved draft was restored.')).toHaveCount(0)

  // The same product can't be added twice (case and spacing don't matter): the form offers the existing one.
  await next.getByLabel('Product name *').fill(`  ${productName.toLowerCase()} `)
  await next.getByLabel('Brand *').fill('SAMSUNG')
  await expect(next.getByRole('alert').filter({ hasText: "already exists, so it can't be added twice" })).toBeVisible()
  await next.getByRole('button', { name: 'Open the existing product' }).click()
  const existing = page.getByRole('dialog')
  await expect(existing.getByRole('heading', { name: 'Edit product' })).toBeVisible()
  await expect(existing.getByLabel('Product name *')).toHaveValue(productName)
  await expect(existing.getByRole('tab', { name: 'Variant 2' })).toBeVisible()
  await existing.getByRole('button', { name: 'Close' }).click()
})

test('stock in adds stock to a variant and Received from merchants logs every stock-in', async ({ page }) => {
  await signIn(page, ADMIN)
  const search = 'Search by product, SKU, merchant or colour'
  const rows = page.locator('.wd-row')

  // Creating the product logged each variant's opening stock, from its first merchant.
  await page.goto('/admin/receivedFromMerchants')
  await page.getByLabel(search).fill(productName)
  await expect(rows).toHaveCount(2)
  const openingBlack = rows.filter({ hasText: `E2E-${stamp}-BLK` })
  await expect(openingBlack).toContainText('Opening stock')
  await expect(openingBlack).toContainText('Jumia')
  await expect(openingBlack.locator('.wd-strong')).toHaveText('+5')
  await expect(openingBlack).toContainText(`Added by: ${ADMIN}`)
  await expect(rows.filter({ hasText: `CD-${stamp}-WHT` })).toContainText('Cairo Dealer')

  // Stock In: variants are read-only; Add stock keeps the colour, defaults price and quantity to the variant's.
  await page.goto('/admin/stock-in')
  await page.getByLabel('Search by name, brand, SKU, barcode, or ID').fill(productName)
  await page.getByRole('button', { name: new RegExp(productName) }).click()
  const black = page.locator('.si-variant').filter({ hasText: 'أسود' })
  await expect(black).toContainText(`AMZ-${stamp}-BLK`)
  await expect(black.locator('input, select, textarea')).toHaveCount(0)
  await black.getByRole('button', { name: 'Add stock' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('heading', { name: 'Add stock to variant' })).toBeVisible()
  await expect(dialog).toContainText("Same colour as the variant; it can't be changed")
  await expect(dialog.getByLabel(/^Quantity received/)).toHaveValue('5')
  await expect(dialog.getByLabel(/^Unit price/)).toHaveValue('1499.50')
  const merchant = dialog.getByLabel(/^Received from merchant/)
  await expect(merchant.locator('option:not([disabled])')).toHaveText([`Jumia · E2E-${stamp}-BLK`, `Amazon Egypt · AMZ-${stamp}-BLK`])
  await merchant.selectOption({ label: `Amazon Egypt · AMZ-${stamp}-BLK` })
  await dialog.getByLabel(/^Quantity received/).fill('7')
  await dialog.getByLabel(/^Unit price/).fill('1450')
  await dialog.getByRole('button', { name: 'Add stock' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('status').filter({ hasText: 'Added 7 units from Amazon Egypt.' })).toBeVisible()
  await expect(black.locator('.so-strong')).toHaveText('12')
  await expect(black).toContainText('1,499.50') // the variant keeps its own price

  // A quantity correction made on Add inventory is logged too (signed).
  await page.goto('/admin/addInventory')
  await page.getByLabel(/^Search by name/).fill(productName)
  await page.getByRole('button', { name: `View product details ${productName}`, exact: true }).click()
  await page.getByRole('button', { name: 'Edit product' }).click()
  const editor = page.getByRole('dialog')
  await editor.getByRole('tab', { name: 'Variant 1' }).click()
  await expect(editor.getByLabel('Quantity *')).toHaveValue('12')
  await editor.getByLabel('Quantity *').fill('9')
  // ...and a variant added while editing gets its own opening stock-in.
  await editor.getByRole('button', { name: 'Add variant' }).click()
  await fillVariant(page, {
    skus: [[`NOON-${stamp}-BLU`, 'Amazon Egypt'], [`CD-${stamp}-BLU`, 'Cairo Dealer']],
    price: '1799', quantity: '4', color: '#0000FF', arabic: 'أزرق', description: '512 GB', photo: photo('blue.png', PNG_BLUE),
  })
  await editor.getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)

  await page.goto('/admin/receivedFromMerchants')
  await page.getByLabel(search).fill(productName)
  await expect(rows).toHaveCount(5)
  const correction = rows.filter({ hasText: 'Correction' })
  await expect(correction.locator('.wd-strong')).toHaveText('-3')
  const opening = rows.filter({ hasText: `NOON-${stamp}-BLU` })
  await expect(opening).toContainText('Opening stock')
  await expect(opening).toContainText('Amazon Egypt') // credited to the variant's first merchant
  await expect(opening).toContainText(`Added by: ${ADMIN}`)
  await expect(opening.locator('.wd-strong')).toHaveText('+4')
  await expect(opening).toContainText('4 × EGP 1,799.00')
  const stockIn = rows.filter({ hasText: 'Stock in' })
  await expect(stockIn).toContainText('Amazon Egypt')
  await expect(stockIn.locator('.wd-strong')).toHaveText('+7')
  await expect(stockIn).toContainText('7 × EGP 1,450.00')

  // Arabic (RTL).
  await page.context().addCookies([{ name: 'catalogai_locale', value: 'ar', url: page.url() }])
  await page.goto('/admin/stock-in')
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
  await expect(page.getByRole('heading', { name: 'إدخال مخزون' })).toBeVisible()
})

test('a merchant missing from the list can be created from the variant SKU row', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/addInventory')
  await page.getByRole('button', { name: 'Add product' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'Add variant' }).click()
  const merchantName = `E2E Dealer ${stamp}`
  await dialog.getByLabel('SKU *').fill(`NEW-${stamp}`)
  const picker = dialog.locator('.entity-autocomplete input')
  await picker.fill(merchantName)
  await page.getByText(`"${merchantName}" not found. Add it as a new merchant`).click()
  await expect(picker).toHaveValue(merchantName)
  await dialog.getByRole('button', { name: 'Save SKU' }).click()
  await expect(dialog.locator('.inv-sku-list')).toContainText(merchantName)
  await dialog.getByRole('button', { name: 'Discard draft' }).click()
  await dialog.getByRole('button', { name: 'Click again to discard' }).click()

  await page.goto('/admin/merchants')
  await expect(page.getByText(merchantName).first()).toBeVisible()
})

test('moderators read Received from merchants but cannot add stock', async ({ page }) => {
  await signIn(page, MODERATOR)
  await page.goto('/admin/receivedFromMerchants')
  await expect(page.locator('.wd-card')).toBeVisible()
  await expect(page.locator('.admin-nav-link[href="/admin/stock-in"]')).toHaveCount(0)
})

test('two different products can be added one after the other', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/addInventory')
  for (const [suffix, color, arabic] of [['Mini', '#FF0000', 'أحمر'], ['Max', '#00FF00', 'أخضر']] as const) {
    await page.getByRole('button', { name: 'Add product' }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByLabel('Product name *').fill(`${productName} ${suffix}`)
    await dialog.getByLabel('Brand *').fill('Samsung')
    await dialog.getByLabel('Description *').fill(`${suffix} edition.`)
    await dialog.locator('.inv-grid input[type="file"]').setInputFiles(photo(`${suffix}.png`))
    await dialog.getByRole('button', { name: 'Add variant' }).click()
    await fillVariant(page, {
      skus: [[`E2E-${stamp}-${suffix.toUpperCase()}`, 'Jumia']], price: '999', quantity: '2', color, arabic,
      description: suffix, photo: photo(`${suffix}-v.png`),
    })
    await dialog.getByRole('button', { name: 'Add product' }).click()
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await expect(page.getByRole('status').filter({ hasText: `${productName} ${suffix} was added.` })).toBeVisible()
  }
})

test('the products page is view-only, even for an admin', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/products')
  await expect(page.getByRole('heading', { name: 'Products' })).toBeVisible()
  await expect(page.getByText('View only. Products are added from Add inventory.')).toBeVisible()
  await page.getByLabel(/^Search by name/).fill(productName)
  await page.getByRole('button', { name: `View product details ${productName}`, exact: true }).click()
  await expect(page.locator('.product-detail-panel')).toContainText(`CD-${stamp}-WHT`)
  for (const name of ['Add product', 'Edit product', 'Delete', 'Restock', 'Receive stock at merchant']) {
    await expect(page.getByRole('button', { name, exact: true })).toHaveCount(0)
  }
  // The search survives a refresh (auto-save of filters).
  await page.reload()
  await expect(page.getByLabel(/^Search by name/)).toHaveValue(productName)
})

test('a rejected SKU keeps everything the admin typed', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/addInventory')
  await page.getByRole('button', { name: 'Add product' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Product name *').fill(`${productName} copy`)
  await dialog.getByLabel('Brand *').fill('Samsung')
  await dialog.getByLabel('Description *').fill('Same SKU as an existing variant.')
  await dialog.locator('.inv-grid input[type="file"]').setInputFiles(photo('product.png'))
  await dialog.getByRole('button', { name: 'Add variant' }).click()
  await fillVariant(page, {
    skus: [[`e2e-${stamp}-blk`, 'Jumia']], price: '10', quantity: '0', color: '#FF0000', arabic: 'أحمر', description: 'dup', photo: photo('red.png'),
  })
  await dialog.getByRole('button', { name: 'Add product' }).click()
  await expect(dialog.getByRole('alert')).toContainText('already assigned')
  await expect(dialog.locator('.inv-sku-list')).toContainText(`e2e-${stamp}-blk`)
  await dialog.getByRole('button', { name: 'Discard draft' }).click()
  await dialog.getByRole('button', { name: 'Click again to discard' }).click()
  await expect(dialog.getByRole('tab', { name: 'Variant 1' })).toHaveCount(0)
})

test('only Admin and Dev see Add inventory', async ({ page }) => {
  test.skip(!MODERATOR || !NORMAL, 'Set E2E_MODERATOR_EMAIL and E2E_NORMAL_EMAIL')
  for (const email of [MODERATOR, NORMAL]) {
    await page.context().clearCookies()
    await signIn(page, email)
    await page.goto('/admin/products')
    await expect(page.getByRole('heading', { name: 'Products' })).toBeVisible()
    await expect(page.getByRole('link', { name: 'Add inventory' })).toHaveCount(0)
    await page.goto('/admin/addInventory')
    await expect(page.getByText('Access restricted').first()).toBeVisible()
  }
})

test('both catalogue pages fit a 390px phone screen in Arabic (RTL)', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await signIn(page, ADMIN, 'ar')
  for (const path of ['/admin/products', '/admin/addInventory']) {
    await page.goto(path)
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
    await expect(page.locator('.product-list-card')).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)).toBe(false)
  }
  await page.getByRole('button', { name: 'ضيف منتج' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'ضيف نوع' }).click()
  expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)).toBe(false)
})
