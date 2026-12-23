/**
 * Accounting with a marketplace's own report, end to end: Amazon's transactions file as it is downloaded (notes above
 * the header, UTC times, one signed column per fee). Its useful columns are ticked, its rows come with the template, the
 * seller's SKUs are linked to products once, purchase prices are typed in the result, and commission and tax follow, for
 * a month or for all. Uploading the report again asks first. Order numbers, SKUs and titles are made up.
 */
import { expect, test, type Locator, type Page } from '@playwright/test'
import { LIVE, signIn, skipUnlessLive } from './helpers/live'

test.describe.configure({ mode: 'serial' })
skipUnlessLive()

const API = process.env.E2E_API_BASE || 'http://127.0.0.1:8000'
const stamp = Date.now().toString(36).toUpperCase()
const templateName = `E2E Amazon report ${stamp}`
const cable = `E2E Silicone Charging Cable ${stamp}`
const mug = `E2E Mug Shelf ${stamp}`
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==', 'base64')

const HEADER = ['date/time', 'settlement id', 'type', 'order id', 'sku', 'description', 'quantity', 'marketplace', 'fulfillment', 'order city', 'order state',
  'order postal', 'product sales', 'shipping credits', 'promotional rebates', 'selling fees', 'fba fees', 'other transaction fees', 'other', 'total',
  'Transaction Status', 'Transaction Release Date']
const quoted = (value: string | number) => `"${String(value).replaceAll('"', '""')}"`
const line = (when: string, type: string, order: string, sku: string, title: string, quantity: number | '', amounts: Array<string | number>) =>
  [when, '281', type, order, sku, title, quantity, 'amazon.eg', 'Amazon', 'Cairo', 'القاهرة', '', ...amounts, 'Released', '']
const report = [
  [quoted('Includes Amazon Marketplace, Fulfillment by Amazon (FBA), and Amazon Webstore transactions')],
  [quoted('All amounts in local currency, unless specified')],
  HEADER.map(quoted),
  // 31 October 10 pm UTC is 1 November in Cairo; the second one is still October.
  ...[
    line('31 Oct 2026 10:02:03 PM UTC', 'Order', `1-${stamp}`, `CBL-${stamp}-BLK`, `${cable}, 1.5" plug, Black`, 2, ['400', '6.67', '-6.67', '-59.28', '-46.74', '0', '0', '293.98']),
    line('31 Oct 2026 1:00:00 PM UTC', 'Order', `2-${stamp}`, `CBL-${stamp}-BLU`, `${cable}, 1.5" plug, Blue`, 1, ['200', '0', '0', '-29.64', '-23.37', '0', '2.4', '149.39']),
    line('5 Nov 2026 9:00:00 AM UTC', 'Order', `3-${stamp}`, `MUG-${stamp}`, mug, 1, ['88', '0', '0', '-13.04', '-23.37', '0', '0', '51.59']),
    line('8 Nov 2026 9:00:00 AM UTC', 'Service Fee', '', '', 'Cost of Advertising', '', ['0', '0', '0', '0', '0', '0', '-20', '-20']),
  ].map(row => row.map(quoted)),
].map(row => row.join(',')).join('\r\n')
const file = { name: 'transactions.csv', mimeType: 'text/csv', buffer: Buffer.from(`\ufeff${report}\r\n`, 'utf-8') }

/** A product as it is imported from its Amazon page: the SKU of each colour is its ASIN, its price the store's. */
async function createProduct(page: Page, name: string, name_ar: string, looks: Array<[string, string, string]>) {
  const merchants = await (await page.request.get(`${API}/api/v1/admin/merchants`)).json()
  const amazon = merchants.items.find((item: { name: string }) => item.name === 'Amazon Egypt')
  const form = new FormData()
  form.append('payload', JSON.stringify({
    name, name_ar, brand: '', category: 'Home', description_ar: 'منتج اختبار', description_en: 'Accounting e2e product', photo_count: 1,
    variants: looks.map(([sku, color_name, color_hex]) => ({
      price: '200.00', quantity: 1, color_name, color_hex, description_ar: 'نوع', description_en: 'variant', merchant_skus: [{ merchant_id: amazon.id, sku }], photo_count: 1,
    })),
  }))
  for (let index = 0; index < looks.length; index++) form.append('variant_photos', new Blob([PNG], { type: 'image/png' }), 'v.png')
  const response = await page.request.post(`${API}/api/v1/products/inventory`, { multipart: form })
  expect(response.status(), await response.text()).toBe(201)
}
const asin = (letter: string) => `B0${stamp.slice(-7).padStart(7, '0')}${letter}`
const sum = (panel: Locator, key: string) => panel.locator(`.cr-sum .${key} dd`)

