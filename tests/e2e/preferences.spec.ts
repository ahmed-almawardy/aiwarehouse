import { expect, test, type Page } from '@playwright/test'
import { mockRealtime } from './helpers/mock-realtime'

/** The preferences control lives in signed-in pages: open the (client-rendered) assistant with a mocked session. */
async function openAssistant(page: Page, locale?: 'ar' | 'en') {
  await page.route(/\/api\/v1\/auth\/me$/, route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ id: 'user-1', email: 'admin@example.test', role: 'admin', is_active: true })
  }))
  await mockRealtime(page, () => ({ items: [] }))
  if (locale) {
    await page.context().addCookies([{ name: 'aiwarehouse_locale', value: locale, url: test.info().project.use.baseURL || 'http://127.0.0.1:3000' }])
  }
  await page.goto('/assistant')
}

test('language preference is cookie-persisted and restores RTL/LTR', async ({ page }) => {
  await openAssistant(page)
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl') // Arabic is the default
  await page.locator('.app-preferences-control select').selectOption('en')
  await expect(page.locator('html')).toHaveAttribute('lang', 'en')
  await expect(page.locator('html')).toHaveAttribute('dir', 'ltr')
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('lang', 'en')
  await expect(page.locator('html')).toHaveAttribute('dir', 'ltr')
})

test('Aurum, Porcelain and Sapphire are selectable and persist across refresh', async ({ page }) => {
  await openAssistant(page, 'en')
  for (const [id, label] of [['porcelain', 'Porcelain'], ['sapphire', 'Sapphire'], ['aurum', 'Aurum']]) {
    await page.locator('.theme-picker').locator('summary').click()
    const option = page.locator('.theme-picker-option').filter({ hasText: label })
    await expect(option).toBeVisible()
    await option.click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', id)
    await page.reload()
    await expect(page.locator('html')).toHaveAttribute('data-theme', id)
  }
})
