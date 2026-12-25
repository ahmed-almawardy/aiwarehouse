import { expect, test } from '@playwright/test'
import { mockRealtime } from './helpers/mock-realtime'

const user = { id: 'example', role: 'admin', email: 'admin@example.test', is_active: true }

function gate() {
  let release!: () => void
  const pending = new Promise<void>(resolve => { release = resolve })
  return { pending, release }
}

test('startup shows only the centered logo and clears it after authentication', async ({ page }) => {
  const auth = gate()
  await page.route('**/api/v1/auth/me', async route => {
    await auth.pending
    await route.fulfill({ json: user })
  })
  await mockRealtime(page, () => ({ items: [] }))
  await page.goto('/assistant', { waitUntil: 'domcontentloaded' })
  const screen = page.locator('.app-loader--screen')
  try {
    await expect(screen).toBeVisible()
    await expect(screen).toHaveText('')
    const orbit = screen.locator('.app-loader-orbit')
    await expect(orbit.locator('img, svg')).toBeVisible()
    expect(await orbit.evaluate(el => {
      const box = el.getBoundingClientRect()
      return Math.abs(box.left + box.width / 2 - innerWidth / 2) <= 1
        && Math.abs(box.top + box.height / 2 - innerHeight / 2) <= 1
        && getComputedStyle(el, '::before').animationName === 'app-loader-turn'
    })).toBe(true)
  } finally {
    auth.release()
  }
  await expect(page.locator('.memory-open-button')).toBeVisible()
  await expect(screen).toHaveCount(0)
})

test('reduced motion keeps the logo still during navigation and denied access clears it', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  const nav = gate()
  let changingPage = false
  await page.route('**/api/v1/auth/me', async route => {
    if (changingPage) await nav.pending
    await route.fulfill({ json: changingPage ? { ...user, role: 'suspended' } : user })
  })
  await mockRealtime(page, () => ({ items: [] }))
  await page.goto('/assistant')
  const link = page.locator('.admin-workspace-link')
  await expect(link).toBeVisible()
  changingPage = true
  await link.click()
  const screen = page.locator('.app-loader--screen')
  try {
    await expect(screen).toBeVisible()
    await expect(screen.locator('.brand-mark')).toBeVisible()
    expect(await screen.locator('.app-loader-orbit').evaluate(el => getComputedStyle(el, '::before').animationName)).toBe('none')
  } finally {
    nav.release()
  }
  await expect(page.locator('.admin-state-error')).toBeVisible()
  await expect(screen).toHaveCount(0)
  await expect(page.locator('.metric-card')).toHaveCount(0)
})

test('waiting for data inside a dialog leaves the dismiss control available', async ({ page }) => {
  const memory = gate()
  await page.route('**/api/v1/auth/me', route => route.fulfill({ json: user }))
  await mockRealtime(page, async ({ type }) => {
    if (type === 'memory.list') await memory.pending
    return type === 'memory.settings.get' ? { enabled: false } : { items: [] }
  })
  await page.goto('/assistant')
  await page.locator('.memory-open-button').click()
  try {
    await expect(page.locator('.memory-modal .app-loader--compact')).toBeVisible()
    await expect(page.locator('.app-loader--screen')).toHaveCount(0)
    await page.locator('.modal-done-button').click()
    await expect(page.locator('.memory-modal')).toBeHidden()
  } finally {
    memory.release()
  }
})
