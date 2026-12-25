/**
 * Live end-to-end checks for the read-only Products page, the Add inventory page and auto-save.
 *
 * Live tests (see helpers/live.ts for the accounts and environment variables). Merchants named "Jumia",
 * "Amazon Egypt" and "Cairo Dealer" must exist as active dealers (the SKU picker lists dealers only).
 */
import { expect, test, type Page } from '@playwright/test'
import { LIVE, searchFor, signIn, skipUnlessLive } from './helpers/live'

/** A variant's descriptions are folded: open them (once) to read or type them. */
async function openDescriptions(page: Page) {
  const fold = page.getByRole('dialog').getByRole('button', { name: /^Descriptions \(Arabic and English\)/ })
  if (await fold.getAttribute('aria-expanded') === 'false') await fold.click()
}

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
  await dialog.getByLabel('Description (English) *').fill(description) // no photo: the product's is its first variant's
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
  await openDescriptions(page)
  await dialog.getByLabel('Description (English) *').fill(v.description) // the Arabic one is copied from the product
  await dialog.locator('.inv-variant .mp-file').setInputFiles(v.photo)
}

test('admin adds a product with two variants; the draft (photos included) survives a refresh', async ({ page }) => {
  test.setTimeout(120_000) // a long walk through the whole form
  await signIn(page, ADMIN)
  await page.goto('/admin/productInventory')
  await expect(page.getByRole('heading', { name: 'Product inventory' })).toBeVisible()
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
  await expect(dialog.locator('.inv-field.invalid, .mp.invalid')).toHaveCount(5) // two titles, category, two descriptions (the brand is optional)
  // The product has no photos or videos of its own: its photo is the first photo of its first variant.
  await expect(dialog.locator('.inv-grid .mp')).toHaveCount(0)
  await expect(dialog.getByText('The product’s photo is the first photo of its first variant.')).toBeVisible()
  await expect(dialog.locator('.inv-category .inv-error')).toHaveText('Choose the product’s category.')
  await expect(dialog.locator('.inv-field.invalid .inv-error').first()).toHaveText('This field is required.')

  // "Add variant" is locked until the product is complete.
  await expect(dialog.getByRole('button', { name: 'Add variant' })).toHaveAttribute('aria-disabled', 'true')
  await dialog.getByRole('button', { name: 'Add variant' }).click({ force: true })
  await expect(dialog.locator('.inv-alert')).toHaveText('Complete the product first (both titles, the category and both descriptions), then add a variant.')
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
  await expect(dialog.locator('.inv-field.invalid')).toHaveCount(0)
  await dialog.getByRole('button', { name: 'Add product' }).click()
  await expect(dialog.locator('.inv-alert')).toHaveText('Add at least one variant.')
  await expect(dialog.getByRole('button', { name: 'Add variant' })).toBeFocused()
  await expect(dialog.getByRole('button', { name: 'Add variant' })).toHaveAttribute('aria-disabled', 'false')

  await dialog.getByRole('button', { name: 'Add variant' }).click()
  // A new variant starts with the product's descriptions, folded (the header says so) until opened.
  await expect(dialog.getByRole('button', { name: /^Descriptions \(Arabic and English\)/ })).toContainText('Same as the product’s description')
  await openDescriptions(page)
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
  await expect(dialog.getByText('How many pieces one unit holds. Leave it empty for a single piece.')).toBeVisible()
  await dialog.getByLabel('Set of (optional)').fill('6') // optional: a box of 6

  // "Add variant" keeps the first (complete) variant as a draft chip with its photo thumbnail.
  await dialog.getByRole('button', { name: 'Add variant' }).click()
  await expect(dialog.getByRole('tab', { name: 'Variant 1' }).locator('img')).toBeVisible()
  // The new variant starts as a copy of the previous one, except for its colour and merchants (SKUs).
  await expect(dialog.getByLabel(/^Price/)).toHaveValue('1499.50')
  await expect(dialog.getByLabel('Quantity *')).toHaveValue('5')
  await expect(dialog.getByLabel('Set of (optional)')).toHaveValue('6')
  await dialog.getByLabel('Set of (optional)').fill('') // this one is a single piece
  await expect(dialog.getByRole('button', { name: /^Descriptions \(Arabic and English\)/ })).toHaveAttribute('aria-expanded', 'false') // folded
  await openDescriptions(page)
  await expect(dialog.getByLabel('Description (English) *')).toHaveValue('128 GB')
  await expect(dialog.getByLabel('SKU *')).toHaveValue('')
  await expect(dialog.locator('.inv-color-copy input')).toHaveValue('')
  await fillVariant(page, {
    skus: [[`CD-${stamp}-WHT`, 'Cairo Dealer']],
    price: '1599', quantity: '3', color: '#FFFFFF', arabic: 'أبيض', description: '256 GB', photo: photo('white.png', PNG_BLUE),
  })

  // A new variant is deleted from its tab's small delete icon, after a confirm; the open tab stays open.
  await dialog.getByRole('button', { name: 'Add variant' }).click()
  await expect(dialog.getByRole('tab', { name: 'Variant 3' })).toHaveAttribute('aria-selected', 'true')
  await dialog.getByRole('tab', { name: 'Variant 1' }).click()
  await dialog.getByRole('button', { name: 'Remove variant 3' }).click()
  const ask = page.getByRole('alertdialog', { name: 'Remove variant 3' })
  await expect(ask).toContainText('Everything you entered in it will be lost.')
  await ask.getByRole('button', { name: 'Cancel' }).click() // kept
  await expect(dialog.getByRole('tab', { name: 'Variant 3' })).toBeVisible()
  await dialog.getByRole('button', { name: 'Remove variant 3' }).click()
  await page.getByRole('alertdialog').getByRole('button', { name: 'Remove variant' }).click()
  await expect(dialog.getByRole('tab', { name: 'Variant 3' })).toHaveCount(0)
  await expect(dialog.getByRole('tab', { name: 'Variant 1' })).toHaveAttribute('aria-selected', 'true')
  await expect(dialog.getByRole('tab', { name: 'Variant 2' })).toBeVisible()

  // An incomplete variant on another tab keeps "Add variant" locked: its tab is marked, and the lock says which
  // variant and what it still needs; pressing it opens that variant.
  await dialog.getByRole('tab', { name: 'Variant 2' }).click()
  await dialog.getByLabel('Quantity *').fill('')
  await dialog.getByRole('tab', { name: 'Product' }).click()
  await expect(dialog.getByRole('tab', { name: 'Variant 2' }).locator('.inv-chip-alert')).toBeVisible()
  await expect(dialog.getByRole('tab', { name: 'Variant 1' }).locator('.inv-chip-alert')).toHaveCount(0)
  const locked = dialog.getByRole('button', { name: 'Add variant' })
  await expect(locked).toHaveAttribute('title', 'Variant 2 still needs: Quantity. Complete it before adding another one.')
  await locked.click({ force: true })
  await expect(dialog.getByRole('tab', { name: 'Variant 2' })).toHaveAttribute('aria-selected', 'true')
  await expect(dialog.getByRole('alert').filter({ hasText: 'Variant 2 still needs: Quantity.' })).toBeVisible()
  await dialog.getByLabel('Quantity *').fill('3')
  await expect(locked).toHaveAttribute('aria-disabled', 'false')

  // Typing the product's Arabic description copies it to the variants still showing it, as it is typed; the
  // variants' own English descriptions stay, and are not copied back to the product.
  await dialog.getByRole('tab', { name: 'Product' }).click()
  await dialog.getByLabel('Description (Arabic) *').pressSequentially(' جديد')
  await expect(dialog.getByLabel('Description (English) *')).toHaveValue('Flagship phone')
  await dialog.getByRole('tab', { name: 'Variant 1' }).click()
  await openDescriptions(page)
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
  await expect(page.locator('#variants-panel h2')).toHaveText(productName)
  const details = page.locator('.record')
  await expect(details.locator('.variant.columns')).toHaveCount(2)
  await expect(details).toContainText(`E2E-${stamp}-BLK`)
  await details.locator('.variant.columns').first().click()
  await expect(details).toContainText('Amazon Egypt')
  await details.locator('.back-variants').click()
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
  await existing.getByRole('tab', { name: 'Variant 1' }).click()
  await expect(existing.getByLabel('Set of (optional)')).toHaveValue('6') // saved with the variant
  await existing.getByRole('tab', { name: 'Variant 2' }).click()
  await expect(existing.getByLabel('Set of (optional)')).toHaveValue('')
  await existing.getByRole('button', { name: 'Close' }).click()
})

