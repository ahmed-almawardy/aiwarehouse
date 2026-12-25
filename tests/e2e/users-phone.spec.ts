/**
 * The Users page: Egypt's flag and +2 are fixed beside the mobile number, as on sign-up. Older accounts keep their saved number until
 * someone writes a new one. Needs a Dev (or superadmin) account: E2E_DEV_EMAIL with E2E_PASSWORD.
 */
import { expect, test, type Page } from '@playwright/test'
import { LIVE, signIn, skipUnlessLive } from './helpers/live'

test.describe.configure({ mode: 'serial' })
skipUnlessLive()
const DEV = process.env.E2E_DEV_EMAIL || ''
test.skip(!DEV, 'Set E2E_DEV_EMAIL')

const stamp = Date.now().toString(36)
const email = `phone-${stamp}@example.com`
const rest = String(Date.now()).slice(-8)
const mobile = `010${rest}`
const row = (page: Page) => page.locator('.users-table tbody tr', { hasText: email })
const phone = (page: Page) => page.locator('dialog input[name=phone]')
const save = (page: Page) => page.locator('dialog button.primary')

/** The page receives `shown` as this account's saved number; what it sends to change an account is collected. */
async function savedAs(page: Page, shown: string) {
  const edits: string[] = []
  await page.routeWebSocket('**/api/v1/realtime/ws', socket => {
    const server = socket.connectToServer()
    socket.onMessage(message => { if (/"users\.(edit|update)/.test(String(message))) edits.push(String(message)); server.send(message) })
    server.onMessage(message => socket.send(String(message).replaceAll(`"+2${mobile}"`, JSON.stringify(shown))))
  })
  return edits
}

test('a new account gets the fixed +2, and wrong or used numbers are refused', async ({ page }) => {
  await signIn(page, DEV)
  await page.goto('/admin/users')
  await page.getByRole('button', { name: 'Add user' }).click()
  const code = page.locator('dialog .phone-code')
  await expect(code).toHaveText('+2')
  await expect(code.getByRole('img', { name: 'Egypt' })).toBeVisible()
  await page.locator('dialog input[name=email]').fill(email)
  await page.locator('dialog input[name=password]').fill('a-strong-password')
  await page.locator('dialog input[name=confirmation]').fill('a-strong-password')
  await phone(page).fill('0131234567')
  await save(page).click()
  await expect(page.locator('dialog').getByRole('alert')).toContainText('Egyptian mobile number')
  await phone(page).press('ControlOrMeta+a')
  await phone(page).press('Delete')
  await expect(code).toHaveText('+2')
  await phone(page).pressSequentially(`+2${mobile}`) // with the code typed again
  await expect(phone(page)).toHaveValue(mobile)
  await save(page).click()
  await expect(page.locator('dialog')).toHaveCount(0)
  await expect(row(page)).toContainText(`+2${mobile}`)

  await page.getByRole('button', { name: 'Add user' }).click()
  await page.locator('dialog input[name=email]').fill(`again-${email}`)
  await page.locator('dialog input[name=password]').fill('a-strong-password')
  await page.locator('dialog input[name=confirmation]').fill('a-strong-password')
  await phone(page).fill(mobile)
  await save(page).click()
  await expect(page.locator('dialog').getByRole('alert')).toContainText(/phone/i)
})

for (const [form, shown, note] of [['without +2', mobile, false], ['of another country', '+966512345678', true]] as const) {
  test(`editing an account whose number is saved ${form} does not touch the number`, async ({ page }) => {
    const edits = await savedAs(page, shown)
    await signIn(page, DEV)
    await page.goto('/admin/users')
    await expect(row(page)).toContainText(shown)
    await row(page).getByRole('button', { name: /Edit user/ }).click()
    await expect(phone(page)).toHaveValue(note ? '' : mobile)
    await expect(page.locator('dialog .kept')).toHaveCount(note ? 1 : 0)
    if (note) await expect(page.locator('dialog .kept')).toContainText(shown)
    await expect(save(page)).toBeDisabled() // nothing changed yet
    const role = page.locator('dialog select[name=role]')
    await role.selectOption(await role.inputValue() === 'normal' ? 'moderator' : 'normal')
    await save(page).click()
    await expect(page.locator('dialog')).toHaveCount(0)
    expect(edits).toHaveLength(1)
    expect(edits[0]).not.toContain('phone')
  })
}

test('a new number is saved with +2, and the window fits a small phone in Arabic', async ({ page }) => {
  await signIn(page, DEV, 'ar')
  await page.setViewportSize({ width: 320, height: 800 })
  await page.goto('/admin/users')
  await row(page).getByRole('button', { name: /تعديل المستخدم/ }).click()
  await expect(phone(page)).toHaveValue(mobile)
  await phone(page).fill(`011${rest}`)
  expect(await phone(page).evaluate((input: HTMLInputElement) => input.scrollWidth - input.clientWidth)).toBeLessThanOrEqual(0)
  expect(await page.locator('dialog').evaluate(dialog => dialog.scrollWidth - dialog.clientWidth)).toBeLessThanOrEqual(0)
  await save(page).click()
  await expect(page.locator('dialog')).toHaveCount(0)
  await expect(row(page)).toContainText(`+2011${rest}`)
  page.on('dialog', dialog => void dialog.accept())
  await row(page).getByRole('button', { name: /حذف المستخدم/ }).click()
  const confirm = page.getByRole('alertdialog')
  if (await confirm.isVisible().catch(() => false) || await confirm.waitFor({ timeout: 2000 }).then(() => true, () => false)) await confirm.getByRole('button').last().click()
  await expect(row(page)).toHaveCount(0)
})
