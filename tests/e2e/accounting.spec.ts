/**
 * Accounting, end to end: a template whose columns are picked from a sample file, linked to a merchant (required), an
 * upload whose bad cells turn red, editing cells and columns in the sheet, Calc (profit or loss per product) and the
 * downloads. A marketplace's own report: accounting-marketplace.spec.ts.
 */
import { readFile } from 'node:fs/promises'
import { expect, test, type Page } from '@playwright/test'
import { LIVE, signIn, skipUnlessLive } from './helpers/live'

test.describe.configure({ mode: 'serial' })
skipUnlessLive()

const API = process.env.E2E_API_BASE || 'http://127.0.0.1:8000'
const stamp = Date.now().toString(36).toUpperCase()
const templateName = `E2E Amazon sales ${stamp}`
const sku = `ACC-${stamp}`
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==', 'base64')
const csv = (text: string, name: string) => ({ name, mimeType: 'text/csv', buffer: Buffer.from(text, 'utf-8') })

/** A product whose Amazon Egypt SKU the uploads use: 5 units of opening stock at 1000. */
async function createProduct(page: Page) {
  const merchants = await (await page.request.get(`${API}/api/v1/admin/merchants`)).json()
  const amazon = merchants.items.find((item: { name: string }) => item.name === 'Amazon Egypt')
  const payload = {
    name: `E2E Acc ${stamp}`, name_ar: `منتج حسابات ${stamp}`, brand: 'Samsung', category: 'Phones', description_ar: 'منتج اختبار الحسابات', description_en: 'Accounting e2e product', photo_count: 1,
    variants: [{ price: '1000.00', quantity: 5, color_name: 'أسود', color_hex: '#000000', description_ar: '١٢٨ جيجا', description_en: '128 GB', merchant_skus: [{ merchant_id: amazon.id, sku }], photo_count: 1 }],
  }
  const response = await page.request.post(`${API}/api/v1/products/inventory`, {
    multipart: {
      payload: JSON.stringify(payload),
      variant_photos: { name: 'v.png', mimeType: 'image/png', buffer: PNG },
    },
  })
  expect(response.status(), await response.text()).toBe(201)
}

async function openTemplate(page: Page) {
  await page.goto('/admin/accounting')
  await page.getByLabel('Search templates or merchants').fill(templateName)
  await page.getByRole('button', { name: `Open the template sheet: ${templateName}` }).click()
  await expect(page.locator('.sh-grid')).toBeVisible()
}

