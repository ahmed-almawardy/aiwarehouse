/**
 * Every form says what is wrong under the field it is about, in red, with that field outlined in red; both go as soon as the
 * value is right (useFieldErrors). Sign-up and sign-in answers are mocked; the other forms run against the real stack.
 */
import { expect, test, type Locator, type Page } from '@playwright/test'
import { LIVE, searchFor, signIn, skipUnlessLive } from './helpers/live'

const DEV = process.env.E2E_DEV_EMAIL || ''
const stamp = Date.now().toString(36).toUpperCase()

/** The colour a theme token has on this page, as computed styles write it. */
const danger = (page: Page) => page.evaluate(() => {
  const probe = Object.assign(document.createElement('i'), { style: 'color: var(--danger)' })
  document.body.append(probe)
  const color = getComputedStyle(probe).color
  probe.remove()
  return color
})
/** The message is right under the field, red and named by it, and the outline (the field's, or its box's) is red. */
async function expectWrong(page: Page, input: Locator, text: string | RegExp) {
  await expect(input).toHaveAttribute('aria-invalid', 'true')
  const id = (await input.getAttribute('aria-describedby'))!.split(' ').at(-1)!
  const message = page.locator(`[id="${id}"]`)
  await expect(message).toHaveText(text)
  const red = await danger(page)
  await expect(message).toHaveCSS('color', red)
  const box = input.locator('xpath=ancestor-or-self::*[@data-field-box or @data-field][last()]')
  const outlined = await input.evaluate(element => element.closest('[data-field-box]') !== null)
    ? input.locator('xpath=ancestor::*[@data-field-box][1]') : box
  await expect(outlined).toHaveCSS('border-top-color', red)
  const [field, below] = [(await outlined.boundingBox())!, (await message.boundingBox())!]
  expect(below.y).toBeGreaterThanOrEqual(field.y + field.height - 1)
  expect(below.y - (field.y + field.height)).toBeLessThan(30)
}
async function expectRight(input: Locator) {
  await expect(input).toHaveAttribute('aria-invalid', 'false')
}
async function openAuth(page: Page, path: string, lang: 'ar' | 'en') {
  await page.context().addCookies([{ name: 'aiwarehouse_locale', value: lang, url: test.info().project.use.baseURL! }])
  await page.goto(path)
  await expect(page.locator('button[type=submit]')).toBeEnabled()
}

const WORDS = {
  ar: { required: 'الخانة دي مطلوبة.', short: 'كلمة السر لازم تكون 10 حروف على الأقل.', differ: 'كلمتين السر مش زي بعض. اكتبهم تاني.', email: 'اكتب إيميل صحيح، زي name@company.com.', phone: /رقم موبايل مصري/ },
  en: { required: 'This field is required.', short: 'The password needs at least 10 characters.', differ: 'The two passwords don’t match. Type them again.', email: 'Enter a valid email, such as name@company.com.', phone: /Egyptian mobile number/ },
}
for (const lang of ['ar', 'en'] as const) {
  test(`sign-up marks each wrong field and clears it once it is fixed (${lang})`, async ({ page }) => {
    let answer: { status: number; json: unknown } = { status: 409, json: { detail: 'An account with this email already exists.' } }
    let sent = 0
    await page.route('**/api/v1/auth/register', route => { sent++; return route.fulfill(answer) })
    await page.setViewportSize({ width: 320, height: 900 })
    await openAuth(page, '/register', lang)
    const words = WORDS[lang]
    const [phone, email, password, again] = ['#phone', '#email', '#password', '#confirm-password'].map(id => page.locator(id)) as [Locator, Locator, Locator, Locator]
    const messages = page.locator('.field-error')

    // Passing by an empty field says nothing; a wrong value is said once the field is left, not while it is typed.
    await phone.focus()
    await phone.press('Tab')
    await password.fill('12345')
    await expect(messages).toHaveCount(0)
    await password.press('Tab')
    await expectWrong(page, password, words.short)
    await expect(messages).toHaveCount(1)
    await password.press('End')
    await password.pressSequentially('67890') // fixed: gone while typing, without leaving it
    await expect(messages).toHaveCount(0)
    await expectRight(password)

    // Saving marks everything that is missing or wrong, and starts at the first.
    await email.fill('someone@company')
    await again.fill('something-else')
    await page.locator('button[type=submit]').click()
    await expectWrong(page, phone, words.required)
    await expectWrong(page, email, words.email)
    await expectWrong(page, again, words.differ)
    await expectRight(password)
    await expect(phone).toBeFocused()
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0)
    await phone.fill('0131234567')
    await expectWrong(page, phone, words.phone)
    await phone.fill('01012345678')
    await email.fill('used@example.com')
    await again.fill('1234567890')
    await expect(messages).toHaveCount(0)
    expect(sent).toBe(0)

    // What only the server knows goes under its field too, until that field changes.
    await page.locator('button[type=submit]').click()
    await expectWrong(page, email, /./)
    await expect(messages).toHaveCount(1)
    await email.fill('new@example.com')
    await expect(messages).toHaveCount(0)
    answer = { status: 422, json: { detail: [{ loc: ['body', 'email'], msg: 'not an email' }] } }
    await page.locator('button[type=submit]').click()
    await expectWrong(page, email, words.email)
    // About no field: at the bottom, and gone with the next change.
    answer = { status: 500, json: { detail: 'boom' } }
    await page.locator('button[type=submit]').click()
    await expect(page.locator('p.error')).toBeVisible()
    await expect(messages).toHaveCount(0)
    await email.fill('new2@example.com')
    await expect(page.locator('p.error')).toHaveCount(0)
    answer = { status: 201, json: { id: 'x' } }
    await page.locator('button[type=submit]').click()
    await expect(page.locator('.pending-approval')).toBeVisible()
  })
}

