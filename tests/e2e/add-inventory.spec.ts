/**
 * Live end-to-end checks for the read-only Products page, the Add inventory page and auto-save.
 *
 * Live tests (see helpers/live.ts for the accounts and environment variables). Merchants named "Jumia",
 * "Amazon Egypt" and "Cairo Dealer" must exist as active dealers (the SKU picker lists dealers only).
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
// The first bytes of a video are enough here: the browser only shows a preview, the server is tested separately.
const video = (name: string, mimeType = 'video/mp4') => ({ name, mimeType, buffer: Buffer.concat([Buffer.from([0, 0, 0, 24]), Buffer.from('ftypmp42'), Buffer.alloc(64)]) })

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

/** Choose a category from the list, or add a new one ("… is new. Add it as a category"). */
async function pickCategory(page: Page, name: string, label = 'Category *') {
  await page.getByRole('dialog').getByLabel(label).fill(name)
  await page.getByRole('option', { name: new RegExp(name) }).first().click()
}

async function fillProduct(page: Page, name: string, description = 'Added by the e2e suite.') {
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Title (English) *').fill(name)
  await dialog.getByLabel('Title (Arabic) *').fill(`منتج ${name}`)
  await dialog.getByLabel('Brand (optional)').fill('Samsung')
  await pickCategory(page, 'Phones')
  await dialog.getByLabel('Description (Arabic) *').fill('اتضاف من اختبارات e2e.')
  await dialog.getByLabel('Description (English) *').fill(description)
  await dialog.locator('.inv-grid .mp-file').setInputFiles(photo(`${name}.png`))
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
  await expect(dialog.locator('.inv-color-copy input')).toHaveValue(v.arabic)
  await dialog.getByLabel('Description (English) *').fill(v.description) // the Arabic one is copied from the product
  await dialog.locator('.inv-variant .mp-file').setInputFiles(v.photo)
}

