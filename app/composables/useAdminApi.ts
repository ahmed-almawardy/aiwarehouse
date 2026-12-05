import type { AdminUser } from '../types/catalog'
import { useAdminNotifications } from './useAdminNotifications'

export interface AdminCurrentUser {
  id: string
  email: string
  phone?: string | null
  role: 'admin' | 'dev' | 'moderator' | 'normal'
  is_superadmin: boolean
  is_active: boolean
  created_at?: string | null
}

export interface AdminProductApproval {
  id: string
  status: 'pending' | 'approved' | 'rejected'
  product_name: string
  description: string
  description_data: Record<string, unknown>
  price: string
  quantity: number
  color_name: string
  color_hex: string
  currency: string
  original_image_url: string
  generated_images: Array<{ variant: string; url: string }>
  moderator: { id: string; email: string; name: string }
  created_at: string | null
  rejection_reason: string | null
  product_id: string | null
}

export interface AdminDashboardMetrics {
  generated_at: string
  new_products_period_days: number
  products: {
    total: number
    new_last_30_days: number
    in_stock: number
    sold_out: number
  }
  inventory_value_by_currency?: Array<{ currency: string; amount: string }>
  users?: {
    total: number
    admins: number
    developers: number
    moderators: number
    normal: number
  }
}

export interface AdminDashboardStockAnalytics {
  start_date: string
  end_date: string
  group_by: 'day' | 'week' | 'month'
  timezone: string
  totals: { received: number; sold: number }
  timeline: Array<{ period: string; received: number; sold: number }>
  merchants: Array<{
    merchant_id: string | null
    merchant_name: string
    received: number
    sold: number
    product_count: number
    batch_count: number
  }>
  products: Array<{
    product_id: string
    product_name: string
    sku: string | null
    received: number
    sold: number
    merchant_count: number
    batch_count: number
  }>
  product_merchants: Array<{
    product_id: string
    product_name: string
    sku: string | null
    merchant_id: string | null
    merchant_name: string
    received: number
    sold: number
    batches: Array<{
      product_prop_id: string
      color_name: string | null
      color_hex: string | null
      batch_created_at: string | null
      received: number
      sold: number
    }>
  }>
  merchant_products: Array<{
    merchant_id: string | null
    merchant_name: string
    received: number
    sold: number
    products: AdminDashboardStockAnalytics['product_merchants']
  }>
}

export interface ProductPropBatch {
  id: string
  price: string
  quantity: number
  color_name: string
  color_hex: string
  description?: string | null
  photo_url?: string | null
  currency: string
  batch_total_value?: string
  allocated_quantity?: number
  unassigned_quantity?: number
  merchant_from?: string | null
  created_at: string | null
  updated_at: string | null
  merchant_stocks: Array<{ merchant_id: string; merchant_name: string | null; quantity: number }>
}

export interface AdminProductImage {
  id: string
  url: string
  variant: string
  image_type: string
}

export interface AdminProduct {
  id: string
  sku: string | null
  brand: string | null
  name: string
  description: string | null
  color_name: string | null
  color_hex: string | null
  description_ar?: string | null
  description_en?: string | null
  price: string
  currency: string
  quantity: number
  status: string
  merchant_id: string | null
  merchant_from: string | null
  stock_status: 'in_stock' | 'sold_out'
  barcode: string | null
  barcode_format: string | null
  barcode_image: string | null
  images: AdminProductImage[]
  product_props: ProductPropBatch[]
  inventory_value?: string | null
  inventory_value_currency?: string | null
  inventory_value_by_currency?: Array<{ currency: string; amount: string }>
  image?: string
  created_at: string | null
  updated_at: string | null
}


