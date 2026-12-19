/**
 * Import from your browser ("Send to AI Warehouse"): the store refuses the server (a robot check for a cloud server's
 * address), so the person's own browser reads the product page. amazon.eg is served by the test (context.route) with the
 * fixture pages of backend/tests/test_product_import.py; the bookmark, the messages between the tabs, the uploads and the
 * API reading the pages are real.
 */
import { readFileSync } from 'node:fs'
import { expect, test, type BrowserContext, type Page } from '@playwright/test'
import { LIVE, signIn, skipUnlessLive } from './helpers/live'

skipUnlessLive()
test.describe.configure({ mode: 'serial' })

const API = 'http://127.0.0.1:8000'
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==', 'base64')
const MP4 = Buffer.concat([Buffer.from([0, 0, 0, 24]), Buffer.from('ftypmp42'), Buffer.alloc(64)])
const PRODUCT = 'https://www.amazon.eg/dp/B0H8QVNW89'
const cors = { 'access-control-allow-origin': 'http://127.0.0.1:3000', 'access-control-allow-credentials': 'true', 'access-control-allow-headers': 'content-type', 'access-control-allow-methods': 'GET, POST, OPTIONS' }
const fixture = (name: string) => readFileSync(new URL(`./fixtures/${name}`, import.meta.url), 'utf8')

/** amazon.eg as the person's browser sees it; the Arabic page wants a robot check from a visitor without cookies. */
async function serveStore(context: BrowserContext) {
  const seen: string[] = []
  await context.addCookies([{ name: 'session-id', value: 'e2e', domain: 'www.amazon.eg', path: '/', secure: true }])
  await context.route('https://www.amazon.eg/**', async route => {
    const url = new URL(route.request().url())
    const asin = url.pathname.match(/\/dp\/([A-Z0-9]{10})/)?.[1] ?? ''
    const language = url.pathname.startsWith('/-/ar/') ? 'ar' : 'en'
    const cookies = Boolean((await route.request().allHeaders()).cookie)
    if (route.request().resourceType() === 'fetch') seen.push(`${language} ${asin}${cookies ? ' with cookies' : ''}`) // the importer's reads
    if (language === 'ar' && !cookies) return route.fulfill({ contentType: 'text/html', body: fixture('amazon-captcha.html') })
    try {
      return await route.fulfill({ contentType: 'text/html; charset=utf-8', body: fixture(`amazon-${language}-${asin}.html`) })
    } catch {
      return route.fulfill({ status: 404, body: '' })
    }
  })
  // Photos and videos: the API's download fails (as for a refused server), the store's image host allows the browser.
  await context.route('https://m.media-amazon.com/**', route => route.fulfill(route.request().url().endsWith('.mp4')
    ? { headers: { 'access-control-allow-origin': '*', 'content-type': 'video/mp4' }, body: MP4 }
    : { headers: { 'access-control-allow-origin': '*', 'content-type': 'image/png' }, body: PNG }))
  await context.route(url => url.href.startsWith(`${API}/api/v1/product-import`) && !url.pathname.endsWith('/pages'), route => {
    if (route.request().method() === 'OPTIONS') return route.fulfill({ status: 204, headers: cors })
    return route.fulfill({ status: 502, headers: cors, json: { detail: { reason: 'store_blocked', message: 'www.amazon.eg refused the request (HTTP 200, captcha).' } } })
  })
  return seen
}

/** What clicking the bookmark does: run it on the store page (as a click, like a bookmark). */
async function clickBookmark(store: Page, href: string) {
  await store.evaluate(code => {
    const link = Object.assign(document.createElement('a'), { href: code, id: 'e2e-bookmark', textContent: 'bookmark' })
    document.body.prepend(link)
  }, href)
  await store.locator('#e2e-bookmark').click()
}