test('admin adds a product with two variants; the draft (photos included) survives a refresh', async ({ page }) => {
  test.setTimeout(60_000) // a long walk through the whole form
  await signIn(page, ADMIN)
  await page.goto('/admin/productInventory')
  await expect(page.getByRole('heading', { name: 'Add new product' })).toBeVisible()
  await page.getByRole('button', { name: 'Add product' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('heading', { name: 'Add product' })).toBeVisible()

  // Every field is required: an empty form marks each missing field red with its message under it, and the first
  // one gets the focus. The dialog stays open.
  await dialog.getByRole('button', { name: 'Add product' }).click()
  await expect(dialog.locator('.inv-alert')).toHaveText('Complete the highlighted fields.')
  const nameInput = dialog.getByLabel('Title (English) *')
  await expect(nameInput).toBeFocused()
  await expect(nameInput).toHaveAttribute('aria-invalid', 'true')
  await expect(dialog.locator('.inv-field.invalid, .mp.invalid')).toHaveCount(6) // two titles, category, two descriptions, photo (the brand is optional)
  await expect(dialog.locator('.inv-category .inv-error')).toHaveText('Choose the product’s category.')
  await expect(dialog.locator('.inv-field.invalid .inv-error').first()).toHaveText('This field is required.')

  // "Add variant" is locked until the product is complete.
  await expect(dialog.getByRole('button', { name: 'Add variant' })).toHaveAttribute('aria-disabled', 'true')
  await dialog.getByRole('button', { name: 'Add variant' }).click({ force: true })
  await expect(dialog.locator('.inv-alert')).toHaveText('Complete the product first (both titles, the category, both descriptions and the photo), then add a variant.')
  await expect(dialog.getByRole('tab', { name: 'Variant 1' })).toHaveCount(0)
  await expect(nameInput).toBeFocused()

  await nameInput.fill(productName)
  await expect(nameInput).toHaveAttribute('aria-invalid', 'false') // fixed: no longer red
  await dialog.getByLabel('Title (Arabic) *').fill('موبايل e2e')
  await dialog.getByLabel('Brand (optional)').fill('Samsung')
  await pickCategory(page, `Phones ${stamp}`) // a new category
  await expect(dialog.locator('.inv-category')).not.toHaveClass(/invalid/)
  await dialog.getByLabel('Description (Arabic) *').fill('موبايل فلاجشيب')
  await dialog.getByLabel('Description (English) *').fill('Flagship phone')
  await dialog.locator('.inv-grid .mp-file').setInputFiles(photo('product.png', PNG_BLUE))
  await expect(dialog.locator('.inv-field.invalid')).toHaveCount(0)
  await dialog.getByRole('button', { name: 'Add product' }).click()
  await expect(dialog.locator('.inv-alert')).toHaveText('Add at least one variant.')
  await expect(dialog.getByRole('button', { name: 'Add variant' })).toBeFocused()
  await expect(dialog.getByRole('button', { name: 'Add variant' })).toHaveAttribute('aria-disabled', 'false')

  await dialog.getByRole('button', { name: 'Add variant' }).click()
  // A new variant starts with the product's descriptions.
  await expect(dialog.getByLabel('Description (Arabic) *')).toHaveValue('موبايل فلاجشيب')
  await expect(dialog.getByLabel('Description (English) *')).toHaveValue('Flagship phone')
  // A SKU needs a merchant chosen from the list before ✓ accepts it.
  await dialog.getByLabel('SKU *').fill(`E2E-${stamp}-BLK`)
  await dialog.getByRole('button', { name: 'Save SKU' }).click()
  await expect(dialog.locator('.inv-skus .inv-error')).toHaveText('Choose a merchant from the list.')
  await dialog.getByLabel('SKU *').fill('')
  await fillVariant(page, {
    skus: [[`E2E-${stamp}-BLK`, 'Jumia'], [`AMZ-${stamp}-BLK`, 'Amazon Egypt']],
    price: '1499.50', quantity: '5', color: '#000000', arabic: 'أسود', description: '128 GB', photo: photo('black.png'),
  })

  // "Add variant" keeps the first (complete) variant as a draft chip with its photo thumbnail.
  await dialog.getByRole('button', { name: 'Add variant' }).click()
  await expect(dialog.getByRole('tab', { name: 'Variant 1' }).locator('img')).toBeVisible()
  // The new variant starts as a copy of the previous one, except for its colour and merchants (SKUs).
  await expect(dialog.getByLabel(/^Price/)).toHaveValue('1499.50')
  await expect(dialog.getByLabel('Quantity *')).toHaveValue('5')
  await expect(dialog.getByLabel('Description (English) *')).toHaveValue('128 GB')
  await expect(dialog.getByLabel('SKU *')).toHaveValue('')
  await expect(dialog.locator('.inv-color-copy input')).toHaveValue('')
  await fillVariant(page, {
    skus: [[`CD-${stamp}-WHT`, 'Cairo Dealer']],
    price: '1599', quantity: '3', color: '#FFFFFF', arabic: 'أبيض', description: '256 GB', photo: photo('white.png', PNG_BLUE),
  })

  // Typing the product's Arabic description copies it to the variants still showing it, as it is typed; the
  // variants' own English descriptions stay, and are not copied back to the product.
  await dialog.getByRole('tab', { name: 'Product' }).click()
  await dialog.getByLabel('Description (Arabic) *').pressSequentially(' جديد')
  await expect(dialog.getByLabel('Description (English) *')).toHaveValue('Flagship phone')
  await dialog.getByRole('tab', { name: 'Variant 1' }).click()
  await expect(dialog.getByLabel('Description (Arabic) *')).toHaveValue('موبايل فلاجشيب جديد')
  await expect(dialog.getByLabel('Description (English) *')).toHaveValue('128 GB')

  // Refresh: the modal, both variants, their SKUs and photos come back — nothing is in the database yet.
  await page.waitForTimeout(700)
  await page.reload()
  const restored = page.getByRole('dialog')
  await expect(restored.getByText('Your unsaved draft was restored.')).toBeVisible()
  await expect(restored.getByRole('tab', { name: 'Variant 1' }).locator('img')).toBeVisible()
  await expect(restored.getByRole('tab', { name: 'Variant 2' }).locator('img')).toBeVisible()
  await restored.getByRole('tab', { name: 'Product' }).click()
  await expect(restored.getByLabel('Title (English) *')).toHaveValue(productName)
  await restored.getByRole('tab', { name: 'Variant 1' }).click()
  await expect(restored.locator('.inv-sku-list')).toContainText(`AMZ-${stamp}-BLK`)
  await expect(restored.locator('.inv-color-copy input')).toHaveValue('أسود')

  // Valid: the dialog closes at once and the product is saved in the background.
  await restored.getByRole('button', { name: 'Add product' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0, { timeout: 1000 })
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
  await expect(next.getByLabel('Title (English) *')).toHaveValue('')
  await expect(next.getByText('Your unsaved draft was restored.')).toHaveCount(0)

  // The same product can't be added twice (case and spacing don't matter): the form offers the existing one.
  await next.getByLabel('Title (English) *').fill(`  ${productName.toLowerCase()} `)
  await next.getByLabel('Brand (optional)').fill('SAMSUNG')
  await expect(next.getByRole('alert').filter({ hasText: "already exists, so it can't be added twice" })).toBeVisible()
  await next.getByRole('button', { name: 'Open the existing product' }).click()
  const existing = page.getByRole('dialog')
  await expect(existing.getByRole('heading', { name: 'Edit product' })).toBeVisible()
  await expect(existing.getByLabel('Title (English) *')).toHaveValue(productName)
  await expect(existing.getByLabel('Category *')).toHaveValue(`Phones ${stamp}`) // kept with the product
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
  await page.getByLabel('Search by name, brand, product code, barcode or number').fill(productName)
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
  await expect(page.getByRole('status').filter({ hasText: /Added 7 units to .+ from Amazon Egypt\./ })).toBeVisible()
  await expect(black.locator('.so-strong')).toHaveText('12')
  await expect(black).toContainText('1,450.00') // a variant's price is the unit price of its newest stock row (DESIGN.md)

  // Every Add stock is its own stock record: a new row under the variant (newest first, highlighted).
  const blackStocks = page.getByLabel('Stock records: أسود').locator('.si-stock')
  await expect(blackStocks).toHaveCount(2)
  await expect(blackStocks.nth(0)).toHaveClass(/fresh/)
  await expect(blackStocks.nth(0)).toContainText('Stock in')
  await expect(blackStocks.nth(0)).toContainText('+7')
  await expect(blackStocks.nth(0)).toContainText('Amazon Egypt')
  await expect(blackStocks.nth(1)).toContainText('Opening stock')
  await expect(blackStocks.nth(1)).toContainText('+5')
  await black.getByRole('button', { name: 'Add stock' }).click()
  await dialog.getByLabel(/^Received from merchant/).selectOption({ label: `Jumia · E2E-${stamp}-BLK` })
  await dialog.getByLabel(/^Quantity received/).fill('3')
  await dialog.getByRole('button', { name: 'Add stock' }).click()
  await expect(blackStocks).toHaveCount(3)
  await expect(blackStocks.nth(0)).toContainText('+3')
  await expect(blackStocks.nth(0)).toContainText('Jumia')
  await expect(black.locator('.so-strong')).toHaveText('15')

  // A click on the row (not its photo or button) opens the variant's details.
  await black.locator('.so-color').click()
  const info = page.getByRole('dialog', { name: 'Variant details' })
  await expect(info).toContainText('In stock')
  await expect(info).toContainText('15 units')
  await page.keyboard.press('Escape')
  await expect(info).toHaveCount(0)

  // A quantity correction made on Add inventory is logged too (signed).
  await page.goto('/admin/productInventory')
  await page.getByLabel(/^Search by name/).fill(productName)
  await page.getByRole('button', { name: `View product details ${productName}`, exact: true }).click()
  await page.getByRole('button', { name: 'Edit product' }).click()
  const editor = page.getByRole('dialog')
  await editor.getByRole('tab', { name: 'Variant 1' }).click()
  await expect(editor.getByLabel('Quantity *')).toHaveValue('15')
  await editor.getByLabel('Quantity *').fill('12')
  // ...and a variant added while editing gets its own opening stock-in.
  await editor.getByRole('button', { name: 'Add variant' }).click()
  await fillVariant(page, {
    skus: [[`NOON-${stamp}-BLU`, 'Amazon Egypt'], [`CD-${stamp}-BLU`, 'Cairo Dealer']],
    price: '1799', quantity: '4', color: '#0000FF', arabic: 'أزرق', description: '512 GB', photo: photo('blue.png', PNG_BLUE),
  })
  await editor.getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('status').filter({ hasText: `${productName} was updated.` })).toBeVisible() // saved in the background

  await page.goto('/admin/receivedFromMerchants')
  await page.getByLabel(search).fill(productName)
  await expect(rows).toHaveCount(6)
  const correction = rows.filter({ hasText: 'Correction' })
  await expect(correction.locator('.wd-strong')).toHaveText('-3')
  const opening = rows.filter({ hasText: `NOON-${stamp}-BLU` })
  await expect(opening).toContainText('Opening stock')
  await expect(opening).toContainText('Amazon Egypt') // credited to the variant's first merchant
  await expect(opening).toContainText(`Added by: ${ADMIN}`)
  await expect(opening.locator('.wd-strong')).toHaveText('+4')
  await expect(opening).toContainText('4 × EGP 1,799.00')
  const stockIn = rows.filter({ hasText: 'Stock in' }).filter({ hasText: '+7' })
  await expect(stockIn).toContainText('Amazon Egypt')
  await expect(stockIn.locator('.wd-strong')).toHaveText('+7')
  await expect(stockIn).toContainText('7 × EGP 1,450.00')
  // A click on a ledger row opens its details.
  await stockIn.locator('.wd-merchant').click()
  const receipt = page.getByRole('dialog', { name: 'Stock-in details' })
  await expect(receipt).toContainText('Unit price')
  await expect(receipt).toContainText('5 → 12') // the variant went from 5 to 12 units
  await page.keyboard.press('Escape')
  await expect(receipt).toHaveCount(0)

  // Arabic (RTL).
  await page.context().addCookies([{ name: 'aiwarehouse_locale', value: 'ar', url: page.url() }])
  await page.goto('/admin/stock-in')
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
  await expect(page.getByRole('heading', { name: 'إضافة مخزون' })).toBeVisible()
})

test('product and variant photos open in the lightbox', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/stock-in')
  await page.getByLabel('Search by name, brand, product code, barcode or number').fill(productName)
  const row = page.getByRole('button', { name: new RegExp(productName) })
  await row.locator('img').click()
  const viewer = page.getByRole('dialog', { name: 'Photo viewer' })
  await expect(viewer).toBeVisible()
  await expect(row).toHaveAttribute('aria-expanded', 'false') // the photo opened, not the row
  await page.keyboard.press('Escape')
  await expect(viewer).toHaveCount(0)

  // Opened from a variant: page through the product's photos (product + its variants).
  await row.click()
  await page.locator('.si-variant img').first().click()
  await expect(viewer.locator('.lightbox-count')).toHaveText(/^\d+ \/ [3-9]$/)
  const first = await viewer.locator('.lightbox-stage img').getAttribute('src')
  await viewer.getByRole('button', { name: 'Next photo' }).click()
  await expect(viewer.locator('.lightbox-stage img')).not.toHaveAttribute('src', first!)
  await viewer.locator('.lightbox-stage img').click()
  await expect(viewer.locator('.lightbox-stage img')).toHaveClass(/zoomed/)
  await viewer.getByRole('button', { name: 'Close' }).click()
  await expect(viewer).toHaveCount(0)

  // Inside a modal, Esc closes the photo only; the modal stays open.
  await page.goto('/admin/productInventory')
  await page.getByRole('button', { name: 'Add product' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.locator('.inv-grid .mp-file').setInputFiles(photo('lightbox.png', PNG_BLUE))
  await dialog.locator('.mp-item img').click()
  await expect(viewer).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(viewer).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'Add product' })).toBeVisible()
  await dialog.getByRole('button', { name: 'Discard draft' }).click()
  await dialog.getByRole('button', { name: 'Click again to discard' }).click()

  // Arabic (RTL)
  await page.context().addCookies([{ name: 'aiwarehouse_locale', value: 'ar', url: page.url() }])
  await page.goto('/admin/withdrawals')
  const thumb = page.locator('.wd-thumb img').first()
  if (await thumb.count()) {
    await thumb.click()
    await expect(page.getByRole('dialog', { name: 'عارض الصور' })).toBeVisible()
  }
})