/** One batch sent out of inventory to a merchant (merchant_stock_movements row). */
export interface BatchWithdrawal {
  id: string
  stock_movement_id: string | null
  product_id: string | null
  product_prop_id: string | null
  product_name: string
  product_sku: string | null
  merchant_id: string
  merchant_name: string | null
  movement_type: string
  quantity: number
  unit_price: string
  total: string
  currency: string
  color_name: string | null
  color_hex: string | null
  batch_quantity_before: number
  batch_quantity_after: number
  product_quantity_before: number
  product_quantity_after: number
  note: string | null
  photo_url: string | null
  actor_email: string | null
  created_at: string | null
}
export interface BatchWithdrawalsResponse {
  items: BatchWithdrawal[]
  total: number
  limit: number
  offset: number
  has_more: boolean
  totals: Array<{ currency: string; quantity: number; amount: string }>
}
export interface AdminMerchant {
  id: string
  name: string
  slug: string
  merchant_type: 'marketplace' | 'website' | 'dealer' | 'other' | 'legacy'
  is_active: boolean
  is_system: boolean
  contact_name: string | null
  contact_email: string | null
  contact_phone: string | null
  notes: string | null
  created_at: string | null
  updated_at: string | null
}

export interface ProductMerchantInventory {
  product_prop_id: string
  price: string
  sale_price: string
  currency: string
  color_name: string
  color_hex: string
  batch_created_at: string | null
  merchant_id: string
  merchant_name: string
  merchant_slug: string
  merchant_type: string
  merchant_active: boolean
  quantity: number
  updated_at: string | null
}

export interface AdminProductsResponse {
  items: AdminProduct[]
  total: number | null
  limit: number
  offset: number
  has_more: boolean
}

interface ErrorBody { detail?: string; message?: string }