test('stock in adds stock to a variant and Received from merchants logs every stock-in', async ({ page }) => {
  test.setTimeout(90_000) // stock-ins, then two edits of the product
  await signIn(page, ADMIN)
  const search = 'Search by product, SKU, merchant or colour'
  const rows = page.locator('.wd-row')

  // Creating the product logged each variant's opening stock, from its first merchant.
  await page.goto('/admin/receivedFromMerchants')
  await searchFor(page.getByLabel(search), productName)
  await expect(rows).toHaveCount(2)
  const openingBlack = rows.filter({ hasText: `E2E-${stamp}-BLK` })
  await expect(openingBlack).toContainText('Opening stock')
  await expect(openingBlack).toContainText('Jumia')
  await expect(openingBlack.locator('.wd-strong')).toHaveText('+5')
  await expect(openingBlack).toContainText(`Added by: ${ADMIN}`)
  await expect(rows.filter({ hasText: `CD-${stamp}-WHT` })).toContainText('Cairo Dealer')

  // Stock In: variants are read-only and have no Add stock button; a click on one opens its stocks pop-up, where stock is
  // added. Add stock keeps the colour, defaults price and quantity to the variant's.
  await page.goto('/admin/stock-in')
  await searchFor(page.getByLabel('Search by name, brand, product code, barcode or number'), productName)
  const productRow = page.locator('.so-product-row').filter({ hasText: productName })
  await productRow.click()
  await expect(page.locator('.so-product.open')).toHaveCount(1) // the open product is lifted (shadow and outline)
  const black = page.locator('.si-variant').filter({ hasText: 'أسود' })
  await expect(black).toContainText(`AMZ-${stamp}-BLK`)
  await expect(black.locator('input, select, textarea, button')).toHaveCount(0)
  await black.locator('.so-color').click()
  const stocks = page.locator('.vs-modal')
  await stocks.getByRole('button', { name: 'Add stock' }).click()
  const dialog = page.getByRole('dialog', { name: 'Add stock to variant' })
  await expect(dialog).toBeVisible()
  await expect(dialog).toContainText("Same colour as the variant; it can't be changed")
  await expect(dialog.getByLabel(/^Quantity received/)).toHaveValue('5')
  await expect(dialog.getByLabel(/^Unit price/)).toHaveValue('1499.50')
  const merchant = dialog.getByLabel(/^Received from merchant/)
  await expect(merchant.locator('option:not([disabled])')).toHaveText([`Jumia · E2E-${stamp}-BLK`, `Amazon Egypt · AMZ-${stamp}-BLK`])
  await merchant.selectOption({ label: `Amazon Egypt · AMZ-${stamp}-BLK` })
  await dialog.getByLabel(/^Quantity received/).fill('7')
  await dialog.getByLabel(/^Unit price/).fill('1450')
  await dialog.getByRole('button', { name: 'Add stock' }).click()
  await expect(dialog).toHaveCount(0)
  await expect(page.getByRole('status').filter({ hasText: /Added 7 units to .+ from Amazon Egypt\./ })).toBeVisible()
  await expect(black.locator('.so-strong')).toHaveText('12')
  await expect(black).toContainText('1,450.00') // a variant's price is the unit price of its newest stock row (DESIGN.md)

  // Every Add stock is its own stock: a tab per stock in the pop-up, newest first, the new one chosen.
  const tabs = stocks.getByRole('tab')
  const panel = stocks.getByRole('tabpanel')
  await expect(stocks.getByRole('heading', { level: 2 })).toHaveText('أسود')
  await expect(tabs).toHaveCount(2)
  await expect(tabs.nth(0)).toHaveAttribute('aria-selected', 'true')
  await expect(panel).toContainText('Stock in')
  await expect(panel).toContainText('Amazon Egypt')
  await expect(panel).toContainText(`AMZ-${stamp}-BLK`)
  await expect(panel).toContainText('EGP 1,450.00')
  await expect(panel).toContainText(ADMIN) // who added it
  await tabs.nth(1).click()
  await expect(tabs.nth(1)).toHaveAttribute('aria-selected', 'true')
  await expect(panel).toContainText('Opening stock')
  await expect(panel).toContainText('Jumia')
  // Arrow keys move between the tabs.
  await page.keyboard.press('ArrowLeft')
  await expect(tabs.nth(0)).toHaveAttribute('aria-selected', 'true')
  await expect(tabs.nth(0)).toBeFocused()
  // The variant's own details fold under "Variant details".
  const details = stocks.getByRole('button', { name: /^Variant details/ })
  await expect(details).toHaveAttribute('aria-expanded', 'false')
  await details.click()
  await expect(stocks.locator('.vs-chips').first()).toContainText(`E2E-${stamp}-BLK`)

  // Add stock from the pop-up: the form opens on top of it; then the new stock is the first tab, chosen.
  await stocks.getByRole('button', { name: 'Add stock' }).click()
  const form = dialog
  await form.getByLabel(/^Received from merchant/).selectOption({ label: `Jumia · E2E-${stamp}-BLK` })
  await form.getByLabel(/^Quantity received/).fill('3')
  await form.getByRole('button', { name: 'Add stock' }).click()
  await expect(form).toHaveCount(0)
  await expect(tabs).toHaveCount(3)
  await expect(tabs.nth(0)).toHaveAttribute('aria-selected', 'true')
  await expect(panel).toContainText('Jumia')
  await expect(panel).toContainText('Stock in')
  await expect(stocks.locator('.vs-summary')).toContainText('15') // the variant's quantity follows
  await page.keyboard.press('Escape')
  await expect(stocks).toHaveCount(0)
  await expect(black.locator('.so-strong')).toHaveText('15')

  // A quantity correction made on Add inventory is logged too (signed).
  await page.goto('/admin/productInventory')
  await searchFor(page.getByLabel(/^Search by name/), productName)
  await page.getByRole('button', { name: `View product details ${productName}`, exact: true }).click()
  await page.getByRole('button', { name: 'Edit product' }).click()
  const editor = page.getByRole('dialog')
  await editor.getByRole('tab', { name: 'Variant 1' }).click()
  await expect(editor.getByLabel('Quantity *')).toHaveValue('15')
  await editor.getByLabel('Quantity *').fill('12')
  await editor.getByLabel('Set of (optional)').fill('0') // not a positive number
  await editor.getByRole('button', { name: 'Save changes' }).click()
  await expect(editor.getByText('Enter a whole number above zero, or leave it empty.')).toBeVisible()
  await editor.getByLabel('Set of (optional)').fill('12')
  // ...and a variant added while editing gets its own opening stock-in.
  await editor.getByRole('button', { name: 'Add variant' }).click()
  await fillVariant(page, {
    skus: [[`NOON-${stamp}-BLU`, 'Amazon Egypt'], [`CD-${stamp}-BLU`, 'Cairo Dealer']],
    price: '1799', quantity: '4', color: '#0000FF', arabic: 'أزرق', description: '512 GB', photo: photo('blue.png', PNG_BLUE),
  })
  await editor.getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('status').filter({ hasText: `${productName} was updated.` })).toBeVisible() // saved in the background
  await page.getByRole('button', { name: 'Edit product' }).click()
  await page.getByRole('dialog').getByRole('tab', { name: 'Variant 1' }).click()
  await expect(page.getByRole('dialog').getByLabel('Set of (optional)')).toHaveValue('12') // changed on Edit
  await page.getByRole('dialog').getByLabel('Set of (optional)').fill('') // and cleared
  await page.getByRole('dialog').getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await page.getByRole('button', { name: 'Edit product' }).click()
  await page.getByRole('dialog').getByRole('tab', { name: 'Variant 1' }).click()
  await expect(page.getByRole('dialog').getByLabel('Set of (optional)')).toHaveValue('')
  await page.getByRole('dialog').getByRole('button', { name: 'Close' }).click()

  await page.goto('/admin/receivedFromMerchants')
  await searchFor(page.getByLabel(search), productName)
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
  await searchFor(page.getByLabel('Search by name, brand, product code, barcode or number'), productName)
  const row = page.locator('.so-product-row').filter({ hasText: productName })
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
  await fillProduct(page, `Lightbox ${stamp}`)
  await dialog.getByRole('button', { name: 'Add variant' }).click()
  await dialog.locator('.inv-variant .mp-file').setInputFiles(photo('lightbox.png', PNG_BLUE))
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

test('the field groups fold; a variant asks for an FN SKU only when one of its merchants is Amazon', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/productInventory')
  await page.getByRole('button', { name: 'Add product' }).click()
  const dialog = page.getByRole('dialog')
  await fillProduct(page, `${productName} folds`)
  // Product: [titles, brand, category] fold into one line that says what they hold.
  const details = dialog.getByRole('button', { name: /^Product basics/ })
  await expect(details).toHaveAttribute('aria-expanded', 'true')
  await details.click()
  await expect(details).toHaveAttribute('aria-expanded', 'false')
  await expect(dialog.getByLabel('Title (English) *')).toHaveCount(0)
  await expect(details).toContainText(`${productName} folds · Phones`)
  await details.click()
  await expect(dialog.getByLabel('Title (English) *')).toHaveValue(`${productName} folds`)
  const descriptions = dialog.getByRole('button', { name: /^Descriptions \(Arabic and English\)/ })
  await descriptions.click()
  await expect(dialog.getByLabel('Description (English) *')).toHaveCount(0)
  await descriptions.click()

  // Variant: no FN SKU until one of its merchants is Amazon.
  await dialog.getByRole('button', { name: 'Add variant' }).click()
  await expect(dialog.getByLabel(/^FN SKU/)).toHaveCount(0)
  await addSku(page, `FNJ-${stamp}`, 'Jumia')
  await expect(dialog.getByLabel(/^FN SKU/)).toHaveCount(0)
  await dialog.getByRole('button', { name: 'Add another SKU' }).click()
  await addSku(page, `FNA-${stamp}`, 'Amazon Egypt')
  await expect(dialog.getByLabel(/^FN SKU/)).toBeVisible()
  // [price, quantity, set of] and [colour, style, size] fold; a group with a mistake opens by itself.
  const pricing = dialog.getByRole('button', { name: /^Price and quantity/ })
  const look = dialog.getByRole('button', { name: /^Colour, style and size/ })
  await dialog.getByLabel('Quantity *').fill('3')
  await pricing.click()
  await look.click()
  await expect(dialog.getByLabel('Quantity *')).toHaveCount(0)
  await expect(dialog.getByLabel('Style (optional)')).toHaveCount(0)
  await expect(pricing).toContainText('3 units')
  await page.screenshot({ path: test.info().outputPath('folds-en.png') })
  await dialog.getByRole('button', { name: 'Add product', exact: true }).click() // no price yet
  await expect(pricing).toHaveAttribute('aria-expanded', 'true')
  await expect(dialog.getByLabel(/^Price/)).toBeVisible()
  await dialog.getByRole('button', { name: 'Discard draft' }).click()
  await dialog.getByRole('button', { name: 'Click again to discard' }).click()
})

