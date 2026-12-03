import { expect, test, type Page } from '@playwright/test'

const productId = '7d1f9d4e-c5a2-4d35-b7e8-3e90dff15531'
const originalId = '9d1f9d4e-c5a2-4d35-b7e8-3e90dff15531'
const generatedId = 'ad1f9d4e-c5a2-4d35-b7e8-3e90dff15531'

const dashboard = {
  generated_at: '2026-11-11T10:00:00+00:00',
  new_products_period_days: 30,
  products: { total: 120, new_last_30_days: 14, in_stock: 97, sold_out: 23 },
  users: { total: 48, admins: 2, developers: 1, moderators: 5, normal: 40 }
}

const catalog = {
  items: [{
    id: productId, sku: 'CAT-001', name: 'Premium Ceramic Coffee Cup',
    description: 'A white ceramic cup with a matte finish and a 350 ml capacity.',
    price: '249.00', currency: 'EGP', quantity: 18, status: 'active', stock_status: 'in_stock',
    barcode: '6291234567890', barcode_format: 'EAN13', barcode_image: null,
    images: [
      { id: originalId, url: '/media/products/demo/original.jpg', variant: 'original', image_type: 'original' },
      { id: generatedId, url: '/media/products/demo/studio.png', variant: 'studio', image_type: 'generated' }
    ],
    image: '/media/products/demo/original.jpg',
    created_at: '2026-11-01T09:30:00+00:00', updated_at: '2026-11-10T12:45:00+00:00'
  }], total: 1, limit: 20, offset: 0, has_more: false
}

async function mockApi(page: Page, role = 'admin') {
  await page.route('**/api/v1/auth/me', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ id: 'user-1', email: 'admin@example.test', role })
  }))
  await page.route('**/api/v1/admin/notifications?*', route => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ items: [], unread_count: 0, cursor: '2026-11-11T10:00:00+00:00|00000000-0000-0000-0000-000000000000' })
  }))
  await page.route('**/api/v1/admin/dashboard', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify(dashboard)
  }))
  await page.route('**/api/v1/admin/products**', route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify(catalog)
  }))
}

test('admin dashboard presents inventory and user-role metrics', async ({ page }) => {
  await mockApi(page, 'admin')
  await page.goto('/admin/dashboard')
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()
  await expect(page.getByText('New products', { exact: true })).toBeVisible()
  await expect(page.getByText('14', { exact: true })).toBeVisible()
  await expect(page.getByText('Products in stock', { exact: true })).toBeVisible()
  await expect(page.getByText('97', { exact: true })).toBeVisible()
  await expect(page.getByText('Sold out', { exact: true })).toBeVisible()
  await expect(page.getByText('23', { exact: true })).toBeVisible()
  await expect(page.getByText('Role distribution')).toBeVisible()
  await expect(page.getByText('Moderators', { exact: true })).toBeVisible()
  await expect(page.getByText('Normal users', { exact: true })).toBeVisible()
})

test('products page exposes original/generated media, barcode, price, stock and audit dates', async ({ page }) => {
  await mockApi(page, 'admin')
  await page.goto('/admin/products')
  await expect(page.getByRole('heading', { name: 'Products' })).toBeVisible()
  await expect(page.getByText('Premium Ceramic Coffee Cup')).toBeVisible()
  await page.getByRole('button', { name: 'View Premium Ceramic Coffee Cup details' }).click()
  await expect(page.getByText('Original product photo')).toBeVisible()
  await expect(page.getByText('Generated images')).toBeVisible()
  await expect(page.getByText('Product description')).toBeVisible()
  await expect(page.getByText(/249[.,]00/)).toBeVisible()
  await expect(page.getByText('18', { exact: true })).toBeVisible()
  await expect(page.getByText('Created on')).toBeVisible()
  await expect(page.getByText('Last updated')).toBeVisible()
  await expect(page.getByText('6291234567890')).toBeVisible()
  await expect(page.getByRole('link', { name: 'Download original' })).toHaveAttribute('href', new RegExp(originalId))
  await expect(page.getByRole('link', { name: 'Download studio image' })).toHaveAttribute('href', new RegExp(generatedId))
  await expect(page.getByRole('link', { name: 'Download barcode' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Edit product' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Delete' })).toBeVisible()
})