test('sign-in: what is missing, then a refused pair is red together until one of them changes', async ({ page }) => {
  await page.route('**/api/v1/auth/login', route => route.fulfill({ status: 401, json: { detail: 'Incorrect email or password' } }))
  await openAuth(page, '/login', 'en')
  const [email, password] = [page.locator('#email'), page.locator('#password')]
  await page.locator('button[type=submit]').click()
  await expectWrong(page, email, WORDS.en.required)
  await expectWrong(page, password, WORDS.en.required)
  await email.fill('someone@company.com')
  await password.fill('not-the-password')
  await expect(page.locator('.field-error')).toHaveCount(0)
  await page.locator('button[type=submit]').click()
  await expectWrong(page, password, /./)
  await expect(email).toHaveAttribute('aria-invalid', 'true')
  await expect(page.locator('.field-error')).toHaveCount(1) // written once
  await email.fill('someone.else@company.com')
  await expectRight(email)
  await expectRight(password)
})

test('leaving a wrong field by clicking a link below it still follows the link with that one click', async ({ page }) => {
  await openAuth(page, '/register', 'en')
  await page.locator('#email').fill('not-an-email')
  const link = (await page.getByRole('link', { name: 'Sign in' }).boundingBox())!
  await page.mouse.move(link.x + link.width / 2, link.y + link.height / 2)
  await page.mouse.down()
  await page.waitForTimeout(400) // a slow press: nothing moves under it
  await page.mouse.up()
  await expect(page).toHaveURL(/\/login/)
})