test('each description of the product has its own bullets: ✓ keeps one in its place, the pen opens it again', async ({ page }) => {
  test.setTimeout(60_000) // an add, a refresh and an edit, each saved
  const name = `E2E Bullets ${stamp}`
  await signIn(page, ADMIN)
  await page.goto('/admin/productInventory')
  await page.getByRole('button', { name: 'Add product' }).click()
  const dialog = page.getByRole('dialog')
  await fillProduct(page, name)
  const list = (language: string) => dialog.getByRole('list', { name: `Bullets: Description (${language})` })
  const add = (language: string) => dialog.getByRole('button', { name: `Add a bullet: Description (${language})` })
  const input = (number: number, language: string) => dialog.getByRole('textbox', { name: `Bullet ${number}: Description (${language})` })
  const ok = dialog.getByRole('button', { name: 'Save bullet' })
  await expect(dialog.getByRole('list', { name: /^Bullets/ })).toHaveCount(0) // optional: just the two small buttons

  // The button opens a rounded input; ✓ waits for a text, then the bullet is read-only in its place in the <ol>.
  await add('English').click()
  await expect(input(1, 'English')).toBeFocused()
  await expect(ok).toBeDisabled()
  await input(1, 'English').fill('Heat resistant glass that goes from the freezer to the oven, and is easy to clean')
  await ok.click()
  await expect(dialog.locator('ol[lang="en"][dir="ltr"] > li')).toHaveText(['Heat resistant glass that goes from the freezer to the oven, and is easy to clean'])
  await expect(list('English').getByRole('textbox')).toHaveCount(0)
  await expect(add('English')).toBeFocused() // ready for the next one
  // Enter is ✓ too, and "Add a bullet" confirms the one still open.
  await add('English').press('Enter')
  await input(2, 'English').fill('Tight lid')
  await input(2, 'English').press('Enter')
  await add('English').click()
  await input(3, 'English').fill('  One   litre ')
  await add('English').click()
  await expect(list('English').getByRole('listitem').locator('.text')).toHaveText([/^Heat/, 'Tight lid', 'One litre'])
  // Escape leaves the empty input, not the window.
  await input(4, 'English').press('Escape')
  await expect(list('English').getByRole('listitem')).toHaveCount(3)
  await expect(dialog).toBeVisible()
  // Two short bullets share a row; a long one has the whole row.
  const rows = () => list('English').getByRole('listitem').evaluateAll(items => items.map(item => Math.round(item.getBoundingClientRect().top)))
  const [long, second, third] = await rows()
  expect(second).toBeGreaterThan(long!)
  expect(third).toBe(second)

  // The Arabic bullets are under the Arabic description, the English ones under the English description.
  await add('Arabic').click()
  await input(1, 'Arabic').fill('غطا محكم')
  await ok.click()
  await expect(dialog.locator('ol[lang="ar"][dir="rtl"] > li')).toHaveText(['غطا محكم'])
  for (const language of ['Arabic', 'English']) {
    const [description, bullets] = await Promise.all([dialog.getByLabel(`Description (${language}) *`).boundingBox(), list(language).boundingBox()])
    expect(bullets!.y).toBeGreaterThan(description!.y + description!.height)
    expect([bullets!.x, bullets!.width]).toEqual([description!.x, description!.width])
  }

  // The pen opens the same bullet in its place: Escape gives the old text back, ✓ takes the new one.
  await dialog.getByRole('button', { name: 'Edit bullet 2' }).click()
  await expect(input(2, 'English')).toHaveValue('Tight lid')
  await input(2, 'English').fill('Nothing')
  await input(2, 'English').press('Escape')
  await dialog.getByRole('button', { name: 'Edit bullet 2' }).click()
  await input(2, 'English').fill('Tight lid with four locks')
  await ok.click()
  await expect(list('English').getByRole('listitem').locator('.text')).toHaveText([/^Heat/, 'Tight lid with four locks', 'One litre'])

  // A refresh loses nothing, not even a bullet still being typed; saving keeps it too.
  await add('Arabic').click()
  await input(2, 'Arabic').fill('لتر واحد')
  await page.waitForTimeout(700)
  await page.reload()
  await expect(input(2, 'Arabic')).toHaveValue('لتر واحد')
  await expect(list('English').getByRole('listitem')).toHaveCount(3)
  await dialog.getByRole('button', { name: 'Add variant' }).click()
  await fillVariant(page, { skus: [[`BUL-${stamp}`, 'Jumia']], price: '90', quantity: '2', color: '#FFFFFF', arabic: 'أبيض', description: 'Clear', photo: photo('glass.png') })
  await expect(dialog.getByRole('button', { name: /^Add a bullet/ })).toHaveCount(0) // the product's descriptions only
  const response = page.waitForResponse(r => r.url().endsWith('/products/inventory') && r.request().method() === 'POST')
  await dialog.getByRole('button', { name: 'Add product' }).click()
  const saved = (await (await response).json()).product
  expect(saved.bullets_ar).toEqual(['غطا محكم', 'لتر واحد'])
  expect(saved.bullets_en).toEqual(['Heat resistant glass that goes from the freezer to the oven, and is easy to clean', 'Tight lid with four locks', 'One litre'])

  // The product's details show each list after its description.
  await expect(page.locator('#variants-panel h2')).toHaveText(name)
  await page.getByRole('button', { name: 'Product details' }).click()
  const details = page.locator('.product-details')
  await expect(details.locator('[lang="ar"] p + ol > li')).toHaveText(['غطا محكم', 'لتر واحد'])
  await expect(details.locator('[lang="en"] p + ol > li')).toHaveText([/^Heat/, 'Tight lid with four locks', 'One litre'])

  // Edit product: they are there, one is removed, and only that changes.
  await page.getByRole('button', { name: 'Edit product' }).click()
  await expect(list('Arabic').getByRole('listitem').locator('.text')).toHaveText(['غطا محكم', 'لتر واحد'])
  await list('English').getByRole('button', { name: 'Remove bullet 1' }).click()
  await dialog.getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByRole('status').filter({ hasText: `${name} was updated.` })).toBeVisible({ timeout: 15_000 })
  await expect(details.locator('[lang="en"] li')).toHaveText(['Tight lid with four locks', 'One litre']) // still on its details
  await expect(details.locator('[lang="ar"] li')).toHaveText(['غطا محكم', 'لتر واحد'])
})