async function openSheet(page: Page, search: string, open: string) {
  await page.goto('/admin/accounting')
  await page.getByLabel(search).fill(templateName)
  await page.getByRole('button', { name: `${open}: ${templateName}` }).click()
  await expect(page.locator('.sh-grid')).toBeVisible()
}

test('a report is picked from as it is downloaded, and its rows come with the template', async ({ page }) => {
  await signIn(page, LIVE.admin)
  await createProduct(page, cable, `كابل شحن سيليكون ${stamp}`, [[asin('A'), 'Black', '#000000'], [asin('B'), 'Blue', '#2244cc']])
  await createProduct(page, mug, `رف أكواب ${stamp}`, [[asin('C'), 'White', '#ffffff']])
  await page.goto('/admin/accounting/new')
  await page.getByLabel('Template name *').fill(templateName)
  await page.locator('.ac-file-btn input[type="file"]').setInputFiles(file)
  const columns = page.getByRole('dialog', { name: 'Pick the columns' })
  await expect(columns).toContainText('transactions.csv (columns: 22, rows: 4)') // the header is found under the notes
  for (const name of ['marketplace', 'fulfillment', 'order city', 'order state', 'order postal', 'Transaction Status', 'Transaction Release Date'])
    await expect(columns.getByRole('checkbox', { name })).not.toBeChecked()
  await columns.getByRole('button', { name: 'Add columns (15)' }).click()
  await expect(page.locator('.ac-pending')).toContainText('The rows of transactions.csv (4) are added when you save the template.')

  // What each column is for was guessed: every fee and credit with its sign, the total to check against.
  await expect(page.locator('.ac-fees li')).toHaveCount(6)
  await expect(page.getByRole('button', { name: 'With their sign in the file' })).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByLabel('Total in the file').locator('option:checked')).toHaveText('O · total')
  await expect(page.getByRole('group', { name: 'Selling price / revenue' }).getByRole('button', { name: 'line total' })).toHaveAttribute('aria-pressed', 'true')
  await page.getByLabel('Commission %').fill('110')
  await page.getByRole('button', { name: 'Save template' }).click()
  await expect(page.getByText('Type a number from 0 to 100.')).toBeVisible()
  await page.getByLabel('Commission %').fill('10')
  await page.getByLabel('Tax %').fill('14')
  await page.getByRole('button', { name: 'Save template' }).click()
  const picker = page.getByRole('dialog', { name: 'Link a merchant to the template' })
  await picker.locator('.entity-autocomplete input').fill('Amazon')
  await page.getByRole('option', { name: /Amazon Egypt/ }).first().click()
  await picker.getByRole('button', { name: 'Save and open' }).click()
  await expect(page.getByRole('status').filter({ hasText: '4 rows added from transactions.csv.' })).toBeVisible()
  await expect(page.locator('td[data-cell="0:0"]')).toHaveText('2026-11-01 00:02:03') // local time
  await expect(page.locator('td[aria-invalid="true"]')).toHaveCount(0)
})