test('a template is read from a sample file and must be linked to a merchant', async ({ page }) => {
  await signIn(page, LIVE.admin)
  await createProduct(page)
  await page.goto('/admin/accounting')
  await page.getByRole('link', { name: 'New template' }).first().click()
  await expect(page).toHaveURL(/\/admin\/accounting\/new$/)

  // Everything is checked before the merchant is asked for.
  await page.getByRole('button', { name: 'Save template' }).click()
  await expect(page.getByRole('alert').filter({ hasText: 'Complete the highlighted fields.' })).toBeVisible()
  await expect(page.getByLabel('Template name *')).toBeFocused()
  await expect(page.getByLabel('Template name *')).toHaveAttribute('aria-invalid', 'true')
  await expect(page.getByRole('dialog')).toHaveCount(0)

  await page.getByLabel('Template name *').fill(templateName)
  await page.locator('.ac-file-btn input[type="file"]').setInputFiles(csv('Order Date,SKU,Qty,Unit Price,Fees,Last update\n2026-12-01,A,1,10,0,x\n', 'sample.csv'))
  // Its columns are offered with some of their values; the sample's rows are not wanted here.
  const columns = page.getByRole('dialog', { name: 'Pick the columns' })
  await expect(columns.getByRole('checkbox', { checked: true })).toHaveCount(7) // six columns, and "also add its rows"
  await columns.getByRole('checkbox', { name: 'Also add its rows (1) when the template is saved' }).uncheck()
  await columns.getByRole('button', { name: 'Add columns (6)' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'Columns added from sample.csv: 6.' })).toBeVisible()
  await expect(page.locator('.ac-pending')).toHaveCount(0)
  const rows = page.locator('.ac-col-row')
  await expect(rows).toHaveCount(6)
  // "...Date" becomes a date column with today as default; "Last update" stays text.
  await expect(rows.nth(0).getByLabel('Type')).toHaveValue('date')
  await expect(rows.nth(0).getByLabel('Default')).toHaveValue('today')
  await expect(rows.nth(5).getByLabel('Type')).toHaveValue('string')
  // New columns are required and nullable.
  await expect(rows.nth(1).getByRole('button', { name: 'Required' })).toHaveAttribute('aria-pressed', 'true')
  await expect(rows.nth(1).getByRole('button', { name: 'Nullable', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await rows.nth(1).getByRole('button', { name: 'Not nullable' }).click()
  // The sample's values told the types of the amounts.
  await expect(rows.nth(2).getByLabel('Type')).toHaveValue('integer')
  await expect(rows.nth(3).getByLabel('Type')).toHaveValue('decimal')
  await expect(rows.nth(4).getByLabel('Type')).toHaveValue('decimal')
  await rows.nth(4).getByRole('button', { name: 'Optional' }).click()
  // A first matching rule (the SKU column = a SKU we have) and the calculation columns were guessed.
  const matching = page.locator('[data-section="matching"]')
  await expect(matching.getByLabel('File column')).toHaveValue(/c\d+/)
  await expect(matching.getByLabel('File column').locator('option:checked')).toHaveText('B · SKU')
  await expect(matching.getByLabel('Product detail')).toHaveValue('any_sku')
  await expect(page.getByLabel('Selling price / revenue *').locator('option:checked')).toHaveText('D · Unit Price')
  await expect(page.locator('.ac-fees li')).toHaveText(['E · Fees'])
  await expect(page.getByRole('button', { name: 'Always deducted' })).toHaveAttribute('aria-pressed', 'true')

  await page.getByRole('button', { name: 'Save template' }).click()
  const picker = page.getByRole('dialog', { name: 'Link a merchant to the template' })
  await expect(picker).toBeVisible()
  await picker.getByRole('button', { name: 'Save and open' }).click()
  await expect(picker.getByRole('alert')).toHaveText('Choose a merchant to save the template.')
  await picker.locator('.entity-autocomplete input').fill('Amazon')
  await page.getByRole('option', { name: /Amazon Egypt/ }).first().click()
  await picker.getByRole('button', { name: 'Save and open' }).click()
  await expect(page).toHaveURL(/\/admin\/accounting\/[0-9a-f-]{36}$/)
  await expect(page.getByRole('status').filter({ hasText: `Template "${templateName}" was created.` })).toBeVisible()
  await expect(page.locator('.sp-chip').first()).toContainText('Amazon Egypt')
})

test('an upload marks bad cells red; cells and columns are edited in the sheet; Calc and downloads work', async ({ page }) => {
  await signIn(page, LIVE.admin)
  await openTemplate(page)
  await page.locator('.sp-upload input[type="file"]').setInputFiles(csv([
    'Order Date,SKU,Qty,Unit Price,Fees,Last update',
    `2026-12-01,${sku},2,1500,20,x`,
    `,${sku.toLowerCase()},1,1600,,x`,
    `2026-12-02,${sku},two,1500,,x`,
    `2026-12-03,UNKNOWN-${stamp},1,10,,x`,
  ].join('\n'), 'december.csv'))
  await expect(page.getByRole('status').filter({ hasText: '4 rows added from december.csv.' })).toBeVisible()
  await expect(page.getByRole('status').filter({ hasText: '1 rows break a column rule' })).toBeVisible()
  const problems = page.locator('.sp-problems')
  await expect(problems).toContainText('1 rows with problems')
  const bad = page.locator('td[aria-invalid="true"]')
  await expect(bad).toHaveCount(1)
  await expect(bad).toHaveAttribute('title', 'Not a whole number.')
  // An empty date got today's date.
  const today = new Date()
  const iso = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`
  await expect(page.locator('td[data-cell="1:0"]')).toHaveText(iso)

  // Fix the bad cell: type over it and press Enter.
  await bad.click()
  await expect(page.locator('.sh-ref')).toHaveText('C3')
  await expect(page.locator('.sh-bar-problem')).toHaveText('Not a whole number.')
  await page.keyboard.type('2')
  await page.keyboard.press('Enter')
  await expect(page.locator('td[aria-invalid="true"]')).toHaveCount(0)
  await expect(problems).toHaveCount(0)
  await expect(page.locator('.sh-ref')).toHaveText('C4') // Enter moves down

  // Column settings from its header: Fees not nullable -> its empty cells turn red; back to nullable.
  await page.getByRole('button', { name: 'Column settings: Fees' }).click()
  const menu = page.getByRole('dialog', { name: 'Column settings' })
  await menu.getByRole('button', { name: 'Not nullable' }).click()
  await menu.getByRole('button', { name: 'Apply' }).click()
  await expect(menu).toHaveCount(0)
  await expect(page.locator('td[aria-invalid="true"]')).toHaveCount(3)
  await page.getByRole('button', { name: 'Column settings: Fees' }).click()
  await menu.getByRole('button', { name: 'Nullable', exact: true }).click()
  await menu.getByRole('button', { name: 'Apply' }).click()
  await expect(page.locator('td[aria-invalid="true"]')).toHaveCount(0)

  // Calc: 5 units sold (1500×2 + 1600 + 1500×2 = 7600), cost from Stock In 5 × 1000, fees 20.
  await page.getByRole('button', { name: 'Calc' }).click()
  const panel = page.getByRole('dialog', { name: 'Profit or loss by product' })
  const row = panel.locator('.ac-calc-row').filter({ hasText: `E2E Acc ${stamp}` })
  await expect(row).toContainText('7,600.00')
  await expect(row).toContainText('5,000.00')
  await expect(row.locator('.ac-calc-profit')).toContainText('2,580.00')
  await expect(row.locator('.pp input')).toHaveValue('1000.00') // from Stock In
  await expect(panel.locator('.cr-unlinked')).toContainText('SKUs not linked to a product: 1')
  const calcFile = page.waitForEvent('download')
  await panel.getByRole('button', { name: 'Calc result (.xlsx)' }).click()
  expect((await calcFile).suggestedFilename()).toBe(`${templateName} - Profit.xlsx`)
  await panel.getByRole('button', { name: 'Close' }).click()

  const sheetFile = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Download' }).click()
  await page.getByRole('menuitem', { name: 'Sheet data (.xlsx)' }).click()
  expect((await sheetFile).suggestedFilename()).toBe(`${templateName}.xlsx`)
})

test('the sheet and its settings in Arabic; the merchant can be changed', async ({ page }) => {
  await signIn(page, LIVE.admin, 'ar')
  await page.goto('/admin/accounting')
  await page.getByLabel('دوّر على قالب أو تاجر').fill(templateName)
  await page.getByRole('button', { name: `افتح شيت القالب: ${templateName}` }).click()
  await expect(page.getByRole('button', { name: 'احسب' })).toBeVisible()
  await page.getByRole('button', { name: 'إعدادات القالب' }).click()
  const settings = page.getByRole('dialog', { name: 'إعدادات القالب' })
  await settings.getByRole('button', { name: 'غيّر التاجر' }).click()
  const picker = page.getByRole('dialog', { name: 'اربط تاجر بالقالب' })
  await picker.locator('.entity-autocomplete input').fill('')
  await page.keyboard.press('Escape') // closes the merchant list, not the window
  await expect(picker).toBeVisible()
  await picker.getByRole('button', { name: 'طبّق' }).click()
  await expect(picker.getByRole('alert')).toHaveText('اختار تاجر علشان تحفظ القالب.')
  await picker.getByRole('button', { name: 'إلغاء' }).click()
  await settings.getByRole('button', { name: 'إلغاء' }).click()
  expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)).toBe(false)

  // Round trip: the Arabic sheet download (.xlsx written by the compiled kernel) uploads back through the .xlsx scan.
  const sheetFile = page.waitForEvent('download')
  await page.getByRole('button', { name: 'نزّل' }).click()
  await page.getByRole('menuitem', { name: 'بيانات الشيت (.xlsx)' }).click()
  const download = await sheetFile
  expect(download.suggestedFilename()).toBe(`${templateName}.xlsx`)
  const buffer = await readFile(await download.path())
  await page.locator('.sp-upload input[type="file"]').setInputFiles({
    name: 'roundtrip.xlsx', mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', buffer,
  })
  // The same rows again: asked about, then added because the person says so.
  const again = page.getByRole('alertdialog', { name: 'فيه صفوف موجودة في الشيت قبل كده' })
  await expect(again).toContainText('كل صفوف roundtrip.xlsx (4) موجودة في الشيت قبل كده.')
  await again.getByRole('button', { name: 'ضيف كل الصفوف' }).click()
  await expect(page.getByRole('status').filter({ hasText: 'اتضاف 4 صف من roundtrip.xlsx.' })).toBeVisible()
  await expect(page.locator('.sp-chip').filter({ hasText: '8 صف' })).toBeVisible()
  await expect(page.locator('td[aria-invalid="true"]')).toHaveCount(0)
})

test('only Admin and Dev see Accounting', async ({ page }) => {
  test.skip(!LIVE.moderator, 'Set E2E_MODERATOR_EMAIL')
  await signIn(page, LIVE.moderator)
  await expect(page.getByRole('link', { name: 'Accounting' })).toHaveCount(0)
  await page.goto('/admin/accounting')
  await expect(page.getByText('You do not have access to this page.').or(page.locator('.admin-state-card'))).toBeVisible()
})