for (const locale of ['ar', 'en'] as const) {
  test(`the window and the bullets fit every screen (${locale})`, async ({ page }) => {
    test.setTimeout(60_000)
    const words = locale === 'ar'
      ? { product: 'ضيف منتج', add: 'اضف نقطة', type: 'اكتب النقطة', ok: 'احفظ النقطة', discard: ['امسح المسودة', 'دوس تاني عشان تمسح'] }
      : { product: 'Add product', add: 'Add a bullet', type: 'Write the bullet', ok: 'Save bullet', discard: ['Discard draft', 'Click again to discard'] }
    await signIn(page, ADMIN, locale)
    await page.goto('/admin/productInventory')
    await page.getByRole('button', { name: words.product, exact: true }).click()
    const dialog = page.getByRole('dialog')
    const texts = [
      ['غطا محكم', 'سعة لتر', 'مناسبة للميكروويف والفريزر وغسالة الأطباق وبتتكوم فوق بعضها عشان توفر مكان في الدولاب'],
      ['Tight lid', 'One litre', `Safe in the microwave and the freezer ${'x'.repeat(90)}`],
    ]
    for (const [index, bullets] of texts.entries()) {
      const box = dialog.locator('.bullets').nth(index)
      for (const bullet of bullets) {
        await box.getByText(words.add, { exact: true }).click()
        await box.getByPlaceholder(words.type).fill(bullet)
        await box.getByRole('button', { name: words.ok }).click()
      }
    }
    await dialog.locator('.bullets').last().locator('.edit').last().click() // a long text in its input
    for (const width of [1908, 1200, 820, 601, 390, 320]) {
      await page.setViewportSize({ width, height: 900 })
      const problems = await dialog.evaluate(element => {
        const box = (item: Element) => item.getBoundingClientRect()
        const cut = [...element.querySelectorAll('.inv-tab, .inv-body, .bullets, .bullets li, .bullets .text')]
          .filter(item => item.scrollWidth > item.clientWidth + 1).map(item => item.className)
        const input = element.querySelector('.bullets textarea')!
        const outside = [...element.querySelectorAll('.bullets li')].filter(item => [...item.children].some(child =>
          box(child).left < box(item).left || box(child).right > box(item).right || box(child).bottom > box(item).bottom)).length
        const [arabic, english] = [...element.querySelectorAll('.bullets')].map(box)
        return { cut, hiddenText: input.scrollHeight > input.clientHeight + 1, outside, stacked: english!.top >= arabic!.bottom }
      })
      expect(problems, `at ${width}px`).toEqual({ cut: [], hiddenText: false, outside: 0, stacked: width <= 600 })
    }
    for (const name of words.discard) await dialog.getByRole('button', { name }).click()
    await expect(dialog.locator('.bullets li')).toHaveCount(0)
  })
}