test('its SKUs are linked once, prices are typed in the result, month by month', async ({ page }) => {
  test.setTimeout(90_000) // the whole monthly routine, in one go
  await signIn(page, LIVE.admin)
  await openSheet(page, 'Search templates or merchants', 'Open the template sheet')
  await page.getByRole('button', { name: 'Calc' }).click()
  const panel = page.getByRole('dialog', { name: 'Profit or loss by product' })
  await expect(panel.locator('.cr-unlinked')).toContainText('SKUs not linked to a product: 3')
  await expect(panel.locator('.cr-unlinked')).toContainText('(3, net sales EGP 494.96)')
  await panel.getByRole('button', { name: 'Link SKUs' }).click()
  const linking = page.getByRole('dialog', { name: "Link the file's SKUs to your products" })
  await expect(linking.locator('.lk-sku strong')).toHaveText(`CBL-${stamp}-BLK`) // the largest sales first
  await linking.getByRole('button', { name: `This one: ${cable} Black` }).click()
  await expect(linking.getByRole('status')).toContainText(`CBL-${stamp}-BLK is ${cable} · Black now.`)
  await expect(linking.locator('.lk-sku strong')).toHaveText(`CBL-${stamp}-BLU`)
  await linking.getByRole('button', { name: `This one: ${cable} Blue` }).click()
  // The wrong one by mistake: undone, then found by its ASIN.
  await expect(linking.locator('.lk-sku strong')).toHaveText(`MUG-${stamp}`)
  await linking.getByRole('button', { name: 'Undo' }).click()
  await expect(linking.locator('.lk-sku strong')).toHaveText(`CBL-${stamp}-BLU`)
  await linking.getByLabel('Search by name, SKU, ASIN or barcode').fill(asin('B').toLowerCase())
  await expect(linking.locator('.lk-options li')).toHaveCount(1)
  await linking.getByRole('button', { name: `This one: ${cable} Blue` }).click()
  await expect(linking.locator('.lk-sku strong')).toHaveText(`MUG-${stamp}`)
  await linking.getByRole('button', { name: new RegExp(`This one: ${mug}`) }).click()
  await expect(linking).toContainText('Every SKU is linked.')
  await page.keyboard.press('Escape') // closes this window, not the result
  await expect(linking).toHaveCount(0)

  // Sales 688 - fees 193.04 = 494.96, what the file says was paid; the advertising is no product's.
  await expect(sum(panel, 'net_sales')).toHaveText('EGP 494.96')
  await expect(panel.locator('.cr-ok')).toContainText('The result matches “total” in the file: EGP 494.96.')
  await expect(panel.locator('.cr-charges')).toContainText('Cost of Advertising')
  await expect(panel.locator('.cr-table tbody')).toHaveCount(2)

  // Typed for November only: October keeps its Stock In price (200), and the arrow goes back to it for both.
  await expect(sum(panel, 'cost')).toHaveText('EGP 800.00')
  const price = panel.locator('.ac-calc-row').filter({ hasText: cable }).locator('.pp')
  const back = price.getByRole('button', { name: `Back to the Stock In price: ${cable}` })
  await expect(back).toHaveCount(0)
  await panel.getByRole('button', { name: 'Nov 2026' }).click()
  await expect(sum(panel, 'net_sales')).toHaveText('EGP 345.57')
  await price.getByRole('textbox').fill('60')
  await price.getByRole('textbox').press('Enter')
  await expect(sum(panel, 'cost')).toHaveText('EGP 320.00')
  await panel.getByRole('button', { name: 'All months' }).click()
  await expect(sum(panel, 'cost')).toHaveText('EGP 520.00')
  await back.click()
  await expect(sum(panel, 'cost')).toHaveText('EGP 800.00')
  await expect(back).toHaveCount(0)

  // Prices by keyboard: type, Enter, type, Enter. 3 cables at 50 and a shelf at 20.
  const prices = panel.locator('.ac-calc-row .pp input')
  await prices.first().click()
  await page.keyboard.type('50')
  await page.keyboard.press('Enter')
  await page.keyboard.type('20')
  await page.keyboard.press('Enter')
  await expect(panel.locator('.pp-tag').filter({ hasText: 'Typed' })).toHaveCount(2)
  await expect(sum(panel, 'cost')).toHaveText('EGP 170.00')
  // Commission: 10% of the net sales, 44.34 + 5.16; tax: 14% of the sales less the purchase, (600 - 150) and (88 - 20).
  await expect(sum(panel, 'commission')).toHaveText('EGP 49.50')
  await expect(sum(panel, 'tax')).toHaveText('EGP 72.52')
  await expect(sum(panel, 'profit')).toHaveText('EGP 202.94')
  await expect(panel.locator('.cr-after')).toContainText('EGP 182.94') // less the advertising

  // November alone; a price typed there leaves October as it was.
  await panel.getByRole('button', { name: 'Nov 2026' }).click()
  await expect(sum(panel, 'net_sales')).toHaveText('EGP 345.57')
  await prices.first().click()
  await page.keyboard.type('60')
  await page.keyboard.press('Enter')
  await expect(sum(panel, 'cost')).toHaveText('EGP 140.00')
  await panel.getByRole('button', { name: 'Oct 2026' }).click()
  await expect(sum(panel, 'net_sales')).toHaveText('EGP 149.39')
  await expect(sum(panel, 'cost')).toHaveText('EGP 50.00')
  await panel.getByRole('button', { name: 'All months' }).click()
  await expect(sum(panel, 'cost')).toHaveText('EGP 190.00')
  await expect(prices.first()).toBeDisabled() // two prices: a month is chosen to change one
  await panel.getByRole('button', { name: `SKUs of ${cable}` }).click()
  await expect(panel.locator('.ac-calc-line')).toHaveCount(2)

  // The settings opened from the result go back to it: Escape closes them, not the result.
  await panel.getByRole('button', { name: 'Template settings' }).click()
  const settings = page.getByRole('dialog', { name: 'Template settings' })
  await expect(settings.getByLabel('Template name *')).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(settings).toHaveCount(0)
  await expect(sum(panel, 'cost')).toHaveText('EGP 190.00')

  const download = page.waitForEvent('download')
  await panel.getByRole('button', { name: 'Nov 2026' }).click()
  await expect(sum(panel, 'net_sales')).toHaveText('EGP 345.57')
  await panel.getByRole('button', { name: 'Calc result (.xlsx)' }).click()
  expect((await download).suggestedFilename()).toBe(`${templateName} - Profit 2026-11.xlsx`)
  await panel.getByRole('button', { name: 'Close' }).click()

  // The same report again is not counted twice.
  await page.locator('.sp-upload input[type="file"]').setInputFiles(file)
  const again = page.getByRole('alertdialog', { name: 'Some rows are in the sheet already' })
  await expect(again).toContainText('Every row of transactions.csv (4) is in the sheet already.')
  await again.getByRole('button', { name: 'Add nothing' }).click()
  await expect(page.locator('.sp-chip').filter({ hasText: '4 rows' })).toBeVisible()
})