test('a store that refuses the server is imported through the person’s browser', async ({ page, context }) => {
  test.setTimeout(120_000)
  await signIn(page, LIVE.admin)
  const seen = await serveStore(context)
  await page.goto('/admin/productInventory')
  await page.getByRole('button', { name: 'Import from link' }).click()
  const importer = page.getByRole('dialog', { name: 'Import a product from a link' })
  await importer.getByLabel('Product link').fill(PRODUCT)
  await importer.getByRole('button', { name: 'Import', exact: true }).click()
  await expect(importer.getByRole('alert')).toContainText('The store didn’t show the product to our server')

  const section = importer.getByRole('region', { name: 'Import from your browser' })
  await expect(section).toContainText('The store didn’t let our server open this page, but it will open it for you.')
  const bookmark = section.getByRole('link', { name: 'Send to AI Warehouse' })
  const href = (await bookmark.getAttribute('href'))!
  expect(href).toMatch(/^javascript:/)
  await bookmark.click() // only explains: the bookmark is dragged, not clicked here
  await expect(section).toContainText('Drag the button to the bookmarks bar')
  await page.screenshot({ path: test.info().outputPath('browser-import-en.png') })

  const [store] = await Promise.all([page.waitForEvent('popup'), section.getByRole('button', { name: 'Open the product page' }).click()])
  await store.waitForLoadState()
  await expect(section.getByRole('status')).toContainText('Waiting for the product page')
  await clickBookmark(store, href)

  const dialog = page.getByRole('dialog', { name: 'Add product' })
  await expect(dialog).toBeVisible({ timeout: 60_000 })
  await expect(dialog.getByLabel('Title (English) *')).toHaveValue('Lingerie Storage Box with 24 Compartments')
  await expect(dialog.getByLabel('Title (Arabic) *')).toHaveValue('صندوق تخزين الملابس الداخلية ٢٤ جيب')
  await expect(dialog.getByLabel('Category *')).toHaveValue('Lingerie Organisers') // the store's breadcrumb
  await expect(dialog.locator('.inv-imported')).toContainText('Imported from Amazon.')
  await expect(dialog.getByRole('tab', { name: 'Variant 1' }).locator('img')).toBeVisible() // photos came straight from the store's image host
  await dialog.getByRole('tab', { name: 'Variant 2' }).click()
  await expect(dialog.getByLabel(/^Price/)).toHaveValue('349.50')
  await expect(store.getByRole('status')).toHaveText('Done! Go back to the AI Warehouse tab — the product is waiting for you there.')
  await store.screenshot({ path: test.info().outputPath('store-page-done.png') })
  // Without the person's store cookies first; the page that wanted a robot check was read again with them.
  expect(seen.sort()).toEqual(['ar B0H8QVNW89', 'ar B0H8QVNW89 with cookies', 'en B0H8QVNW89', 'en B0H8QVNW90'])
})

test('in Arabic: a bookmark on a store page that AI Warehouse did not open opens AI Warehouse itself', async ({ page, context }) => {
  test.setTimeout(120_000)
  await signIn(page, LIVE.admin, 'ar')
  await serveStore(context)
  await page.goto('/admin/productInventory')
  await page.getByRole('button', { name: 'استورد من رابط' }).click()
  const importer = page.getByRole('dialog', { name: 'استورد منتج من رابط' })
  await importer.getByRole('button', { name: 'المتجر مش راضي يفتح لسيرفرنا؟ استورد من المتصفح بتاعك' }).click()
  const section = importer.getByRole('region', { name: 'استورد من المتصفح بتاعك' })
  await expect(section).toContainText('مرة واحدة بس: اسحب الزرار ده وحطه في شريط العلامات')
  const href = (await section.getByRole('link', { name: 'ابعت لـ AI Warehouse' }).getAttribute('href'))!
  await page.screenshot({ path: test.info().outputPath('browser-import-ar.png') })
  await page.close()

  const store = await context.newPage()
  await store.goto(PRODUCT)
  const [app] = await Promise.all([context.waitForEvent('page'), clickBookmark(store, href)])
  await expect(store.getByRole('status')).toBeVisible()
  const dialog = app.getByRole('dialog', { name: 'ضيف منتج' })
  await expect(dialog).toBeVisible({ timeout: 60_000 })
  await expect(app.locator('html')).toHaveAttribute('dir', 'rtl')
  await expect(dialog.getByLabel('اسم المنتج بالإنجليزي *')).toHaveValue('Lingerie Storage Box with 24 Compartments')
  expect(new URL(app.url()).searchParams.has('import')).toBe(false)
  await expect(store.getByRole('status')).toHaveText('خلصنا! ارجع لصفحة AI Warehouse، المنتج مستنيك هناك.')
  await app.screenshot({ path: test.info().outputPath('browser-import-ar-done.png') })
})

test('the bookmark only talks to AI Warehouse, and AI Warehouse only to the stores', async ({ page, context }) => {
  await signIn(page, LIVE.admin)
  await serveStore(context)
  await page.goto('/admin/productInventory')
  await page.getByRole('button', { name: 'Import from link' }).click()
  // A page that is not one of the stores cannot start an import.
  await page.evaluate(() => window.postMessage({ type: 'aiwh:hello', url: 'https://www.amazon.eg/dp/B0H8QVNW89', run: 'x' }, '*'))
  await page.waitForTimeout(500)
  await expect(page.getByRole('dialog', { name: 'Import a product from a link' }).getByRole('progressbar')).toHaveCount(0)
  await expect(page.getByRole('dialog', { name: 'Add product' })).toHaveCount(0)
})