test('stock out withdraws from a stock row; a row withdrawn to 0 leaves Stock Out and Stock In', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/stock-out')
  await searchFor(page.getByLabel('Search by name, brand, product code, barcode or number'), productName)
  await page.locator('.so-product-row').filter({ hasText: productName }).click()
  // Black: the opening +5 (the -3 correction took 3 of it), +7 (Amazon) and +3 (Jumia).
  const black = page.locator('.so-batch').filter({ hasText: 'أسود' })
  // The search also lists the matching stock rows as standalone results, without opening the product and variant.
  const found = page.getByRole('region', { name: 'Stock records matching the search' })
  await expect(found.locator('.sh-row').first()).toBeVisible()
  await expect(found.locator('.sh-row').filter({ hasText: 'Opening stock' }).first()).toBeVisible()
  await expect(found.getByRole('button', { name: 'Withdraw' })).toHaveCount(0)
  // A found stock opens its variant's pop-up on that very stock.
  const foundStock = found.locator('.sh-row').filter({ hasText: 'Amazon Egypt' }).filter({ hasText: 'أسود' }).first()
  await foundStock.click()
  await expect(page.locator('.vs-modal').getByRole('tabpanel')).toContainText('Amazon Egypt')
  await expect(page.locator('.vs-modal').getByRole('tab').nth(1)).toHaveAttribute('aria-selected', 'true') // oldest first: the opening stock, then this one
  await expect(page.locator('.vs-modal')).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(page.locator('.vs-modal')).toHaveCount(0)
  // The variant itself has no Withdraw button: withdrawals come out of one of its stocks, in its pop-up.
  await expect(black.getByRole('button')).toHaveCount(0)
  await expect(page.locator('.si-stocks')).toHaveCount(0) // stocks are no longer listed under the variant

  // A click on the variant opens its stocks: a tab per stock, oldest first (the order they are used up).
  await black.locator('.so-color').click()
  const stocks = page.locator('.vs-modal')
  await expect(stocks).toBeFocused() // focus moves into the pop-up
  const tabs = stocks.getByRole('tab')
  const panel = stocks.getByRole('tabpanel')
  await expect(tabs).toHaveCount(3)
  await expect(tabs.nth(0)).toHaveAttribute('aria-selected', 'true')
  await expect(panel).toContainText('Opening stock')
  await expect(tabs.nth(0).locator('b')).toHaveText('2')
  await expect(panel.locator('.vs-left')).toHaveText('2')

  await panel.getByRole('button', { name: 'Withdraw from this stock' }).click()
  const dialog = page.getByRole('dialog', { name: 'Withdraw variant' })
  await expect(dialog.locator('.so-row-summary')).toContainText('2 left')
  await expect(dialog.getByLabel(/^Quantity to withdraw/)).toHaveValue('2')
  const destination = `E2E Outlet ${stamp}`
  await dialog.locator('.entity-autocomplete input').fill(destination)
  await page.getByText(`"${destination}" not found. Add it as a new merchant`).click()
  await expect(dialog.locator('.entity-autocomplete input')).toHaveValue(destination)
  await dialog.getByRole('button', { name: 'Confirm' }).click()
  await expect(page.getByRole('status').filter({ hasText: destination })).toBeVisible()
  await expect(dialog).toHaveCount(0)
  await expect(tabs).toHaveCount(2) // the emptied stock is gone
  await expect(tabs.nth(0)).toHaveAttribute('aria-selected', 'true')
  await expect(panel).not.toContainText('Opening stock')

  // Part of a stock: it stays, with what is left.
  await expect(panel).toContainText('Amazon Egypt')
  await panel.getByRole('button', { name: 'Withdraw from this stock' }).click()
  await dialog.locator('.entity-autocomplete input').fill(destination)
  await page.getByRole('option', { name: new RegExp(destination) }).first().click()
  await dialog.getByLabel(/^Quantity to withdraw/).fill('3')
  await dialog.getByRole('button', { name: 'Confirm' }).click()
  await expect(dialog).toHaveCount(0)
  await expect(panel.locator('.vs-left')).toHaveText('4')
  await expect(tabs.nth(0).locator('b')).toHaveText('4')
  await page.keyboard.press('Escape')
  await expect(stocks).toHaveCount(0)
  await expect(black).toBeFocused() // focus goes back to the variant row

  // Stock In no longer lists the emptied stock either (newest first: Jumia, then Amazon).
  await page.goto('/admin/stock-in')
  await searchFor(page.getByLabel('Search by name, brand, product code, barcode or number'), productName)
  await page.locator('.so-product-row').filter({ hasText: productName }).click()
  await page.locator('.si-variant').filter({ hasText: 'أسود' }).locator('.so-color').click()
  await expect(tabs).toHaveCount(2)
  await expect(panel).toContainText('Jumia')
  await tabs.nth(1).click()
  await expect(panel).toContainText('Amazon Egypt')
  await expect(panel.locator('.vs-left')).toHaveText('4')
  await expect(panel).not.toContainText('Opening stock')
  await page.keyboard.press('Escape')

  await page.goto('/admin/withdrawals')
  const row = page.locator('.wd-row').filter({ hasText: destination }).first()
  await expect(page.locator('.wd-row').filter({ hasText: destination })).toHaveCount(2)
  await page.locator('.suggest input').fill(productName)
  await expect(page.locator('.suggest [role="option"]')).toHaveCount(1) // the product once, though it has several withdrawals
  await page.locator('.suggest [role="option"]').click()
  await expect(page.locator('.suggest input')).toHaveValue(productName)
  await row.locator('.wd-color').click()
  const info = page.getByRole('dialog', { name: 'Withdrawal details' })
  await expect(info).toContainText(destination)
  await expect(info).toContainText('Product qty (before → after)')
  await info.getByRole('button', { name: 'Close' }).click()
  await expect(info).toHaveCount(0)
})

test('every stock of a variant gets its own tab, however many there are', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/stock-in')
  await searchFor(page.getByLabel('Search by name, brand, product code, barcode or number'), productName)
  await page.locator('.so-product-row').filter({ hasText: productName }).click()
  const white = page.locator('.si-variant').filter({ hasText: 'أبيض' })
  await white.locator('.so-color').click()
  const stocks = page.locator('.vs-modal')
  const tabs = stocks.getByRole('tab')
  const dialog = page.getByRole('dialog', { name: 'Add stock to variant' })
  for (let added = 1; added <= 5; added++) {
    await stocks.getByRole('button', { name: 'Add stock' }).click()
    await dialog.getByLabel(/^Quantity received/).fill(String(added))
    await dialog.getByRole('button', { name: 'Add stock' }).click()
    await expect(dialog).toHaveCount(0)
    await expect(tabs).toHaveCount(added + 1)
  }
  await expect(stocks.getByRole('heading', { name: /^Stock records/ })).toContainText('(6)')
  await expect(tabs).toHaveCount(6)
  await expect(stocks.getByRole('tabpanel')).toContainText('Stock in')
  // End: the last tab, the oldest stock.
  await tabs.first().focus()
  await page.keyboard.press('End')
  await expect(tabs.last()).toHaveAttribute('aria-selected', 'true')
  await expect(stocks.getByRole('tabpanel')).toContainText('Opening stock')
  await page.screenshot({ path: test.info().outputPath('stocks-popup-en.png') })
  // Arabic (RTL): ArrowLeft moves to the next tab.
  await page.context().addCookies([{ name: 'aiwarehouse_locale', value: 'ar', url: page.url() }])
  await page.reload()
  await page.locator('.so-product-row').filter({ hasText: productName }).click()
  await page.locator('.si-variant').filter({ hasText: 'أبيض' }).locator('.so-color').click()
  await expect(stocks.getByRole('heading', { name: /^سجلات المخزون/ })).toBeVisible()
  await expect(stocks.getByRole('tabpanel')).toContainText('إدخال مخزون')
  await tabs.first().focus()
  await page.keyboard.press('ArrowLeft')
  await expect(tabs.nth(1)).toHaveAttribute('aria-selected', 'true')
  await page.screenshot({ path: test.info().outputPath('stocks-popup-ar.png') })
})

test('the product status is chosen in Edit product', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/productInventory')
  await searchFor(page.getByLabel(/^Search by name/), productName)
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
  await page.getByRole('button', { name: `اعرض تفاصيل المنتج ${productName}`, exact: true }).click()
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
    await dialog.getByRole('button', { name: 'Add variant' }).click()
    await fillVariant(page, {
      skus: [[`E2E-${stamp}-${suffix.toUpperCase()}`, 'Jumia']], price: '999', quantity: '2', color, arabic,
      description: suffix, photo: photo(`${suffix}-v.png`),
    })
    await dialog.getByRole('button', { name: 'Add product' }).click()
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await expect(page.getByRole('status').filter({ hasText: `${productName} ${suffix} was added.` })).toBeVisible()
    await expect(page.locator('#variants-panel h2')).toHaveText(`${productName} ${suffix}`)
    await page.locator('#variants-panel').getByRole('button', { name: 'Products', exact: true }).click()
  }
})

test('a save that finishes in the background leaves the person where they went meanwhile', async ({ page }) => {
  let slow = false
  let lists = 0 // product lists that arrived while the connection was slow
  await page.routeWebSocket('**/api/v1/realtime/ws', socket => {
    socket.connectToServer().onMessage(message => setTimeout(() => {
      socket.send(message)
      if (slow && String(message).includes('"has_more"')) lists++
    }, slow ? 1000 : 0))
  })
  await signIn(page, ADMIN)
  await page.goto('/admin/productInventory')
  const open = (suffix: string) => page.getByRole('button', { name: `View product details ${productName} ${suffix}`, exact: true }).click()
  const title = page.locator('#variants-panel h2')
  await open('Max')
  await page.getByRole('button', { name: 'Edit product' }).click()
  await expect(page.getByRole('dialog').getByLabel('Title (English) *')).toHaveValue(`${productName} Max`)
  slow = true
  await page.getByRole('dialog').getByRole('button', { name: 'Save changes' }).click()
  await page.locator('#variants-panel').getByRole('button', { name: 'Products', exact: true }).click()
  await open('Mini')
  await expect(title).toHaveText(`${productName} Mini`)
  await expect(page.getByRole('status').filter({ hasText: `${productName} Max was updated.` })).toBeVisible({ timeout: 15_000 })
  await expect.poll(() => lists).toBeGreaterThan(0) // the list came back after the save
  await page.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))))
  await expect(title).toHaveText(`${productName} Mini`)
})