test('a merchant missing from the list can be created from the variant SKU row', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/productInventory')
  await page.getByRole('button', { name: 'Add product' }).click()
  const dialog = page.getByRole('dialog')
  await fillProduct(page, `${productName} dealer`)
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

test('stock out withdraws from a stock row; a row withdrawn to 0 leaves Stock Out and Stock In', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/stock-out')
  await page.getByLabel('Search by name, brand, product code, barcode or number').fill(productName)
  await page.getByRole('button', { name: new RegExp(productName) }).click()
  // Black: +3 (Jumia), +7 (Amazon) and the opening +5, of which the -3 correction took 3 (oldest first).
  const blackRows = page.getByLabel('Stock records: أسود').locator('.si-stock')
  await expect(blackRows).toHaveCount(3)
  // The search also lists the matching stock rows as standalone results, without opening the product and variant.
  const found = page.getByRole('region', { name: 'Stock records matching the search' })
  await expect(found.locator('.sh-row').first()).toBeVisible()
  await expect(found.locator('.sh-row').filter({ hasText: 'Opening stock' }).first()).toBeVisible()
  // A variant's stock rows fold away and open again.
  const blackToggle = page.getByLabel('Stock records: أسود').getByRole('button', { name: /^Stock records \(3\)/ })
  await expect(blackToggle).toHaveAttribute('aria-expanded', 'true')
  await blackToggle.click()
  await expect(blackToggle).toHaveAttribute('aria-expanded', 'false')
  await expect(blackRows.first()).toBeHidden()
  await blackToggle.click()
  await expect(blackToggle).toHaveAttribute('aria-expanded', 'true')
  await expect(blackRows.first()).toBeVisible()
  const opening = blackRows.filter({ hasText: 'Opening stock' })
  await expect(opening.locator('.si-qty')).toContainText('2')
  await expect(opening).toContainText('of 5 received')
  // The variant itself has no Withdraw button: withdrawals come out of a stock row.
  await expect(page.locator('.so-batch').filter({ hasText: 'أسود' }).getByRole('button', { name: 'Withdraw' })).toHaveCount(0)

  await opening.getByRole('button', { name: 'Withdraw' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.locator('.so-row-summary')).toContainText('2 left')
  await expect(dialog.getByLabel(/^Quantity to withdraw/)).toHaveValue('2')
  const destination = `E2E Outlet ${stamp}`
  await dialog.locator('.entity-autocomplete input').fill(destination)
  await page.getByText(`"${destination}" not found. Add it as a new merchant`).click()
  await expect(dialog.locator('.entity-autocomplete input')).toHaveValue(destination)
  await dialog.getByRole('button', { name: 'Confirm' }).click()
  await expect(page.getByRole('status').filter({ hasText: destination })).toBeVisible()
  await expect(blackRows).toHaveCount(2) // the emptied row is gone
  await expect(blackRows.filter({ hasText: 'Opening stock' })).toHaveCount(0)

  // Part of a row: it stays, with what is left.
  const amazon = blackRows.filter({ hasText: 'Amazon Egypt' })
  await amazon.getByRole('button', { name: 'Withdraw' }).click()
  await dialog.locator('.entity-autocomplete input').fill(destination)
  await page.getByRole('option', { name: new RegExp(destination) }).first().click()
  await dialog.getByLabel(/^Quantity to withdraw/).fill('3')
  await dialog.getByRole('button', { name: 'Confirm' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(amazon.locator('.si-qty b')).toHaveText('4')
  await expect(amazon).toContainText('of 7 received')

  // Stock In no longer lists the emptied row either.
  await page.goto('/admin/stock-in')
  await page.getByLabel('Search by name, brand, product code, barcode or number').fill(productName)
  await page.getByRole('button', { name: new RegExp(productName) }).click()
  const inRows = page.getByLabel('Stock records: أسود').locator('.si-stock')
  await expect(inRows).toHaveCount(2)
  await expect(inRows.filter({ hasText: 'Opening stock' })).toHaveCount(0)
  await expect(inRows.filter({ hasText: 'Amazon Egypt' })).toContainText('4 left')

  await page.goto('/admin/withdrawals')
  const row = page.locator('.wd-row').filter({ hasText: destination }).first()
  await expect(page.locator('.wd-row').filter({ hasText: destination })).toHaveCount(2)
  await row.locator('.wd-color').click()
  const info = page.getByRole('dialog', { name: 'Withdrawal details' })
  await expect(info).toContainText(destination)
  await expect(info).toContainText('Product qty (before → after)')
  await info.getByRole('button', { name: 'Cancel' }).click()
  await expect(info).toHaveCount(0)
})

test('a variant with more than five stock rows pages them', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/stock-in')
  await page.getByLabel('Search by name, brand, product code, barcode or number').fill(productName)
  await page.getByRole('button', { name: new RegExp(productName) }).click()
  const white = page.locator('.si-variant').filter({ hasText: 'أبيض' })
  const whiteRows = page.getByLabel('Stock records: أبيض')
  for (let added = 1; added <= 5; added++) {
    await white.getByRole('button', { name: 'Add stock' }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByLabel(/^Quantity received/).fill(String(added))
    await dialog.getByRole('button', { name: 'Add stock' }).click()
    await expect(page.getByRole('dialog')).toHaveCount(0)
  }
  await expect(whiteRows.locator('.si-stocks-title strong')).toHaveText('Stock records (6)')
  await expect(whiteRows.locator('.si-stock')).toHaveCount(5)
  const pager = whiteRows.getByRole('navigation', { name: 'Stock records' })
  await expect(pager).toContainText('Page 1 of 2')
  await pager.getByRole('button', { name: 'Next page' }).click()
  await expect(whiteRows.locator('.si-stock')).toHaveCount(1)
  await expect(whiteRows.locator('.si-stock')).toContainText('Opening stock')
  // Arabic labels
  await page.context().addCookies([{ name: 'aiwarehouse_locale', value: 'ar', url: page.url() }])
  await page.reload()
  await page.getByRole('button', { name: new RegExp(productName) }).click()
  await expect(page.getByLabel('سجلات المخزون: أبيض').getByRole('navigation')).toContainText('صفحة')
})

test('the product status is chosen in Edit product', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/productInventory')
  await page.getByLabel(/^Search by name/).fill(productName)
  await page.getByRole('button', { name: `View product details ${productName}`, exact: true }).click()
  await page.getByRole('button', { name: 'Edit product' }).click()
  const editor = page.getByRole('dialog')
  const status = editor.getByRole('radiogroup', { name: 'Product status' })
  await expect(status.getByRole('radio', { name: 'In stock' })).toBeChecked() // it had units when it was created
  await status.getByText('Out of stock').click()
  await editor.getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  const row = page.locator('.catalog-status').first()
  await expect(row).toHaveText('Out of stock')
  // Arabic labels
  await page.context().addCookies([{ name: 'aiwarehouse_locale', value: 'ar', url: page.url() }])
  await page.reload()
  await expect(page.locator('.catalog-status').first()).toHaveText('خلصان')
})

test('moderators read Received from merchants but cannot add stock', async ({ page }) => {
  await signIn(page, MODERATOR)
  await page.goto('/admin/receivedFromMerchants')
  await expect(page.locator('.wd-card')).toBeVisible()
  await expect(page.locator('.admin-nav-link[href="/admin/stock-in"]')).toHaveCount(0)
})

test('two different products can be added one after the other', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/productInventory')
  for (const [suffix, color, arabic] of [['Mini', '#FF0000', 'أحمر'], ['Max', '#00FF00', 'أخضر']] as const) {
    await page.getByRole('button', { name: 'Add product' }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByLabel('Title (English) *').fill(`${productName} ${suffix}`)
    await dialog.getByLabel('Title (Arabic) *').fill(`${suffix} عربي`)
    await dialog.getByLabel('Description (Arabic) *').fill(`نسخة ${suffix}`)
    await dialog.getByLabel('Description (English) *').fill(`${suffix} edition.`) // no brand: it is optional
    await pickCategory(page, 'Phones')
    await dialog.locator('.inv-grid .mp-file').setInputFiles(photo(`${suffix}.png`))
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

test('the products page lists variants (one row each) and is view-only, even for an admin', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/products')
  await expect(page.getByRole('heading', { name: 'Products' })).toBeVisible()
  await page.getByLabel('Search by product, colour, SKU or barcode').fill(productName)
  const rows = page.locator('.wd-row').filter({ hasNotText: `${productName} M` }) // not the "Mini" / "Max" products added later
  await expect.poll(() => rows.count()).toBeGreaterThanOrEqual(2) // one row per variant (earlier tests add one), not one per stock row
  await expect(rows.filter({ hasText: 'أسود' })).toHaveCount(1)
  const black = rows.filter({ hasText: 'أسود' })
  await expect(black.locator('img')).toHaveCount(1) // the variant's avatar
  await expect(black).toContainText(productName)    // variant name
  await expect(black).toContainText(/EGP\s?[\d,]+\.\d{2}/) // variant price (earlier tests change it, see Stock in)
  await expect(black.locator('.wd-strong')).toHaveText(/^\d+$/) // variant quantity
  await expect(black.locator('time')).toBeVisible() // date added
  await expect(black).toContainText(ADMIN)          // who added it
  await black.click()
  await expect(page.getByRole('dialog')).toContainText('Barcode')
  await page.keyboard.press('Escape')
  for (const name of ['Add product', 'Edit product', 'Delete', 'Restock', 'Receive stock at merchant']) {
    await expect(page.getByRole('button', { name, exact: true })).toHaveCount(0)
  }
  // The search survives a refresh (auto-save of filters).
  await page.reload()
  await expect(page.getByLabel('Search by product, colour, SKU or barcode')).toHaveValue(productName)
})

test('Products and Add new product are two separate menu items', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/products')
  const nav = page.locator('.admin-nav')
  await expect(nav.getByRole('link', { name: 'Products', exact: true })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Add new product' })).toBeVisible()
  await page.goto('/admin/addInventory') // the old address still works
  await expect(page).toHaveURL(/\/admin\/productInventory$/)
})

test('only Admin and Dev see Add inventory', async ({ page }) => {
  test.skip(!MODERATOR || !NORMAL, 'Set E2E_MODERATOR_EMAIL and E2E_NORMAL_EMAIL')
  for (const email of [MODERATOR, NORMAL]) {
    await page.context().clearCookies()
    await signIn(page, email)
    await page.goto('/admin/products')
    await expect(page.getByRole('heading', { name: 'Products' })).toBeVisible()
    await expect(page.getByRole('link', { name: 'Add new product' })).toHaveCount(0)
    await page.goto('/admin/productInventory')
    await expect(page.getByText('Access restricted').first()).toBeVisible()
  }
})

test('both catalogue pages fit a 390px phone screen in Arabic (RTL)', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await signIn(page, ADMIN, 'ar')
  for (const path of ['/admin/products', '/admin/productInventory']) {
    await page.goto(path)
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
    await expect(page.locator(path === '/admin/products' ? '.wd-card' : '.product-list-card')).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)).toBe(false)
  }
  await page.getByRole('button', { name: 'ضيف منتج' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'ضيف نوع' }).click({ force: true })
  await expect(dialog.locator('.inv-alert')).toHaveText('كمّل بيانات المنتج الأول (الاسمين والفئة والوصفين والصورة) قبل ما تضيف نوع.')
  await expect(dialog.getByLabel('الفئة *')).toBeVisible()
  await expect(dialog.getByLabel('اسم المنتج بالإنجليزي *')).toBeFocused()
  await expect(dialog.getByLabel('اسم المنتج بالعربي *')).toHaveAttribute('dir', 'rtl')
  await expect(dialog.getByLabel('الماركة (اختياري)')).toBeVisible()
  await expect(dialog.locator('.inv-field.invalid .inv-error').first()).toHaveText('الخانة دي مطلوبة.')
  await dialog.getByRole('button', { name: 'ضيف المنتج' }).click()
  await expect(dialog.locator('.inv-alert')).toHaveText('كمّل الخانات اللي متعلّم عليها.')
  expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)).toBe(false)
})

