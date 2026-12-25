/**
 * The Products page: a product's variants together, under a heading that folds and ticks them all. Its columns: each one sorts the whole list (every page), the sorting survives a refresh, cards have the same
 * sorting, and the details windows read right to left in Arabic with every merchant's SKU.
 */
import { expect, test, type Locator, type Page } from '@playwright/test'
import { LIVE, searchFor, signIn, skipUnlessLive } from './helpers/live'

test.describe.configure({ mode: 'serial' })
skipUnlessLive()

const API = process.env.E2E_API_BASE || 'http://127.0.0.1:8000'
const stamp = Date.now().toString(36).toUpperCase()
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==', 'base64')
const SEARCH = { en: 'Search by product, colour, SKU or barcode', ar: 'دوّر بالمنتج أو اللون أو الكود أو الباركود' }

/** Three products, oldest first: Cedar (30 at 50), Apple (3 at 200, two merchants) and Birch (none left). */
async function seed(page: Page) {
  const merchants = (await (await page.request.get(`${API}/api/v1/admin/merchants`)).json()).items as Array<{ id: string; name: string }>
  const id = (name: string) => merchants.find(item => item.name === name)!.id
  for (const [name, ar, category, price, quantity, sellers] of [
    ['Cedar', 'أرز', 'Kitchen', '50.00', 30, ['Noon']], ['Apple', 'تفاح', 'Bath', '200.00', 3, ['Noon', 'Amazon Egypt']], ['Birch', 'بتولا', 'Office', '90.00', 0, ['Noon']],
  ] as const) {
    const form = new FormData()
    form.append('payload', JSON.stringify({
      name: `${name} ${stamp}`, name_ar: `${ar} ${stamp}`, brand: 'E2E', category, description_ar: 'وصف', description_en: 'About', photo_count: 1,
      variants: [{ price, quantity, color_name: 'Black', color_hex: '#000000', description_ar: 'وصف', description_en: 'About', photo_count: 1,
        merchant_skus: sellers.map(seller => ({ merchant_id: id(seller), sku: `${seller.slice(0, 1)}-${name}-${stamp}` })) }],
    }))
    form.append('variant_photos', new Blob([PNG], { type: 'image/png' }), 'v.png')
    const created = await page.request.post(`${API}/api/v1/products/inventory`, { multipart: form })
    expect(created.status(), await created.text()).toBe(201)
  }
}
const names = (page: Page) => page.locator('.vr-open').allTextContents().then(all => all.map(text => text.trim().split(' ')[0]))
const order = (page: Page, expected: string[]) => expect.poll(() => names(page)).toEqual(expected)
/** The gap between the start of a label and the start of its value (the right side in Arabic). */
const offsets = (dialog: Locator) => dialog.locator('.ld-facts > div').evaluateAll(facts => facts.map(fact => {
  const rtl = getComputedStyle(fact).direction === 'rtl'
  const [label, value] = [fact.querySelector('dt')!, fact.querySelector('dd')!].map(element => {
    const range = document.createRange()
    range.selectNodeContents(element)
    const box = range.getBoundingClientRect()
    return rtl ? box.right : box.left
  })
  return { label: fact.querySelector('dt')!.textContent, off: Math.abs(label! - value!) }
}).filter(fact => fact.off > 2))