test('the products page lists variants (one row each) and is view-only, even for an admin', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/products')
  await expect(page.getByRole('heading', { name: 'Products' })).toBeVisible()
  await searchFor(page.getByLabel('Search by product, colour, SKU or barcode'), productName)
  const product = page.locator('.vr-group').filter({ hasText: productName }).filter({ hasNotText: `${productName} M` }) // not the "Mini" / "Max" products added later
  const rows = product.locator('.wd-row')
  await expect.poll(() => rows.count()).toBeGreaterThanOrEqual(2) // one row per variant (earlier tests add one), not one per stock row
  await expect(rows.filter({ hasText: 'أسود' })).toHaveCount(1)
  const black = rows.filter({ hasText: 'أسود' })
  await expect(black.locator('img')).toHaveCount(1) // the variant's avatar
  await expect(product.locator('.vr-head')).toContainText(productName) // the heading its variants are under
  await expect(black).toContainText(/EGP\s?[\d,]+\.\d{2}/) // variant price (earlier tests change it, see Stock in)
  await expect(black.locator('.wd-strong')).toHaveText(/^\d+$/) // variant quantity
  await expect(product.locator('.vr-head .vr-category')).toHaveText(`Phones ${stamp}`)
  await expect(black.locator('.vr-barcode')).toHaveText(/^\S+$/)
  await expect(black.locator('.vr-availability')).toHaveText(/^(Available|Limited quantity|Unavailable)$/)
  await expect(black.locator('.vr-stock_status')).toHaveText(/^(In stock|Low stock|Out of stock)$/)
  await black.click()
  const details = page.getByRole('dialog', { name: 'Variant details' })
  await expect(details).toContainText('Date added')
  await expect(details).toContainText(ADMIN) // who added it
  await expect(details.locator('.ld-sku').first()).toContainText('E2E-') // the merchants' SKUs
  await page.keyboard.press('Escape')
  await expect(details).toHaveCount(0)
  for (const name of ['Add product', 'Edit product', 'Delete', 'Restock', 'Receive stock at merchant']) {
    await expect(page.getByRole('button', { name, exact: true })).toHaveCount(0)
  }
  // The search survives a refresh (auto-save of filters).
  await page.reload()
  await expect(page.getByLabel('Search by product, colour, SKU or barcode')).toHaveValue(productName)
})

test('Products and Product inventory are two separate menu items', async ({ page }) => {
  await signIn(page, ADMIN)
  await page.goto('/admin/products')
  const nav = page.locator('.admin-nav')
  await expect(nav.getByRole('link', { name: 'Products', exact: true })).toBeVisible()
  await expect(nav.getByRole('link', { name: 'Product inventory' })).toBeVisible()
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
    await expect(page.getByRole('link', { name: 'Product inventory' })).toHaveCount(0)
    await page.goto('/admin/productInventory')
    if (email === MODERATOR) await expect(page.getByText('Access restricted').first()).toBeVisible()
    else await expect(page).toHaveURL(/\/admin\/products$/) // read-only accounts have one page
  }
})

test('both catalogue pages fit a 390px phone screen in Arabic (RTL)', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await signIn(page, ADMIN, 'ar')
  for (const path of ['/admin/products', '/admin/productInventory']) {
    await page.goto(path)
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
    await expect(page.locator(path === '/admin/products' ? '.wd-card' : '.workspace')).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)).toBe(false)
  }
  await page.getByRole('button', { name: 'ضيف منتج' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: 'ضيف نوع' }).click({ force: true })
  await expect(dialog.locator('.inv-alert')).toHaveText('كمّل بيانات المنتج الأول (الاسمين والفئة والوصفين) قبل ما تضيف نوع.')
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
  await fillProduct(page, `Media ${stamp}`) // photos and videos belong to the variants
  await dialog.getByRole('button', { name: 'Add variant' }).click()
  const picker = dialog.locator('.inv-variant .mp').first()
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

test('optional product details survive add and edit, and subcategories follow the category', async ({ page }) => {
  test.setTimeout(60_000) // an add, a reload and two edits with saves: ~20 s alone, more beside a busy worker
  const name = 'Finish ' + stamp
  const manufacturer = 'Workshop ' + stamp
  const subcategory = 'Cases ' + stamp
  await signIn(page, ADMIN)
  await page.goto('/admin/productInventory')
  await page.getByRole('button', { name: 'Add product' }).click()
  const dialog = page.getByRole('dialog')
  const fold = dialog.getByRole('button', { name: /^Product Details/ })
  await expect(fold).toHaveAttribute('aria-expanded', 'false')
  await fold.click()
  const maker = dialog.getByLabel('Manufacturer', { exact: true })
  const sub = dialog.getByLabel('Subcategory', { exact: true })
  const origin = dialog.getByLabel('Country of Origin', { exact: true })
  await expect(sub).toHaveCount(0)
  await fillProduct(page, name)
  for (const [field, value] of [[maker, manufacturer], [sub, subcategory]] as const) {
    await field.fill(value)
    await page.getByRole('option', { name: 'Add “' + value + '”' }).click()
    await expect(field).toHaveValue(value)
  }
  await dialog.getByLabel('Finish Type').fill('Brushed')
  await origin.fill('مصر')
  const egypt = page.getByRole('option', { name: 'Egypt', exact: true })
  await expect(egypt.locator('.fi-eg')).toBeVisible()
  await egypt.click()
  await expect(origin).toHaveValue('Egypt')
  const dimensions = dialog.getByRole('button', { name: /^Dimensions/ })
  await dimensions.click()
  const length = dialog.locator('#product_length')
  const unit = dialog.locator('#product_length_unit')
  await expect(unit).toHaveCount(0)
  await length.fill('0')
  await expect(unit).toHaveCount(0)
  await dialog.getByRole('button', { name: 'Add variant' }).click({ force: true })
  await expect(length).toHaveAttribute('aria-invalid', 'true')
  await length.fill('12.5')
  await unit.fill('inch')
  await page.getByRole('option', { name: /inch/ }).first().click()
  await expect(unit).toHaveValue('inch')
  await dialog.locator('#tab-packaging').click()
  await dialog.locator('#packaging_weight').fill('2.5')
  await dialog.locator('#packaging_weight_unit').click()
  await page.getByRole('option', { name: 'kilos', exact: true }).click()
  await dialog.getByLabel('Units per Carton').fill('1.5')
  await expect(dialog.getByLabel(/^Units per Carton/)).toHaveAttribute('aria-invalid', 'true')
  await dialog.getByLabel(/^Units per Carton/).fill('24')
  await dialog.getByLabel('Packaging Type').selectOption({label:'Gift Box'})
  await dialog.getByLabel('Fragile Product').selectOption({label:'No'})
  await dialog.getByRole('button', { name: 'Add variant' }).click()
  await fillVariant(page, {
    skus: [['CASE-' + stamp, 'Jumia']], price: '50', quantity: '4', color: '#0000FF',
    arabic: 'أزرق', description: 'Soft case', photo: photo('case.png'),
  })
  await dialog.getByLabel('Shape (optional)').fill('Round')
  await dialog.getByLabel('Material (optional)').fill('Canvas')
  const response = page.waitForResponse(r => r.url().endsWith('/products/inventory') && r.request().method() === 'POST')
  await dialog.getByRole('button', { name: 'Add product' }).click()
  const saved = (await (await response).json()).product
  expect(saved).toMatchObject({ product_length: '12.5', product_length_unit: 'inch', packaging_weight: '2.5', packaging_weight_unit: 'kilos', fragile: false, packaging_type: 'Gift Box', units_per_carton: 24 })
  expect(saved.product_props[0]).toMatchObject({ shape: 'Round', material: 'Canvas' })
  expect(saved).toMatchObject({ manufacturer_name: manufacturer, subcategory_name: subcategory, finish_type: 'Brushed', country_of_origin: 'EG' })
  await page.reload()
  await page.getByRole('button', { name: 'View product details ' + name, exact: true }).click()
  await page.getByRole('button', { name: 'Edit product' }).click()
  await fold.click()
  await dimensions.click()
  await expect(length).toHaveValue('12.5')
  await expect(unit).toHaveValue('inch')
  await length.clear()
  await expect(unit).toHaveCount(0)
  await dialog.locator('#tab-packaging').click()
  await expect(dialog.getByLabel('Fragile Product')).toHaveValue('false')
  await dimensions.click()
  await expect(maker).toHaveValue(manufacturer)
  await expect(sub).toHaveValue(subcategory)
  await expect(origin).toHaveValue('Egypt')
  await pickCategory(page, 'Home')
  await expect(sub).toHaveValue('')
  await sub.fill(subcategory)
  await expect(page.getByRole('option', { name: subcategory, exact: true })).toHaveCount(0)
  await sub.fill('')
  await dialog.getByRole('tab', { name: 'Variant 1' }).click()
  await expect(dialog.getByLabel('Shape (optional)')).toHaveValue('Round')
  await dialog.getByLabel('Material (optional)').fill('Leather')
  await dialog.getByRole('tab', { name: 'Product', exact: true }).click()
  await dialog.getByLabel('Finish Type').fill('Polished')
  await dialog.getByRole('button', { name: 'Save changes' }).click()
  // Saved in the background (the product, then the changed variant): the toast can take longer than 5 seconds under load.
  await expect(page.getByRole('status').filter({ hasText: name + ' was updated.' })).toBeVisible({ timeout: 15_000 })
  await page.getByRole('button', { name: 'Edit product' }).click()
  await fold.click()
  await expect(dialog.getByLabel('Finish Type')).toHaveValue('Polished')
  await expect(sub).toHaveValue('')
  await dimensions.click()
  await expect(length).toHaveValue('')
  await expect(unit).toHaveCount(0)
  await dialog.locator('#tab-packaging').click()
  await expect(dialog.getByLabel('Fragile Product')).toHaveValue('false')
  await dimensions.click()
  await expect(maker).toHaveValue(manufacturer)
  await dialog.getByRole('tab', { name: 'Variant 1' }).click()
  await expect(dialog.getByLabel('Material (optional)')).toHaveValue('Leather')
})

