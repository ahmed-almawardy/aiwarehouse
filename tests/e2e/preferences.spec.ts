import { expect, test } from '@playwright/test'

test('language preference remains cookie-persisted and restores RTL/LTR', async ({ page }) => {
  await page.goto('/assistant')
  const language = page.locator('.app-preferences-control select')
  await language.selectOption('en')
  await expect(page.locator('html')).toHaveAttribute('lang', 'en')
  await expect(page.locator('html')).toHaveAttribute('dir', 'ltr')
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('lang', 'en')
  await expect(page.locator('html')).toHaveAttribute('dir', 'ltr')
})

test('Academy, Atelier and Meridian are selectable and persist across refresh', async ({ page }) => {
  await page.addInitScript(() => { localStorage.setItem('catalogai.locale', 'en') })
  await page.goto('/assistant')
  for (const [id, label] of [['aurum','Academy'],['porcelain','Atelier'],['sapphire','Meridian']]) {
    await page.locator('.theme-picker').locator('summary').click()
    const option = page.locator('.theme-picker-option').filter({ hasText: label })
    await expect(option).toBeVisible()
    await option.click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', id)
    await page.reload()
    await expect(page.locator('html')).toHaveAttribute('data-theme', id)
  }
})