test('every column sorts the whole list, and the sorting survives a refresh', async ({ page }) => {
  await signIn(page, LIVE.admin)
  await seed(page)
  await page.goto('/admin/products')
  await searchFor(page.getByLabel(SEARCH.en), stamp)
  await order(page, ['Birch', 'Apple', 'Cedar']) // newest first
  const header = (name: string) => page.getByRole('columnheader', { name, exact: true })
  await expect(page.getByRole('columnheader')).toHaveCount(10) // the tick box and the nine columns
  await expect(header('#')).toHaveAttribute('aria-sort', 'descending')
  for (const [column, ascending] of [
    ['Product name', ['Apple', 'Birch', 'Cedar']], ['Category', ['Apple', 'Cedar', 'Birch']], ['Price', ['Birch', 'Cedar', 'Apple']],
    ['Quantity', ['Birch', 'Apple', 'Cedar']], ['Availability', ['Cedar', 'Apple', 'Birch']], ['Stock status', ['Cedar', 'Apple', 'Birch']],
  ] as const) {
    await header(column).getByRole('button').click()
    await order(page, [...ascending])
    await expect(header(column)).toHaveAttribute('aria-sort', 'ascending')
    await header(column).getByRole('button').click()
    await order(page, [...ascending].reverse())
    await expect(header(column)).toHaveAttribute('aria-sort', 'descending')
    await expect(page.locator('th[aria-sort]')).toHaveCount(1)
  }
  await expect(page.locator('.vr-availability .vr-pill')).toHaveText(['Unavailable', 'Limited quantity', 'Available'])
  await expect(page.locator('td.vr-stock_status')).toHaveText(['Out of stock', 'Low stock', 'In stock'])
  await expect(page.locator('td.vr-created')).toHaveText(['1', '2', '3'])
  await page.waitForTimeout(500) // auto-save
  await page.reload()
  await order(page, ['Birch', 'Apple', 'Cedar'])
  await expect(header('Stock status')).toHaveAttribute('aria-sort', 'descending')

  // Not only the page on the screen: over the whole catalogue the numbers go on from page to page, still in order.
  await page.getByLabel(SEARCH.en).fill('')
  await expect.poll(() => page.locator('.wd-row').count()).toBeGreaterThan(3)
  const settled = () => expect(page.locator('.vr-list')).toHaveAttribute('aria-busy', 'false') // until then the rows are the old order's
  await header('Price').getByRole('button').click()
  await settled()
  await header('Price').getByRole('button').click()
  await settled()
  // A product stands where its dearest variant would; that one is the first under its heading.
  const prices = () => page.locator('.vr-group').evaluateAll(all => all.map(group => Number(group.querySelector('.wd-row td.vr-price')!.textContent!.replace(/[^\d.-]/g, ''))))
  const first = await prices()
  expect(first).toEqual([...first].sort((a, b) => b - a))
  const next = page.getByRole('button', { name: 'Next page' })
  if (await next.isEnabled()) {
    await next.click()
    await expect(page.locator('td.vr-created').first()).toHaveText('26')
    expect((await prices())[0]!).toBeLessThanOrEqual(first.at(-1)!)
  }
})

