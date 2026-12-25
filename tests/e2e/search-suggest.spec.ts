/**
 * The small list under the main search bars while someone types: what the page finds, each with its photo. Choosing one searches for it
 * or opens it; the keyboard, a phone and Arabic work the same.
 */
import { expect, test, type Page } from '@playwright/test'
import { LIVE, searchFor, signIn, skipUnlessLive } from './helpers/live'

test.describe.configure({ mode: 'serial' })
skipUnlessLive()

const API = process.env.E2E_API_BASE || 'http://127.0.0.1:8000'
const stamp = Date.now().toString(36).toUpperCase()
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==', 'base64')
const kettle = `Kettle ${stamp}`
const teapot = `Teapot ${stamp}`
const long = `Tray ${stamp} ${'with handles '.repeat(16)}`.trim() // longer than a search takes

const bar = (page: Page) => page.locator('.suggest input')
const list = (page: Page) => page.getByRole('listbox', { name: /^(Search results|نتايج البحث)$/ })
const options = (page: Page) => list(page).getByRole('option')

test('typing in every main search shows the products found, with their photos', async ({ page }) => {
  test.setTimeout(90_000)
  await signIn(page, LIVE.admin)
  const seller = (await (await page.request.get(`${API}/api/v1/admin/merchants`)).json()).items.find((item: { name: string }) => item.name === 'Noon').id
  for (const [name, ar] of [[kettle, `غلاية ${stamp}`], [teapot, `براد ${stamp}`], [long, `صينية ${stamp}`]] as const) {
    const form = new FormData()
    form.append('payload', JSON.stringify({
      name, name_ar: ar, brand: 'E2E', category: 'Kitchen', description_ar: 'وصف', description_en: 'About',
      variants: ['Red', 'Blue'].map(color => ({ price: '90.00', quantity: 4, color_name: color, color_hex: '#ff0000', description_ar: 'وصف', description_en: 'About', photo_count: 1,
        merchant_skus: [{ merchant_id: seller, sku: `${color}-${name.split(' ')[0]}-${stamp}` }] })),
    }))
    for (let index = 0; index < 2; index++) form.append('variant_photos', new Blob([PNG], { type: 'image/png' }), 'v.png')
    const created = await page.request.post(`${API}/api/v1/products/inventory`, { multipart: form })
    expect(created.status(), await created.text()).toBe(201)
  }
  for (const path of ['/admin/products', '/admin/productInventory', '/admin/stock-in', '/admin/stock-out', '/admin/receivedFromMerchants']) {
    await page.goto(path)
    await expect(page.locator('.admin-content img, .admin-content .wd-row, .admin-content .so-product, .admin-content .item').first(), path).toBeVisible()
    await expect(page.locator('.suggest-list')).toHaveCount(0) // not before someone types
    await bar(page).pressSequentially(stamp.toLowerCase(), { delay: 25 })
    await expect(options(page), path).toHaveCount(3) // each product once, though a page has a row for each variant or stock-in
    const shown = options(page).filter({ hasText: kettle }).locator('.option-photo img')
    await expect.poll(() => shown.evaluate((image: HTMLImageElement) => image.naturalWidth), path).toBeGreaterThan(0)
    await bar(page).fill(`${stamp} nothing`)
    await expect(page.locator('.suggest-list'), path).toContainText('No matching items found.')
  }
})

test('choosing one searches for it, opens it on Stock in and Stock out, and opens it in Product inventory', async ({ page }) => {
  await signIn(page, LIVE.admin)
  await page.goto('/admin/products')
  await bar(page).fill(stamp)
  await options(page).filter({ hasText: 'Tray' }).click()
  await expect(list(page)).toHaveCount(0)
  await expect(bar(page)).toHaveValue(long.slice(0, 160)) // as much of a long name as a search takes
  await expect(page.locator('.vr-group')).toHaveCount(1)
  await expect(page.locator('.vr-group')).toContainText(`Tray ${stamp}`)
  for (const path of ['/admin/stock-in', '/admin/stock-out']) {
    await page.goto(path)
    await bar(page).fill(stamp)
    await options(page).filter({ hasText: teapot }).click()
    await expect(page.locator('.so-product'), path).toHaveCount(1)
    await expect(page.locator('.so-product.open'), path).toContainText(teapot)
  }
  await page.goto('/admin/productInventory')
  await bar(page).fill(stamp)
  await options(page).filter({ hasText: kettle }).click()
  await expect(page.locator('#products-panel')).toHaveCount(0)
  await expect(page.getByRole('heading', { name: kettle })).toBeVisible()
})

