/** Sign-up: Egypt's flag and +2 are fixed beside the mobile number and always sent with it. The server is mocked. */
import { expect, test, type Page } from '@playwright/test'

async function open(page: Page, lang: 'ar' | 'en') {
  const sent: Array<Record<string, string>> = []
  await page.route('**/api/v1/auth/register', route => {
    sent.push(route.request().postDataJSON())
    return route.fulfill({ status: 201, json: { id: 'x', email: 'new@example.test', role: 'normal' } })
  })
  await page.context().addCookies([{ name: 'aiwarehouse_locale', value: lang, url: test.info().project.use.baseURL! }])
  await page.goto('/register')
  await page.waitForFunction(() => Boolean((document.querySelector('#__nuxt') as unknown as { __vue_app__?: unknown })?.__vue_app__))
  return sent
}
async function rest(page: Page) {
  await page.locator('#email').fill('new@example.test')
  await page.locator('#password').fill('a-strong-password')
  await page.locator('#confirm-password').fill('a-strong-password')
}

for (const lang of ['ar', 'en'] as const) {
  test(`+2 with the flag is fixed and sent with the number (${lang})`, async ({ page }) => {
    const sent = await open(page, lang)
    const phone = page.locator('#phone')
    const code = page.locator('.phone-code')
    await expect(code).toHaveText('+2')
    await expect(code.getByRole('img', { name: lang === 'ar' ? 'مصر' : 'Egypt' })).toBeVisible()
    expect(await code.evaluate(element => element.matches('input, [contenteditable]') || element.querySelector('input') !== null)).toBe(false)
    // Before the number in both languages, and inside the box.
    const [flag, input] = [await code.boundingBox(), await phone.boundingBox()]
    expect(flag!.x + flag!.width).toBeLessThanOrEqual(input!.x)

    await phone.pressSequentially('01012345678')
    await phone.press('ControlOrMeta+a')
    await phone.press('Delete')
    await expect(phone).toHaveValue('')
    await expect(code).toHaveText('+2')
    await phone.pressSequentially('0101 234-56789') // spaces, dashes and a twelfth digit are left out
    await expect(phone).toHaveValue('01012345678')
    await rest(page)
    await page.locator('button[type=submit]').click()
    await expect(page.locator('.pending-approval')).toBeVisible()
    expect(sent).toEqual([{ phone: '+201012345678', email: 'new@example.test', password: 'a-strong-password' }])
  })
}

test('a number with its country code becomes the same eleven digits; a wrong one is not sent', async ({ page }) => {
  const sent = await open(page, 'en')
  const phone = page.locator('#phone')
  for (const text of ['+201234567890', '+20 123 456 7890', '00201234567890', '201234567890', '+2 012 3456 7890', '1234567890', '٠١٢٣٤٥٦٧٨٩٠']) {
    await phone.fill('')
    await phone.fill(text)
    await expect(phone, text).toHaveValue('01234567890')
  }
  await phone.fill('')
  await phone.pressSequentially('+201234567890') // typed letter by letter as well
  await expect(phone).toHaveValue('01234567890')
  await rest(page)
  for (const wrong of ['0123456789', '01312345678', '02212345678']) {
    await phone.fill(wrong)
    await page.locator('button[type=submit]').click()
    await expect(page.getByRole('alert')).toContainText('Egyptian mobile number')
  }
  expect(sent).toEqual([])
})

test('the number field fits a small phone', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 })
  await open(page, 'ar')
  await page.locator('#phone').fill('01012345678')
  expect(await page.locator('#phone').evaluate((input: HTMLInputElement) => input.scrollWidth - input.clientWidth)).toBeLessThanOrEqual(0)
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBe(0)
})