test('a product’s variants stay together under a heading that folds, counts and ticks them', async ({ page }) => {
  await signIn(page, LIVE.admin)
  const merchants = (await (await page.request.get(`${API}/api/v1/admin/merchants`)).json()).items as Array<{ id: string; name: string }>
  const seller = merchants.find(item => item.name === 'Noon')!.id
  const form = new FormData()
  const variants = [['Red', '#ff0000', '100.00', 20], ['Green', '#00aa00', '250.00', 2], ['Blue', '#0000ff', '180.00', 0]] as const
  form.append('payload', JSON.stringify({
    name: `Maple ${stamp}`, name_ar: `قيقب ${stamp}`, brand: 'E2E', category: 'Garden', description_ar: 'وصف', description_en: 'About',
    variants: variants.map(([color, hex, price, quantity]) => ({ price, quantity, color_name: color, color_hex: hex, description_ar: 'وصف', description_en: 'About',
      photo_count: 1, merchant_skus: [{ merchant_id: seller, sku: `M-${color}-${stamp}` }] })),
  }))
  for (const [color] of variants) form.append('variant_photos', new Blob([PNG], { type: 'image/png' }), `${color}.png`)
  const created = await page.request.post(`${API}/api/v1/products/inventory`, { multipart: form })
  expect(created.status(), await created.text()).toBe(201)

  await page.goto('/admin/products')
  await searchFor(page.getByLabel(SEARCH.en), stamp)
  await expect(page.getByText('Showing 1–4 of 4 products')).toBeVisible()
  const maple = page.locator('.vr-group', { hasText: `Maple ${stamp}` })
  const heading = maple.getByRole('button', { name: `Maple ${stamp}`, exact: true })
  await expect(page.locator('.vr-head')).toHaveCount(1) // a single variant is one plain row
  await expect(maple.locator('.wd-row .vr-open')).toHaveText(['Red', 'Green', 'Blue']) // as they were added
  await expect(maple.locator('.vr-bead').first()).toHaveCSS('background-color', 'rgb(255, 0, 0)')
  const head = maple.locator('.vr-head')
  await expect(head).toContainText('3 variants')
  await expect(head.locator('.vr-price')).toHaveText(/^EGP\s100\.00 – EGP\s250\.00$/) // the one with none left has no price
  await expect(head.locator('.vr-quantity')).toHaveText('22')
  await expect(head.locator('.vr-levels small span')).toHaveText(['Available: 1', 'Limited quantity: 1', 'Unavailable: 1'])

  // Sorted by price it stands where its dearest variant would, and its variants follow the same order.
  await page.getByRole('columnheader', { name: 'Price' }).getByRole('button').click()
  await page.getByRole('columnheader', { name: 'Price' }).getByRole('button').click()
  await expect(maple.locator('.wd-row .vr-open')).toHaveText(['Green', 'Red', 'Blue'])
  await expect(page.locator('.vr-group').first()).toContainText(`Maple ${stamp}`)

  // Its box ticks all of its variants, folded or not.
  const box = maple.getByRole('checkbox', { name: `Select every variant of: Maple ${stamp}` })
  await maple.getByRole('checkbox', { name: /Red$/ }).check()
  await expect(box).toHaveJSProperty('indeterminate', true)
  await heading.press('Enter')
  await expect(heading).toHaveAttribute('aria-expanded', 'false')
  await expect(maple.locator('.wd-row')).toHaveCount(0)
  await box.check()
  await expect(page.locator('.tools-selected')).toContainText('3 selected')
  await head.click() // anywhere on the heading
  await expect(maple.locator('.vr-ticked')).toHaveCount(3)
  await box.uncheck()
  await expect(page.locator('.tools-selected')).toHaveCount(0)

  // All at once, and kept after a refresh.
  await page.getByRole('button', { name: 'Fold variants' }).click()
  await expect(maple.locator('.wd-row')).toHaveCount(0)
  await expect(page.locator('.wd-row')).toHaveCount(3) // the single ones stay
  await page.waitForTimeout(500) // auto-save
  await page.reload()
  await expect(heading).toHaveAttribute('aria-expanded', 'false')
  await page.getByRole('button', { name: 'Show variants' }).click()
  await expect(maple.locator('.wd-row')).toHaveCount(3)

  // A search for one of them shows that one only.
  await searchFor(page.getByLabel(SEARCH.en), `M-Red-${stamp}`)
  await expect(page.locator('.wd-row')).toHaveCount(1)
  const removed = await page.request.delete(`${API}/api/v1/products/${(await created.json()).product.id}`)
  expect(removed.ok()).toBe(true)
})

test('a slow answer never replaces the order asked for after it', async ({ page }) => {
  await page.routeWebSocket('**/api/v1/realtime/ws', socket => {
    const server = socket.connectToServer()
    const slow = new Set<string>()
    socket.onMessage(message => {
      const text = String(message)
      if (text.includes('"sort":"price"')) slow.add(JSON.parse(text).command_id)
      server.send(message)
    })
    server.onMessage(message => setTimeout(() => socket.send(message), [...slow].some(id => String(message).includes(id)) ? 1200 : 0))
  })
  await signIn(page, LIVE.admin)
  await page.goto('/admin/products')
  await searchFor(page.getByLabel(SEARCH.en), stamp)
  await order(page, ['Birch', 'Apple', 'Cedar'])
  await page.getByRole('columnheader', { name: 'Price' }).getByRole('button').click()
  await expect(page.locator('.vr-list')).toHaveAttribute('aria-busy', 'true')
  await page.getByRole('columnheader', { name: 'Product name' }).getByRole('button').click()
  await order(page, ['Apple', 'Birch', 'Cedar'])
  await page.waitForTimeout(1500)
  await order(page, ['Apple', 'Birch', 'Cedar'])
  await expect(page.locator('.vr-list')).toHaveAttribute('aria-busy', 'false')
})