test('the keyboard: arrows and Enter choose, Escape closes only the list, leaving closes it', async ({ page }) => {
  await signIn(page, LIVE.admin)
  await page.goto('/admin/products')
  await bar(page).fill(stamp)
  await expect(options(page)).toHaveCount(3)
  await expect(bar(page)).toHaveAttribute('aria-expanded', 'true')
  await bar(page).press('ArrowDown')
  await bar(page).press('ArrowDown')
  await expect(options(page).nth(1)).toHaveAttribute('aria-selected', 'true')
  await expect(bar(page)).toHaveAttribute('aria-activedescendant', (await options(page).nth(1).getAttribute('id'))!)
  await bar(page).press('Escape')
  await expect(list(page)).toHaveCount(0)
  await expect(bar(page)).toHaveValue(stamp)
  await bar(page).press('ArrowDown') // back
  await expect(options(page)).toHaveCount(3)
  await page.getByRole('button', { name: 'See all the results on the page' }).click()
  await expect(list(page)).toHaveCount(0)
  await expect(page.locator('.vr-group')).toHaveCount(3)
  await bar(page).press('ArrowDown')
  await page.keyboard.press('Tab')
  await expect(list(page)).toHaveCount(0)
  await bar(page).fill(stamp.toLowerCase())
  await expect(options(page).filter({ hasText: teapot })).toBeVisible()
  await bar(page).press('ArrowUp') // from the start of the list to its end
  const last = (await options(page).nth(2).locator('strong').textContent())!
  await bar(page).press('Enter')
  await expect(bar(page)).toHaveValue(last.slice(0, 160))
  await page.reload() // a search that is only remembered opens nothing
  await expect(bar(page)).toHaveValue(last.slice(0, 160))
  await expect(page.locator('.vr-group')).toHaveCount(1)
  await expect(page.locator('.suggest-list')).toHaveCount(0)
})

test('in Arabic on a phone: found by the Arabic name on every page, and the list fits', async ({ page }) => {
  await signIn(page, LIVE.admin, 'ar')
  await page.setViewportSize({ width: 390, height: 760 })
  for (const path of ['/admin/products', '/admin/productInventory', '/admin/stock-in', '/admin/stock-out', '/admin/receivedFromMerchants']) {
    await page.goto(path)
    await bar(page).fill(`براد ${stamp}`)
    await expect(options(page), path).toHaveCount(1)
    const [box, field] = [(await page.locator('.suggest-list').boundingBox())!, (await page.locator('.suggest').boundingBox())!]
    expect(Math.abs(box.width - field.width), path).toBeLessThanOrEqual(1)
    expect(box.x, path).toBeGreaterThanOrEqual(0)
    expect(box.x + box.width, path).toBeLessThanOrEqual(390)
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), path).toBeLessThanOrEqual(0)
    await searchFor(bar(page), '')
  }
})

test('letters a phone keyboard has not finished yet are searched too', async ({ page }) => {
  await signIn(page, LIVE.admin)
  await page.goto('/admin/products')
  await expect(page.locator('.vr-group').first()).toBeVisible()
  await bar(page).focus()
  const keyboard = await page.context().newCDPSession(page)
  await keyboard.send('Input.imeSetComposition', { text: teapot, selectionStart: teapot.length, selectionEnd: teapot.length })
  await expect(options(page)).toHaveCount(1)
  await expect(options(page)).toContainText(teapot)
  await expect(bar(page)).toHaveValue(teapot)
})
