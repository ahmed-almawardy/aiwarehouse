import { expect, test } from '@playwright/test'
import { mockRealtime } from './helpers/mock-realtime'

test.beforeEach(async ({ page }) => {
  await page.route('**/api/v1/auth/me', route => route.fulfill({
    json: { id: 'example', role: 'admin', email: 'admin@example.test', is_active: true }
  }))
  await mockRealtime(page, ({ type }) => type === 'memory.settings.get' ? { enabled: false } : { items: [] })
  await page.goto('/assistant')
  await expect(page.locator('.memory-open-button')).toBeVisible()
})

test('the cursor glow follows the mouse without intercepting modal clicks', async ({ page }) => {
  const glow = page.locator('.motion-cursor')
  await page.locator('.memory-open-button').hover()
  await expect(glow).toHaveCSS('pointer-events', 'none')
  await expect(glow).toHaveAttribute('aria-hidden', 'true')
  await page.locator('.memory-open-button').click()
  const panel = page.locator('.memory-modal')
  await expect(panel).toBeVisible()
  await expect(page.locator('.modal-backdrop')).toHaveCSS('backdrop-filter', /blur\(/)
  await expect(panel).not.toHaveCSS('box-shadow', 'none')
  await expect(panel).toHaveCSS('background-color', /(?:\/ 0\.|rgba\(.*?, 0\.)/)
  const done = panel.locator('.modal-done-button')
  await done.hover()
  await expect(glow).toBeVisible()
  await expect(done).toHaveCSS('transform', 'matrix(1, 0, 0, 1, 0, -2)')
  await done.click()
  await expect(panel).toBeHidden()
  await expect(glow).toBeHidden()
})

test('keyboard use and a live change to reduced motion hide the cursor glow', async ({ page }) => {
  const glow = page.locator('.motion-cursor')
  await page.mouse.move(220, 180)
  await expect(glow).toBeVisible()
  await page.keyboard.press('Tab')
  await expect(glow).toBeHidden()
  await page.mouse.move(250, 200)
  await expect(glow).toBeVisible()
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.mouse.move(300, 200)
  await expect(glow).toBeHidden()
  await page.locator('.memory-open-button').click()
  await page.locator('.modal-done-button').hover()
  await expect(page.locator('.modal-done-button')).toHaveCSS('transform', 'none')
  await page.locator('.modal-backdrop').click({ position: { x: 5, y: 5 } })
  await expect(page.locator('.memory-modal')).toBeHidden()
})