test('photos (required) and videos (optional): many of each, a switcher, previews and a confirmed removal', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/productInventory')
  await page.getByRole('button', { name: 'Add product' }).click()
  const dialog = page.getByRole('dialog')
  const picker = dialog.locator('.inv-grid .mp').first()
  const confirm = page.getByRole('alertdialog')

  // Photos are open first and can be many.
  await picker.locator('.mp-file').setInputFiles([photo('one.png'), photo('two.png', PNG_BLUE)])
  await expect(picker.locator('.mp-item img')).toHaveCount(2)
  // The switcher: videos are optional, many, and play in place before anything is saved.
  await picker.getByRole('tab', { name: /Videos/ }).click()
  await expect(picker.locator('.mp-item')).toHaveCount(0)
  await picker.locator('.mp-file').setInputFiles([video('a.mp4'), video('b.webm', 'video/webm')])
  await expect(picker.locator('.mp-item video')).toHaveCount(2)
  await picker.getByRole('tab', { name: /Photos/ }).click()
  await expect(picker.locator('.mp-item img')).toHaveCount(2) // both kinds are kept

  // Removing asks first: Cancel and Escape keep the photo (and Escape leaves the form open); Remove drops it.
  await picker.locator('.mp-remove').first().click()
  await expect(confirm).toBeVisible()
  await confirm.getByRole('button', { name: 'Cancel' }).click()
  await expect(confirm).toHaveCount(0)
  await expect(picker.locator('.mp-item img')).toHaveCount(2)
  await picker.locator('.mp-remove').first().click()
  await page.keyboard.press('Escape')
  await expect(confirm).toHaveCount(0)
  await expect(dialog).toBeVisible()
  await expect(picker.locator('.mp-item img')).toHaveCount(2)
  await picker.locator('.mp-remove').first().click()
  await confirm.getByRole('button', { name: 'Remove file' }).click()
  await expect(picker.locator('.mp-item img')).toHaveCount(1)

  await dialog.getByRole('button', { name: 'Discard draft' }).click()
  await dialog.getByRole('button', { name: 'Click again to discard' }).click()
})