test('optional product details in Arabic keep the flag ahead of the name on a phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await signIn(page, ADMIN, 'ar')
  await page.goto('/admin/productInventory')
  await page.getByRole('button', { name: 'ضيف منتج', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: /^تفاصيل المنتج/ }).click()
  const origin = dialog.getByLabel('بلد المنشأ', { exact: true })
  await origin.click()
  await origin.fill('Egypt')
  await page.getByRole('option', { name: 'مصر', exact: true }).click()
  await expect(origin).toHaveValue('مصر')
  await expect(origin).toHaveCSS('direction', 'rtl')
  await expect(dialog.locator('.fi-eg')).toBeVisible()
  const inset = await origin.evaluate(el => parseFloat(getComputedStyle(el).paddingInlineStart))
  expect(inset).toBeGreaterThan(30)
  await dialog.locator('#countryOfOrigin').locator('..').locator('[data-slot="trailingClear"]').click()
  await expect(origin).toHaveValue('')
  await dialog.getByLabel('الفئة *', { exact: true }).fill('ساعات ' + stamp)
  await page.getByRole('option', { name: new RegExp(stamp) }).first().click()
  const subcategory = dialog.getByLabel('الفئة الفرعية', { exact: true })
  await subcategory.click()
  await page.getByRole('option', { name: 'عام', exact: true }).click()
  await expect(subcategory).toHaveValue('عام')
  await dialog.getByRole('button', {name: /^الأبعاد/}).click()
  await dialog.locator('#product_width').fill('١٢٫٥')
  await expect(dialog.locator('#product_width_unit')).toBeVisible()
  await dialog.locator('#tab-packaging').click()
  await expect(dialog.locator('#packaging_length')).toBeVisible()
  expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
})