test('products workspace remains usable on a narrow mobile viewport', async ({ page }) => {
  await mockApi(page, 'moderator')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/admin/products')
  await expect(page.getByRole('heading', { name: 'Products' })).toBeVisible()
  await expect(page.getByLabel('Search products')).toBeVisible()
  await expect(page.getByLabel('Filter by stock status')).toBeVisible()
  const horizontalOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)
  expect(horizontalOverflow).toBe(false)
})

test('normal users can read products but cannot see metrics or mutate catalog records', async ({ page }) => {
  await mockApi(page, 'normal')
  await page.goto('/admin/products')
  await expect(page.getByRole('heading', { name: 'Products' })).toBeVisible()
  await expect(page.getByText('Premium Ceramic Coffee Cup')).toBeVisible()
  await expect(page.getByRole('button', { name: /^Notifications/ })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Dashboard' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Add product' })).toHaveCount(0)
  await expect(page.getByText(/of \d+ products/)).toHaveCount(0)
  await expect(page.getByText(/Page \d+ of \d+/)).toHaveCount(0)
  await page.getByRole('button', { name: 'View Premium Ceramic Coffee Cup details' }).click()
  await expect(page.getByRole('button', { name: 'Edit product' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Delete' })).toHaveCount(0)
  await page.goto('/admin/dashboard')
  await expect(page.getByText('Access restricted')).toBeVisible()
})

test('moderators can create/edit product metadata but cannot stock or delete products', async ({ page }) => {
  await mockApi(page, 'moderator')
  await page.goto('/admin/products')
  await expect(page.getByRole('button', { name: 'Add product' })).toBeVisible()
  await expect(page.getByText('READ ONLY')).toHaveCount(0)
  await page.getByRole('button', { name: 'View Premium Ceramic Coffee Cup details' }).click()
  await expect(page.getByRole('button', { name: 'Edit product' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Delete' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Receive stock at merchant' })).toHaveCount(0)
})

test('moderators can view metrics while normal users are denied dashboard access', async ({ page }) => {
  await mockApi(page, 'moderator')
  await page.goto('/admin/dashboard')
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()
  await expect(page.getByText('User accounts')).toBeVisible()

  await mockApi(page, 'normal')
  await page.goto('/admin/products')
  await expect(page.getByRole('link', { name: 'Dashboard' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Add product' })).toHaveCount(0)
  await page.goto('/admin/dashboard')
  await expect(page.getByText('Access restricted')).toBeVisible()
})


test('notification inbox opens and exposes profile-scoped notification controls', async ({ page }) => {
  await mockApi(page, 'admin')
  await page.goto('/admin/products')
  await page.getByRole('button', { name: /^Notifications/ }).click()
  await expect(page.getByRole('region', { name: 'Notifications' })).toBeVisible()
  await expect(page.getByText('Notifications are saved to your profile')).toBeVisible()
  await expect(page.getByText("You're all caught up")).toBeVisible()
  await expect(page.getByTitle('Disable notification sound')).toBeVisible()
})

test('developers can delete products while moderators cannot', async ({ page }) => {
  await mockApi(page, 'dev')
  await page.goto('/admin/products')
  await page.getByRole('button', { name: 'View Premium Ceramic Coffee Cup details' }).click()
  await expect(page.getByRole('button', { name: 'Delete' })).toBeVisible()

  await mockApi(page, 'moderator')
  await page.goto('/admin/products')
  await page.getByRole('button', { name: 'View Premium Ceramic Coffee Cup details' }).click()
  await expect(page.getByRole('button', { name: 'Delete' })).toHaveCount(0)
})
