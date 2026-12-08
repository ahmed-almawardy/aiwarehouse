/**
 * Live end-to-end helpers: these specs run against the real stack (FastAPI + PostgreSQL + Nuxt), because the auth
 * middleware checks the session during SSR. Seed an Admin, a Moderator and a Normal account with one password and
 * run with E2E_ADMIN_EMAIL, E2E_MODERATOR_EMAIL, E2E_NORMAL_EMAIL and E2E_PASSWORD set; otherwise they are skipped.
 */
import { test, type Page } from '@playwright/test'

export const LIVE = {
  password: process.env.E2E_PASSWORD || '',
  admin: process.env.E2E_ADMIN_EMAIL || '',
  moderator: process.env.E2E_MODERATOR_EMAIL || '',
  normal: process.env.E2E_NORMAL_EMAIL || '',
}

export const skipUnlessLive = () =>
  test.skip(!LIVE.password || !LIVE.admin, 'Set E2E_ADMIN_EMAIL and E2E_PASSWORD (and run the API) to run the live tests')

export async function signIn(page: Page, email: string, locale: 'en' | 'ar' = 'en') {
  await page.context().addCookies([{ name: 'aiwarehouse_locale', value: locale, url: test.info().project.use.baseURL || 'http://127.0.0.1:3000' }])
  await page.goto('/login')
  await page.locator('#email').fill(email)
  await page.locator('#password').fill(LIVE.password)
  await page.locator('button[type="submit"]').click()
  await page.waitForURL(url => !url.pathname.startsWith('/login'))
}