export function useAdminApi() {
  const config = useRuntimeConfig()
  const apiBase = String(config.public.apiBase ?? '').replace(/\/$/, '')
  const realtime = useAdminNotifications()

  function realtimeRequest<T>(type: string, payload: Record<string, unknown> = {}, timeoutMs = 120_000): Promise<T> {
    return realtime.request<T>(type, payload, timeoutMs)
  }

  function apiUrl(path: string): string {
    return `${apiBase}${path.startsWith('/') ? path : `/${path}`}`
  }

  async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const url = apiUrl(path)
    let response: Response
    try {
      response = await fetch(url, {
        ...init,
        credentials: 'include',
        cache: 'no-store',
        headers: {
          ...(init.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
          ...init.headers
        }
      })
    } catch (cause) {
      const reason = cause instanceof Error ? cause.message : String(cause)
      throw new Error(
        `Cannot reach the CatalogAI API at ${url}. Check that FastAPI is running, ` +
        `NUXT_PUBLIC_API_BASE is reachable from this browser, and FRONTEND_ORIGINS allows this frontend. (${reason})`
      )
    }
    const data = await response.json().catch(() => ({})) as T & ErrorBody
    if (!response.ok) throw new Error(data.detail || data.message || `Request failed (${response.status})`)
    return data
  }

  function getMe() {
    return request<AdminCurrentUser>('/api/v1/auth/me')
  }

  function getUsers(): Promise<AdminUser[]> {
    return realtimeRequest<AdminUser[]>('users.list')
  }

  async function updateUserSuperadmin(userId: string, isSuperadmin: boolean): Promise<AdminUser> {
    return realtimeRequest<AdminUser>('users.update_superadmin', { user_id: userId, is_superadmin: isSuperadmin })
  }

  function getUserForReview(userId: string): Promise<AdminUser> {
    return realtimeRequest<AdminUser>('users.get_for_review', { user_id: userId })
  }

  function updateUserAccess(userId: string, payload: { role: 'normal' | 'moderator' | 'admin'; is_active: boolean; is_superadmin: boolean }): Promise<AdminUser> {
    return realtimeRequest<AdminUser>('users.update_access', { user_id: userId, ...payload })
  }

  async function getProductApproval(id: string): Promise<AdminProductApproval> {
    const data = await realtimeRequest<{ request: AdminProductApproval }>('product_approval.get', { approval_id: id })
    return data.request
  }

  async function confirmProductApproval(id: string): Promise<{ status: string; chat_message: string }> {
    return realtimeRequest('product_approval.confirm', { approval_id: id })
  }

  async function declineProductApproval(id: string, reason?: string): Promise<{ status: string; reason: string; chat_message: string }> {
    return realtimeRequest('product_approval.decline', { approval_id: id, reason })
  }

  function getDashboard() {
    return realtimeRequest<AdminDashboardMetrics>('dashboard.snapshot')
  }

  function getDashboardStockAnalytics(params: {
    startDate: string
    endDate: string
    groupBy: 'day' | 'week' | 'month'
    merchantId?: string | null
    productId?: string | null
  }): Promise<AdminDashboardStockAnalytics> {
    const query = new URLSearchParams({
      start_date: params.startDate,
      end_date: params.endDate,
      group_by: params.groupBy,
    })
    if (params.merchantId) query.set('merchant_id', params.merchantId)
    if (params.productId) query.set('product_id', params.productId)
    return request<AdminDashboardStockAnalytics>(`/api/v1/admin/dashboard/stock-analytics?${query.toString()}`)
  }

  function getProducts(params: { search?: string; stockStatus?: string; limit?: number; offset?: number }) {
    return realtimeRequest<AdminProductsResponse>('products.list', {
      search: params.search?.trim() || undefined,
      stock_status: params.stockStatus || undefined,
      limit: params.limit ?? 25,
      offset: params.offset ?? 0,
    })
  }

  function createProduct(payload: {
    name: string
    brand?: string | null
    sku?: string | null
    description?: string | null
    merchant_id?: string | null
    color_name: string
    color_hex: string
    price: string
    quantity: number
    currency?: string
    batches?: Array<{
      quantity: number
      color_name: string
      color_hex: string
      price?: string
      description?: string | null
    }>
  }) {
    return realtimeRequest<{ product: AdminProduct; created_batch_ids?: string[] }>('products.create', payload as unknown as Record<string, unknown>)
  }

  function updateProduct(productId: string, payload: { name?: string; brand?: string | null; sku?: string | null; description?: string | null; color_name?: string; color_hex?: string; price?: string; currency?: string; product_prop_id?: string; status?: string; merchant_id?: string | null; }) {
    return realtimeRequest<{ product: AdminProduct }>('products.update', { product_id: productId, ...payload })
  }

  function deleteProduct(productId: string) {
    return realtimeRequest<{ status: string }>('products.delete', { product_id: productId })
  }

  function getMerchants(includeInactive = false) {
    return realtimeRequest<{ items: AdminMerchant[] }>('merchants.list', { include_inactive: includeInactive })
  }

  function createMerchant(payload: { name: string; merchant_type: AdminMerchant['merchant_type']; contact_name?: string; contact_email?: string; contact_phone?: string; notes?: string }) {
    return realtimeRequest<{ merchant: AdminMerchant }>('merchants.create', payload as unknown as Record<string, unknown>)
  }

  function updateMerchant(id: string, payload: Partial<Pick<AdminMerchant, 'name' | 'merchant_type' | 'is_active' | 'contact_name' | 'contact_email' | 'contact_phone' | 'notes'>>) {
    return realtimeRequest<{ merchant: AdminMerchant }>('merchants.update', { merchant_id: id, ...payload })
  }

  function getProductInventory(productId: string) {
    return realtimeRequest<{ product_id: string; total_quantity: number; items: ProductMerchantInventory[] }>('products.inventory', { product_id: productId })
  }

  function getMerchantInventory(merchantId: string, offset = 0, limit = 50) {
    return realtimeRequest<{ merchant: AdminMerchant; items: Array<{ product_id: string; name: string; sku: string | null; brand: string | null; color_name: string | null; color_hex: string | null; product_quantity: number; merchant_quantity: number }>; limit: number; offset: number }>('merchants.inventory', { merchant_id: merchantId, offset, limit })
  }

  function stockProduct(productId: string, payload: { mode: string ,merchant_id: string; quantity: number; product_prop_id?: string; price?: string; color_name?: string; color_hex?: string; currency?: string; note?: string }) {
    return realtimeRequest<{ movement: Record<string, unknown>; product: AdminProduct }>('products.receive_stock', { product_id: productId, ...payload })
  }

  function createProductProp(productId: string, payload: { price: string; quantity: number; color_name?: string; color_hex?: string; currency?: string; note?: string; description?: string | null }) {
    return realtimeRequest<{ product_prop: ProductPropBatch; product: AdminProduct }>('products.create_batch', { product_id: productId, ...payload })
  }

  function updateProductProp(productId: string, propId: string, payload: { price?: string; color_name?: string; color_hex?: string; currency?: string; quantity?: number; description?: string }) {
    return realtimeRequest<{ product_prop: ProductPropBatch; product: AdminProduct }>('products.update_batch', { product_id: productId, product_prop_id: propId, ...payload })
  }

  /** Restock: new batches copied from existing ones with a new quantity and price (one transaction). */
  function copyBatches(productId: string, items: Array<{ source_product_prop_id: string; quantity: number; price: string }>) {
    return realtimeRequest<{ created_batch_ids: string[]; product: AdminProduct }>('products.copy_batches', { product_id: productId, items })
  }

  function withdrawBatch(productId: string, propId: string, payload: { merchant_id: string; quantity?: number; note?: string }) {
    return realtimeRequest<{ withdrawal: BatchWithdrawal; product: AdminProduct }>('products.withdraw_batch', { product_id: productId, product_prop_id: propId, ...payload })
  }

  function getWithdrawals(params: { search?: string; merchantId?: string; limit?: number; offset?: number } = {}) {
    return realtimeRequest<BatchWithdrawalsResponse>('products.withdrawals', {
      search: params.search || '', merchant_id: params.merchantId || '', limit: params.limit ?? 25, offset: params.offset ?? 0
    })
  }

  async function uploadProductImage(productId: string, file: File) {
    const form = new FormData()
    form.append('file', file)
    const response = await fetch(apiUrl(`/api/v1/products/${encodeURIComponent(productId)}/images`), {
      method: 'POST', credentials: 'include', body: form
    })
    const data = await response.json().catch(() => ({})) as ErrorBody
    if (!response.ok) throw new Error(data.detail || data.message || `Image upload failed (${response.status})`)
    return data
  }

  async function uploadProductBatchImage(productId: string, batchId: string, file: File) {
    const form = new FormData()
    form.append('file', file)
    const response = await fetch(apiUrl(`/api/v1/products/${encodeURIComponent(productId)}/props/${encodeURIComponent(batchId)}/image`), {
      method: 'POST', credentials: 'include', body: form
    })
    const data = await response.json().catch(() => ({})) as ErrorBody
    if (!response.ok) throw new Error(data.detail || data.message || `Batch photo upload failed (${response.status})`)
    return data as { product_id: string; product_prop_id: string; photo_url: string }
  }

  function imageDownloadUrl(productId: string, imageId: string) {
    return apiUrl(`/api/v1/admin/products/${encodeURIComponent(productId)}/images/${encodeURIComponent(imageId)}/download`)
  }

  function barcodePreviewUrl(productId: string) {
    return apiUrl(`/api/v1/admin/products/${encodeURIComponent(productId)}/barcode/preview`)
  }

  function barcodeDownloadUrl(productId: string) {
    return apiUrl(`/api/v1/admin/products/${encodeURIComponent(productId)}/barcode/download`)
  }

  async function logout(): Promise<boolean> {
    try {
      await request<void>('/api/v1/auth/logout', { method: 'POST' })
      return true
    } catch (cause) {
      // The cookie is HttpOnly; defer revocation to the login-page retry flow.
      console.warn('CatalogAI server-side logout could not be confirmed:', cause)
      return false
    }
  }

  return { apiUrl, getMe, getUsers, updateUserSuperadmin, getUserForReview, updateUserAccess, getProductApproval, confirmProductApproval, declineProductApproval, getDashboard, getDashboardStockAnalytics, getProducts, createProduct, updateProduct, deleteProduct, getMerchants, createMerchant, updateMerchant, getProductInventory, getMerchantInventory, stockProduct, createProductProp, updateProductProp, copyBatches, withdrawBatch, getWithdrawals, uploadProductImage, uploadProductBatchImage, imageDownloadUrl, barcodePreviewUrl, barcodeDownloadUrl, logout }
}