test.describe('signed in', () => {
  skipUnlessLive()

  test('a new merchant', async ({ page }) => {
    await signIn(page, LIVE.admin)
    await page.goto('/admin/merchants')
    await page.getByRole('button', { name: /Add merchant/ }).click()
    const dialog = page.getByRole('dialog', { name: /Add merchant/ })
    const [name, email] = [dialog.getByLabel(/^Merchant or platform name/), dialog.locator('input[type=email]')]
    await email.fill('nobody')
    await dialog.getByRole('button', { name: 'Save merchant' }).click()
    await expectWrong(page, name, WORDS.en.required)
    await expectWrong(page, email, WORDS.en.email)
    await expect(name).toBeFocused()
    await name.fill('A')
    await expectWrong(page, name, 'Write at least 2 characters.')
    await name.fill('Amazon Egypt')
    await email.fill('sales@company.localhost') // looks right here, refused by the server
    await expect(dialog.locator('.field-error')).toHaveCount(0)
    await dialog.getByRole('button', { name: 'Save merchant' }).click()
    await expectWrong(page, email, WORDS.en.email)
    await email.fill('')
    await dialog.getByRole('button', { name: 'Save merchant' }).click()
    await expectWrong(page, name, /already a merchant with this name/)
    await name.fill(`Never saved ${stamp}`)
    await expect(dialog.locator('.field-error')).toHaveCount(0)
    await dialog.getByRole('button', { name: 'Cancel' }).last().click()
    await page.getByRole('button', { name: /Add merchant/ }).click()
    await expect(dialog.locator('.field-error')).toHaveCount(0) // a form opened again starts clean
  })

  test('stock in and stock out', async ({ page }) => {
    await signIn(page, LIVE.admin)
    const api = process.env.E2E_API_BASE || 'http://127.0.0.1:8000'
    const merchants = await (await page.request.get(`${api}/api/v1/admin/merchants`)).json()
    const amazon = merchants.items.find((item: { name: string }) => item.name === 'Amazon Egypt')
    const title = `E2E Form errors ${stamp}`
    const form = new FormData()
    form.append('payload', JSON.stringify({
      name: title, name_ar: title, brand: 'E2E', category: 'Phones', description_ar: 'منتج', description_en: 'Product',
      variants: [{ price: '10.00', quantity: 5, color_name: 'Red', color_hex: '#ff0000', description_ar: 'وصف', description_en: 'About', photo_count: 1, merchant_skus: [{ merchant_id: amazon.id, sku: `FE-${stamp}` }] }],
    }))
    const photo = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==', 'base64')
    form.append('variant_photos', new Blob([photo], { type: 'image/png' }), 'v.png')
    const created = await page.request.post(`${api}/api/v1/products/inventory`, { multipart: form })
    expect(created.status(), await created.text()).toBe(201)

    const open = async (path: string) => {
      await page.goto(path)
      await searchFor(page.getByLabel('Search by name, brand, product code, barcode or number'), title)
      await page.locator('.so-product-row').filter({ hasText: title }).click()
      await page.locator('.so-color').filter({ hasText: 'Red' }).first().click()
    }
    await open('/admin/stock-in')
    await page.locator('.vs-modal').getByRole('button', { name: 'Add stock' }).click()
    const receive = page.getByRole('dialog', { name: 'Add stock to variant' })
    const [from, received, price] = [receive.getByLabel(/^Received from merchant/), receive.getByLabel(/^Quantity received/), receive.getByLabel(/^Unit price/)]
    await received.fill('0')
    await received.press('Tab')
    await expectWrong(page, received, 'Enter a whole quantity of 1 or more.')
    await price.fill('10.999')
    await receive.getByRole('button', { name: 'Add stock' }).click()
    await expectWrong(page, price, /Enter a price such as 1499/)
    await expect(received).toBeFocused()
    await received.fill('3')
    await price.fill('10.99')
    await expect(receive.locator('.field-error')).toHaveCount(0)
    await expectRight(from) // the only merchant is chosen already

    await open('/admin/stock-out')
    await page.locator('.vs-modal').getByRole('button', { name: /Withdraw/ }).first().click()
    const send = page.locator('.so-withdraw-modal')
    const [to, units] = [send.locator('.entity-autocomplete input'), send.locator('input[type=number]')]
    await units.fill('6')
    await send.locator('button[type=submit]').click()
    await expectWrong(page, to, 'Choose a merchant from the list.')
    await expectWrong(page, units, /between 1 and the available units/)
    await expect(to).toBeFocused()
    await units.fill('5')
    await expectRight(units)
    await to.fill('Amazon')
    await page.getByRole('option', { name: /Amazon Egypt/ }).first().click()
    await expect(send.locator('.field-error')).toHaveCount(0)
  })

  test('a call room, a store link, a product link and the report dates', async ({ page }) => {
    await signIn(page, LIVE.admin)
    await page.goto('/admin/productInventory')
    await page.getByRole('button', { name: 'Import from link' }).click()
    const importer = page.locator('.pi-box')
    const link = importer.locator('input[type=url]')
    await importer.locator('button[type=submit]').click()
    await expectWrong(page, link, 'Paste a product link from Amazon Egypt, Noon or Jumia Egypt.')
    await link.fill('https://www.amazon.eg/dp/B0H8QVNW89')
    await expectRight(link)
    await importer.getByRole('tab', { name: /Add store/ }).click()
    await importer.getByRole('button', { name: 'Start import' }).click()
    const store = importer.getByRole('textbox', { name: 'Store link 1' })
    await expectWrong(page, store, WORDS.en.required)
    await store.fill('https://www.amazon.eg/dp/B0H8QVNW89')
    await expectWrong(page, store, /not an Amazon or Noon store page/)
    await store.fill('https://www.amazon.eg/s?me=A1ZVRGNO5AYLOV')
    await expectRight(store)
    const dealer = importer.getByRole('combobox')
    await dealer.fill('')
    await importer.getByRole('button', { name: 'Start import' }).click()
    await expectWrong(page, dealer, WORDS.en.required)

    await page.goto('/admin/dashboard')
    const [first, last] = [page.locator('.analytics-field input[type=date]').first(), page.locator('.analytics-field input[type=date]').last()]
    await first.fill('2026-12-20')
    await last.fill('2026-12-10')
    await page.locator('.analytics-apply').click()
    await expectWrong(page, first, 'The start date must be before the end date.')
    await last.fill('2026-12-22')
    await expectRight(first)

    await page.getByRole('button', { name: 'Team chat' }).click()
    await page.getByRole('button', { name: 'Calls', exact: true }).click()
    await page.locator('.call-new').click()
    const room = page.locator('.call-form')
    await room.locator('button[type=submit]').click()
    const [name, password] = [room.locator('input').first(), room.locator('input').last()]
    await expectWrong(page, name, WORDS.en.required)
    await expectWrong(page, password, WORDS.en.required)
    await password.fill('123')
    await expectWrong(page, password, 'The password needs at least 4 characters.')
    await password.fill('1234')
    await name.fill('Room')
    await expect(room.locator('.field-error')).toHaveCount(0)
  })

  test('the user window, in Arabic on a small phone', async ({ page }) => {
    test.skip(!DEV, 'Set E2E_DEV_EMAIL')
    const received: string[] = []
    page.on('websocket', socket => socket.on('framereceived', ({ payload }) => { received.push(String(payload)) }))
    await signIn(page, DEV, 'ar')
    await page.setViewportSize({ width: 320, height: 800 })
    await page.goto('/admin/users')
    await page.getByRole('button', { name: 'إضافة مستخدم' }).click()
    const dialog = page.locator('dialog')
    const [email, phone, password, again] = ['email', 'phone', 'password', 'confirmation'].map(name => dialog.locator(`input[name=${name}]`)) as [Locator, Locator, Locator, Locator]
    await dialog.locator('button.primary').click()
    for (const input of [email, phone, password, again]) await expectWrong(page, input, WORDS.ar.required)
    await expect(email).toBeFocused()
    expect(await dialog.evaluate(element => element.scrollWidth - element.clientWidth)).toBeLessThanOrEqual(0)
    await email.fill(LIVE.admin) // taken
    await phone.fill(`012${String(Date.now()).slice(-8)}`)
    await password.fill('a-strong-password')
    await again.fill('a-strong-password')
    await expect(dialog.locator('.field-error')).toHaveCount(0)
    await dialog.locator('button.primary').click()
    await expectWrong(page, email, /./)
    await email.fill('other@company.localhost') // looks right here, refused by the server: it names the field, never the password
    await expect(dialog.locator('.field-error')).toHaveCount(0)
    await dialog.locator('button.primary').click()
    await expectWrong(page, email, WORDS.ar.email)
    expect(received.filter(text => text.includes('command_error')).length).toBeGreaterThan(1)
    expect(received.some(text => text.includes('a-strong-password'))).toBe(false)
    await email.fill('other@example.com')
    await expect(dialog.locator('.field-error')).toHaveCount(0)
  })
})