test('in Arabic the details window reads from the right and lists every merchant SKU', async ({ page }) => {
  await signIn(page, LIVE.admin, 'ar')
  await page.goto('/admin/products')
  await searchFor(page.getByLabel(SEARCH.ar), stamp)
  await page.getByRole('columnheader', { name: 'اسم المنتج' }).getByRole('button').click()
  await order(page, ['أرز', 'بتولا', 'تفاح']) // the Arabic names, in Arabic order
  const row = page.locator('.wd-row', { hasText: 'تفاح' })
  await expect(row.locator('.vr-availability')).toHaveText('كمية محدودة')
  await expect(row.locator('.vr-stock_status')).toHaveText('كمية قليلة')
  const opener = row.locator('.vr-open')
  await opener.press('Enter')
  const details = page.getByRole('dialog', { name: 'تفاصيل النوع' })
  await expect(details).toBeFocused()
  await expect(details.locator('.ld-sku')).toHaveText([`NoonN-Apple-${stamp}`, `Amazon EgyptA-Apple-${stamp}`])
  expect(await offsets(details)).toEqual([])
  await page.keyboard.press('Escape')
  await expect(details).toHaveCount(0)
  await expect(opener).toBeFocused()

  // The same window on the two ledgers; "before ← after" reads from the right as well.
  await page.goto('/admin/receivedFromMerchants')
  await searchFor(page.locator('.suggest input'), `Apple ${stamp}`)
  await expect(page.locator('.wd-row')).toHaveCount(1)
  await expect(page.locator('.wd-row')).toContainText('0 ← 3')
  await page.locator('.wd-row').click()
  const receipt = page.getByRole('dialog', { name: 'تفاصيل الاستلام' })
  await expect(receipt).toContainText('0 ← 3')
  await expect(receipt.locator('.ld-sku')).toHaveCount(2)
  expect(await offsets(receipt)).toEqual([])
})

test('on a phone the rows are cards with the same sorting, and nothing is wider than the screen', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await signIn(page, LIVE.admin)
  await page.goto('/admin/products')
  await searchFor(page.getByLabel(SEARCH.en), stamp)
  await order(page, ['Birch', 'Apple', 'Cedar'])
  await expect(page.getByRole('columnheader')).toHaveCount(0)
  await page.getByLabel('Sort order').selectOption({ label: 'Price' })
  await order(page, ['Birch', 'Cedar', 'Apple'])
  await page.getByRole('button', { name: 'Ascending' }).click()
  await order(page, ['Apple', 'Cedar', 'Birch'])
  await expect(page.getByRole('button', { name: 'Descending' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0)
  await page.getByRole('checkbox', { name: 'Select every variant on this page' }).check()
  await expect(page.locator('.tools-selected')).toContainText('3 selected')
})

test('moderators see the merchants’ SKUs; read-only accounts do not', async ({ page }) => {
  test.skip(!LIVE.moderator || !LIVE.normal, 'Set E2E_MODERATOR_EMAIL and E2E_NORMAL_EMAIL')
  for (const [email, labels] of [[LIVE.moderator, 2], [LIVE.normal, 0]] as const) {
    await page.context().clearCookies()
    await signIn(page, email)
    await page.goto('/admin/products')
    await searchFor(page.getByLabel(SEARCH.en), `Apple ${stamp}`)
    await expect(page.locator('.wd-row')).toHaveCount(1)
    await expect(page.getByRole('checkbox')).toHaveCount(0)
    await page.locator('.wd-row').click()
    await expect(page.getByRole('dialog')).toContainText('Barcode')
    await expect(page.locator('.ld-sku')).toHaveCount(labels)
  }
})