test('the result in Arabic, on a computer and on a phone', async ({ page }) => {
  await signIn(page, LIVE.admin, 'ar')
  await openSheet(page, 'دوّر على قالب أو تاجر', 'افتح شيت القالب')
  await page.getByRole('button', { name: 'احسب' }).click()
  const panel = page.getByRole('dialog', { name: 'الربح أو الخسارة لكل منتج' })
  await panel.getByRole('button', { name: 'كل الشهور' }).click()
  await expect(sum(panel, 'net_sales')).toContainText('494.96')
  await expect(panel.locator('.ac-calc-row').filter({ hasText: `كابل شحن سيليكون ${stamp}` })).toContainText('443.37')
  await expect(panel.locator('.cr-ok')).toContainText('النتيجة مطابقة لعمود «total» في الملف')
  for (const [width, height] of [[1280, 800], [768, 1000], [390, 844]] as const) {
    await page.setViewportSize({ width, height })
    // Every amount is on the screen: a table where it fits, a card per product where it does not.
    const profit = panel.locator('.ac-calc-row .ac-calc-profit').first()
    await profit.scrollIntoViewIfNeeded()
    const box = (await profit.boundingBox())!
    expect(box.x >= 0 && box.x + box.width <= width, `the profit is in view at ${width}px`).toBe(true)
    expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)).toBe(false)
  }
  await page.keyboard.press('Escape')
  await expect(panel).toHaveCount(0)
})