test('features and attributes: counted texts, yes or no, and "name | value" boxes sent by id', async ({ page }) => {
  test.setTimeout(90_000) // an add with a refresh in the middle, then an edit
  const name = `Mixer ${stamp}`
  const [voltage, capacity] = [`Voltage ${stamp}`, `Capacity ${stamp}`]
  const newNames: string[] = []
  page.on('request', request => { if (request.url().endsWith('/detail-options')) newNames.push(request.postDataJSON().name) })
  /** A theme colour as the browser computes it. */
  const colour = (token: string) => page.evaluate(value => {
    const probe = document.body.appendChild(Object.assign(document.createElement('i'), { style: `color: var(${value})` }))
    const result = getComputedStyle(probe).color
    probe.remove()
    return result
  }, token)
  await signIn(page, ADMIN)
  await page.goto('/admin/productInventory')
  await page.getByRole('button', { name: 'Add product' }).click()
  const dialog = page.getByRole('dialog')
  const fold = dialog.getByRole('button', { name: /^Features & Attributes/ })
  const section = dialog.locator('#inv-features')
  await fillProduct(page, name)
  await expect(fold).toHaveAttribute('aria-expanded', 'false')
  await fold.click()

  // Each text counts its characters while it is written, and stops at 100.
  const count = section.locator('#recommended_use-count')
  await expect(count).toHaveCSS('opacity', '0')
  await section.getByLabel('Recommended Use for the Product', { exact: true }).pressSequentially('Baking')
  await expect(count).toHaveText('6/100')
  await expect(count).toHaveCSS('opacity', '1')
  const care = section.getByLabel('Care Instructions', { exact: true })
  await care.fill('x'.repeat(98))
  await care.pressSequentially('yes')
  await expect(care).toHaveValue('x'.repeat(98) + 'ye')
  await expect(section.locator('#care_instructions-count')).toHaveText('100/100')

  // Assembly required: yes is green, no is black, and "Clear" takes the answer back.
  for (const [answer, token] of [['Yes', '--success'], ['No', '--ink']] as const) {
    await section.getByText(answer, { exact: true }).click()
    await expect(section.getByRole('radio', { name: answer })).toBeChecked()
    await expect(section.locator('.choice.selected')).toHaveCSS('background-color', await colour(token))
  }
  await section.getByRole('button', { name: 'Clear' }).click()
  await expect(section.getByRole('radio', { checked: true })).toHaveCount(0)
  await section.getByText('No', { exact: true }).click()

  // An attribute: the value opens once there is a name, and ✓ needs both (the side that is wrong turns red).
  await section.getByRole('tab', { name: /^Attributes/ }).click()
  const add = section.getByRole('button', { name: 'Add product attribute' })
  const keep = section.getByRole('button', { name: 'Save attribute' })
  const nameSide = section.getByLabel('Name', { exact: true })
  const valueSide = section.getByLabel('Value', { exact: true })
  const boxes = section.getByRole('listitem')
  await add.click()
  await expect(nameSide).toBeFocused()
  await expect(valueSide).toBeDisabled()
  await expect(keep).toBeDisabled()
  await nameSide.pressSequentially(voltage)
  await expect(valueSide).toHaveAttribute('aria-invalid', 'false') // nothing is red before ✓
  await keep.click()
  await expect(valueSide).toBeFocused()
  await expect(valueSide).toHaveAttribute('aria-invalid', 'true')
  await expect(nameSide).toHaveAttribute('aria-invalid', 'false')
  await expect(section.getByText('Value', { exact: true })).toHaveCSS('color', await colour('--danger'))
  await expect(section.locator('.inv-error')).toHaveText('Write the attribute’s value.')
  await page.keyboard.type('220 V')
  await expect(section.locator('.inv-error')).toHaveCount(0)
  await page.keyboard.press('Enter')
  await expect(boxes).toHaveText([`${voltage}220 V`]) // read-only now
  await expect(add).toBeFocused()

  // The keyboard alone: Enter opens the next box, Tab goes to the value. The same attribute again is refused.
  await page.keyboard.press('Enter')
  await page.keyboard.type(voltage.toLowerCase())
  await page.keyboard.press('Tab')
  await expect(page.getByRole('listbox')).toHaveCount(0)
  await page.keyboard.type('110 V')
  await page.keyboard.press('Enter')
  await expect(section.locator('.inv-error')).toHaveText('This attribute is already in the list.')
  await expect(nameSide).toBeFocused()
  await nameSide.fill('')
  await expect(valueSide).toBeDisabled()
  await expect(section.locator('.inv-error')).toHaveText('Write the attribute’s name first.')
  await section.getByRole('button', { name: 'Cancel' }).click()
  await expect(boxes).toHaveCount(1)
  await add.click()
  await nameSide.fill(capacity)

  // The draft survives a refresh, a half-written box included. It opens by itself on the box to finish, and stays open.
  await expect(dialog.locator('.inv-autosave')).toContainText('Draft saved')
  await page.reload()
  await expect(dialog.locator('.inv-restored')).toBeVisible()
  await expect(fold).toContainText(`${voltage}: 220 V`)
  await expect(fold).toHaveAttribute('aria-expanded', 'false')
  await dialog.getByRole('button', { name: 'Add variant' }).click({ force: true })
  await expect(valueSide).toBeFocused()
  await expect(nameSide).toHaveValue(capacity)
  await expect(valueSide).toHaveAttribute('aria-invalid', 'true')
  await valueSide.fill('5 litres') // a box with both sides is saved without its ✓
  await expect(fold).toHaveAttribute('aria-expanded', 'true')
  await dialog.getByRole('button', { name: 'Add variant' }).click()
  await fillVariant(page, {
    skus: [[`MIX-${stamp}`, 'Jumia']], price: '900', quantity: '2', color: '#0000FF', arabic: 'أزرق', description: 'Blue', photo: photo('mixer.png'),
  })
  expect(newNames).toEqual([]) // nothing was sent before the product
  const response = page.waitForResponse(r => r.url().endsWith('/products/inventory') && r.request().method() === 'POST')
  await dialog.getByRole('button', { name: 'Add product', exact: true }).click()
  const { product } = await (await response).json()
  expect(newNames.sort()).toEqual([capacity, voltage])
  expect(product).toMatchObject({
    recommended_use: 'Baking', special_features: null, included_components: null, care_instructions: 'x'.repeat(98) + 'ye', assembly_required: false,
    attributes: [{ name: voltage, value: '220 V' }, { name: capacity, value: '5 litres' }],
  })

  // Edit: a known name comes from the list. The product's details show the result.
  let slow = false
  let lists = 0 // product lists that arrived while the connection was slow
  await page.routeWebSocket('**/api/v1/realtime/ws', socket => {
    socket.connectToServer().onMessage(message => setTimeout(() => {
      socket.send(message)
      if (slow && String(message).includes('"has_more"')) lists++
    }, slow ? 1200 : 0))
  })
  await page.reload()
  await page.getByRole('button', { name: `View product details ${name}`, exact: true }).click()
  await page.getByRole('button', { name: 'Edit product' }).click()
  await fold.click()
  await expect(section.getByRole('radio', { name: 'No' })).toBeChecked()
  await section.getByRole('tab', { name: /^Attributes/ }).click()
  await section.getByRole('button', { name: `Delete attribute: ${voltage}` }).click()
  await section.getByRole('button', { name: `Edit attribute: ${capacity}` }).click()
  await expect(valueSide).toBeFocused()
  await valueSide.fill('7 litres')
  await add.click() // keeps the open box and opens the next one
  await nameSide.pressSequentially(voltage.toLowerCase().slice(0, -1))
  await page.getByRole('option', { name: voltage, exact: true }).click({ delay: 400 }) // a slow press: the list stays until it ends
  await expect(valueSide).toBeFocused()
  await page.keyboard.type('110 V')
  await keep.click()
  await expect(boxes).toHaveText([`${capacity}7 litres`, `${voltage}110 V`])
  newNames.length = 0
  slow = true
  await dialog.getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByRole('status').filter({ hasText: `${name} was updated.` })).toBeVisible({ timeout: 15_000 })
  expect(newNames).toEqual([])
  await page.getByRole('button', { name: 'Product details', exact: true }).click()
  const facts = [
    'Recommended Use for the ProductBaking', `Care Instructions${'x'.repeat(98)}ye`, 'Assembly RequiredNo', `${capacity}7 litres`, `${voltage}110 V`,
  ]
  await expect(page.locator('.feature-facts > div')).toHaveText(facts)
  // The list of products comes back after the confirmation: the details opened meanwhile stay open.
  await expect.poll(() => lists).toBeGreaterThan(0)
  await page.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))))
  await expect(page.locator('.feature-facts > div')).toHaveText(facts)
})

test('features and attributes in Arabic: the name is on the right, the value on the left, and all of it fits a phone', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 760 })
  await signIn(page, ADMIN, 'ar')
  await page.goto('/admin/productInventory')
  await page.getByRole('button', { name: 'ضيف منتج', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: /^المميزات والخصائص/ }).click()
  const section = dialog.locator('#inv-features')
  await section.getByLabel('مميزات خاصة', { exact: true }).fill('خفيف ومقاوم للحرارة')
  await expect(section.locator('#special_features-count')).toHaveText('19/100')
  await section.getByRole('tab', { name: 'الخصائص' }).click()
  await section.getByRole('button', { name: 'ضيف خاصية للمنتج' }).click()
  const nameSide = section.getByLabel('الاسم', { exact: true })
  const valueSide = section.getByLabel('القيمة', { exact: true })
  await nameSide.fill('مصدر الطاقة')
  await section.getByRole('button', { name: 'احفظ الخاصية' }).click()
  await expect(section.locator('.inv-error')).toHaveText('اكتب قيمة الخاصية.')
  await valueSide.fill('كهربا مباشرة من الحيطة أو بطارية قابلة للشحن')

  // One long box: the two sides touch, the separator is a little before the middle, and the box grows with its value.
  const [first, second] = await Promise.all([nameSide.boundingBox(), valueSide.boundingBox()])
  expect(Math.abs(first!.x - (second!.x + second!.width))).toBeLessThanOrEqual(2)
  expect(first!.width).toBeLessThan(second!.width)
  expect(first!.width / (first!.width + second!.width)).toBeGreaterThan(0.38)
  expect(second!.height).toBeGreaterThan(first!.height)
  await section.getByRole('button', { name: 'احفظ الخاصية' }).click()
  await expect(section.getByRole('listitem')).toHaveText(['مصدر الطاقةكهربا مباشرة من الحيطة أو بطارية قابلة للشحن'])
  expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true)
  const frame = (await section.boundingBox())!
  for (const part of await section.locator('.box, .side, .box button, .add').all()) {
    const box = (await part.boundingBox())!
    expect(box.x).toBeGreaterThanOrEqual(frame.x)
    expect(box.x + box.width).toBeLessThanOrEqual(frame.x + frame.width)
  }
  await dialog.getByRole('button', { name: 'امسح المسودة' }).click()
  await dialog.getByRole('button', { name: 'دوس تاني عشان تمسح' }).click()
})
