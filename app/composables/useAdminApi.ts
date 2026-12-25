import type { Dimensions, UnitOptions } from '../utils/dimensions'
import type { SavedAttribute, SavedFeatures } from '../utils/features'
import { ApiError } from '../utils/apiError'
import type { AdminUser } from '../types/catalog'
import { useAdminNotifications } from './useAdminNotifications'
import { friendlyError } from '../utils/friendlyError'
import type { PagesAnswer } from '../utils/browserImport'

export type UserAccountInput = Pick<AdminUser, 'email' | 'role' | 'is_active' | 'is_superadmin'> & {
  phone: string
  password: string
}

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
  variants: {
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
    received: number
    sold: number
    merchant_count: number
    batch_count: number
  }>
  product_merchants: Array<{
    product_id: string
    product_name: string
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

/** One merchant's own code for a variant (prop_merchant_sku row). */
export interface MerchantSku {
  id?: string
  sku: string
  merchant_id: string
  merchant_name?: string | null
}

export interface ProductPropBatch {
  id: string
  price: string
  quantity: number
  /** Optional "Set of": how many pieces one unit holds. */
  set_of?: number | null
  /** Optional, shown beside the colour: style (الشكل) and size (المقاس); and the variant's own FN SKU. */
  shape?: string | null
  material?: string | null
  style?: string | null
  /** Optional: what else tells the variant apart (a store's "Number of Items: 2"). */
  label?: string | null
  size?: string | null
  fn_sku?: string | null
  /** The store page this variant was imported from (Add store), to open the original. */
  source_url?: string | null
  /** Made by the AI assistant for this variant (kept apart from its own photos and videos). */
  generated_photos?: AdminMedia[]
  generated_videos?: AdminMedia[]
  color_name: string
  color_hex: string
  description_ar?: string | null
  description_en?: string | null
  photo_url?: string | null
  /** Every photo (the first is the cover) and video of the variant, and its own barcode. */
  photos?: AdminMedia[]
  videos?: AdminMedia[]
  barcode?: string | null
  barcode_image?: string | null
  /** Mean unit price of the units in stock: sum(row price x units left) / units left (null while nothing is in stock). */
  avg_price?: string | null
  /** Unit price of the variant's newest stock row (0.00 while it has none). */
  stock_price?: string | null
  currency: string
  /** Total value of the variant's stock on hand: sum(stock row price x units left), e.g. 50x1 + 100x1 + 112x1 = 262. */
  batch_total_value?: string
  allocated_quantity?: number
  unassigned_quantity?: number
  merchant_from?: string | null
  sku?: string | null
  merchant_skus?: MerchantSku[]
  created_at: string | null
  updated_at: string | null
  merchant_stocks: Array<{ merchant_id: string; merchant_name: string | null; quantity: number }>
}

/** A saved photo or video of a product or a variant. */
export interface AdminMedia {
  id: string
  url: string
  kind?: 'photo' | 'video'
  content_type?: string | null
  size_bytes?: number | null
}

export interface AdminProductImage {
  id: string
  url: string
  variant: string
  image_type: string
}

export interface ProductDetailsPayload extends Dimensions, SavedFeatures {
  manufacturer_id: string | null
  subcategory_id: string | null
  finish_type: string | null
  country_of_origin: string | null
  /** The numbered list under each description, in order (empty: none). */
  bullets_ar: string[]
  bullets_en: string[]
  /** The product's own attributes ("Voltage | 220 V"), in order. */
  attributes: SavedAttribute[]
}

/** One of the names the product form suggests, kept in a table of its own: products save its id. */
export interface DetailOption { id: string; name: string; photo_url?: string | null; category_id?: string; category?: string }

export interface AdminProduct extends Partial<ProductDetailsPayload> {
  manufacturer_name?: string | null
  subcategory_name?: string | null
  id: string
  brand: string | null
  /** Required (its id in the categories table, and its name); a product saved without one is under "Other". */
  category_id?: string
  category?: string
  /** Optional: Amazon's fulfilment code of the product (a variant can have its own). */
  fn_sku?: string | null
  /** The product's photo: the first photo of its first variant (an older product without one: its own photo). */
  cover_url?: string | null
  /** How many photos its variants have (the product has none of its own). */
  photo_count?: number
  /** The English title; name_ar is the Arabic one. */
  name: string
  name_ar?: string | null
  description_ar?: string | null
  description_en?: string | null
  status: string
  merchant_id: string | null
  merchant_from: string | null
  stock_status: 'in_stock' | 'sold_out'
  barcode: string | null
  barcode_format: string | null
  barcode_image: string | null
  images: AdminProductImage[]
  videos?: AdminMedia[]
  product_props: ProductPropBatch[]
  /** Average price per currency, from the stock-ins of the product's variants. */
  avg_price_by_currency?: Array<{ currency: string; amount: string }>
  /** Summaries derived from the variants (the newest variant for price/colour). */
  price?: string
  currency?: string
  color_name?: string | null
  color_hex?: string | null
  sku?: string | null
  /** Units across all variants; `quantity` is the part not yet allocated to a merchant. */
  total_quantity?: number
  allocated_quantity?: number
  quantity?: number
  inventory_value?: string | null
  inventory_value_currency?: string | null
  inventory_value_by_currency?: Array<{ currency: string; amount: string }>
  image?: string | null
  created_at: string | null
  updated_at: string | null
}


/** One batch sent out of inventory to a merchant (merchant_stock_movements row). */
export interface BatchWithdrawal {
  id: string
  stock_movement_id: string | null
  /** The stock row the units were taken from (Stock Out), if any. */
  stock_receipt_id?: string | null
  product_id: string | null
  product_prop_id: string | null
  product_name: string
  product_sku?: string | null
  /** Every merchant's SKU of the variant, now (null once the variant is deleted). */
  merchant_skus?: MerchantSku[] | null
  merchant_id: string
  merchant_name: string | null
  movement_type: string
  quantity: number
  unit_price: string
  total: string
  currency: string
  color_name: string | null
  color_hex: string | null
  /** The variant's style and size (beside its colour), when it has them. */
  style?: string | null
  /** Optional: what else tells the variant apart (a store's "Number of Items: 2"). */
  label?: string | null
  size?: string | null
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
type CurrencyAmount = { currency: string; amount: string }
/** Dashboard cards for one filter: products up to the end date, values, and (Admin/Dev) accounts. */
export interface AdminDashboardSummary {
  range: { start_date: string; end_date: string }
  /** Every count is per variant (a product with three colours counts three times). */
  variants: { total: number; new_in_period: number; in_stock: number; sold_out: number }
  inventory_value_by_currency: CurrencyAmount[]
  received_value_by_currency: CurrencyAmount[]
  /** Average unit price of the units still in stock from the stock rows of the range. */
  avg_price_by_currency?: CurrencyAmount[]
  users?: { total: number; new_in_period: number; admins: number; developers: number; moderators: number; normal: number }
}

/** One stock-in (Received from merchants): opening stock, stock added on Stock In, or a quantity correction. */
export interface MerchantReceipt {
  id: string
  receipt_type: 'initial' | 'stock_in' | 'adjustment'
  product_id: string | null
  product_prop_id: string | null
  product_name: string
  brand: string | null
  merchant_id: string | null
  merchant_name: string | null
  sku: string | null
  /** The Received from merchants ledger: every merchant's SKU of the variant, now (null once the variant is deleted). */
  merchant_skus?: MerchantSku[] | null
  /** Signed: a correction can be negative. */
  quantity: number
  unit_price: string
  total: string
  currency: string
  color_name: string | null
  color_hex: string | null
  /** The variant's style and size (beside its colour), when it has them. */
  style?: string | null
  /** Optional: what else tells the variant apart (a store's "Number of Items: 2"). */
  label?: string | null
  size?: string | null
  description_ar: string | null
  description_en: string | null
  /** What is still in stock from this row (0 once withdrawn or sold: hidden on Stock In / Stock Out). */
  remaining_quantity: number
  variant_quantity_before: number
  variant_quantity_after: number
  /** The variant's quantity now (null once the variant is deleted). */
  variant_quantity: number | null
  note: string | null
  photo_url: string | null
  received_by: string | null
  received_at: string | null
}
export interface MerchantReceiptsResponse {
  items: MerchantReceipt[]
  total: number
  limit: number
  offset: number
  has_more: boolean
  totals: Array<{ currency: string; receipts: number; quantity: number; amount: string; remaining: number }>
}
/** A stock-out order (Prepare to stock-out): each variant's quantity, from its oldest stock first, each stock at its price. */
export interface StockOutOrderItem { product_prop_id: string; quantity: number }
/** A variant ticked on the Products page for Reports & tools: what the order dialog needs of it and of its product. */
export interface OrderVariant {
  id: string; color_name: string; color_hex: string | null; style?: string | null; size?: string | null; label?: string | null; quantity: number
  unassigned_quantity?: number; photo_url?: string | null; photos?: AdminMedia[]; merchant_skus?: MerchantSku[]
}
export interface SelectedVariant { product: { id: string; name: string; name_ar?: string | null }; variant: OrderVariant }
export interface StockOutPart { receipt_id: string | null; received_at: string | null; quantity: number; unit_price: string; total: string }
export interface StockOutPlanLine {
  product_id: string; product_name: string; product_name_ar: string | null
  product_prop_id: string; color_name: string; color_hex: string; style: string | null; size: string | null; label?: string | null
  /** "Black · Classic · XL": the colour, then the style and size when the variant has them. */
  variant: string; fn_sku: string | null; sku: string | null; quantity: number; available: number
  currency: string; parts: StockOutPart[]; split: boolean; total: string
}
/** product_id / product_name: the product when every variant is from one product, else null (product_count says how many). */
export interface StockOutPlan {
  product_id: string | null; product_name: string | null; product_name_ar: string | null; product_count: number
  merchant_id: string | null; merchant_name: string | null
  lines: StockOutPlanLine[]; totals: Array<{ currency: string; quantity: number; amount: string }>
}
/** A product read from an Amazon, Noon or Jumia link (POST /api/v1/product-import). Empty fields were not found on the
 *  page (``skipped`` lists them); photos and videos are store addresses, downloaded through ``importMedia``. */
export interface ImportedVariantData {
  sku: string; sku_generated: boolean; color_name: string | null; color_name_ar: string | null; color_hex: string | null
  options: string | null; options_ar: string | null; label?: string | null; size?: string | null; style?: string | null; price: string | null; quantity: number | null; photos: string[]; videos: string[]
}
export interface ImportedListing {
  source: 'amazon' | 'noon' | 'jumia'; merchant_name: string; url: string; merchant: AdminMerchant
  name: string | null; name_ar: string | null; brand: string | null; description_en: string | null; description_ar: string | null
  /** The store's category (its most specific breadcrumb), or null. */
  category?: string | null
  photos: string[]; videos: string[]; variants: ImportedVariantData[]; skipped: string[]; notes: string[]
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

/** POST /api/v1/products/inventory: a product with its variants; every field is required. */
export interface InventoryVariantPayload {
  price: string
  quantity: number
  color_name: string
  color_hex: string
  currency: string
  description_ar: string
  description_en: string
  merchant_skus: Array<{ merchant_id: string; sku: string }>
  /** Optional "Set of" (pieces in one unit); null: none (on edit: clears it). */
  set_of?: number | null
  /** Optional texts; null: none (on edit: clears it). */
  shape?: string | null
  material?: string | null
  style?: string | null
  /** Optional: what else tells the variant apart (a store's "Number of Items: 2"). */
  label?: string | null
  size?: string | null
  fn_sku?: string | null
  /** Add Inventory only: how many of the uploaded variant photos belong to this variant. */
  photo_count?: number
}
export interface InventoryProductPayload extends ProductDetailsPayload {
  name: string
  name_ar: string
  brand: string | null
  /** The category's id; its name only while it is a new one. */
  category_id?: string
  category?: string
  fn_sku: string | null
  description_ar: string
  description_en: string
  variants: InventoryVariantPayload[]
  /** Always 0: the product's photo is its first variant's first photo. */
  photo_count: number
}

/** One row of the Products page: a variant with its photo, price, quantity, date added and who added it. */
/** A quantity as a level: enough, a few (the API's LOW_STOCK_QUANTITY or fewer) or none. */
export type StockLevel = 'in_stock' | 'low_stock' | 'out_of_stock'
/** The columns of the Products page; the API sorts by any of them ("name" in the language of the page). */
export type VariantSort = 'created' | 'photo' | 'name' | 'barcode' | 'category' | 'price' | 'quantity' | 'availability' | 'stock_status'
export type SortOrder = 'asc' | 'desc'
export interface VariantRow {
  id: string
  product_id: string
  product_name: string
  product_name_ar: string | null
  /** Grouped lists only: how many variants the product has in all, found by the search or not. */
  product_variants?: number
  brand: string | null
  category: string
  subcategory_name: string | null
  color_name: string
  color_hex: string
  /** The variant's style and size (beside its colour), when it has them. */
  style?: string | null
  /** Optional: what else tells the variant apart (a store's "Number of Items: 2"). */
  label?: string | null
  size?: string | null
  price: string
  avg_price: string | null
  currency: string
  quantity: number
  /** Units no merchant holds: the ones that can go out now. */
  unassigned_quantity: number
  /** Can it go out now (from `unassigned_quantity`)? And is it in stock at all (from `quantity`)? */
  availability: StockLevel
  stock_status: StockLevel
  photo_url: string | null
  barcode: string | null
  barcode_image: string | null
  created_at: string | null
  /** The e-mail of the user who added it (hidden from read-only accounts, like the merchants' SKUs). */
  added_by: string | null
  merchant_skus?: MerchantSku[]
}
/** ``grouped``: a product's variants come together, and total, limit and offset count products. */
export interface VariantsResponse { items: VariantRow[]; total: number | null; limit: number; offset: number; has_more: boolean }

interface ErrorBody { detail?: string | Array<{ msg?: string; loc?: Array<string | number> }> | { message?: string; code?: string }; message?: string }

/** FastAPI returns a string, or a list of validation errors (422). */
function errorText(body: ErrorBody, fallback: string): string {
  if (typeof body.detail === 'string') return body.detail
  if (Array.isArray(body.detail) && body.detail.length) {
    return body.detail.map(item => item.msg?.replace(/^Value error, /, '') || fallback).join(' · ')
  }
  if (body.detail && typeof body.detail === 'object' && 'message' in body.detail && body.detail.message) return body.detail.message
  return body.message || fallback
}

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
      // Plain words for the person; the address and reason go to the console (utils/friendlyError.ts).
      throw new ApiError(friendlyError(undefined, `Cannot reach ${url}: ${cause instanceof Error ? cause.message : String(cause)}`))
    }
    const data = await response.json().catch(() => ({})) as T & ErrorBody
    if (!response.ok) throw new ApiError(friendlyError(response.status, errorText(data, `HTTP ${response.status}`)), { status: response.status, detail: data.detail })
    return data
  }

  function getMe() {
    return request<AdminCurrentUser>('/api/v1/auth/me')
  }

  function getUsers(): Promise<AdminUser[]> {
    return realtimeRequest<AdminUser[]>('users.list')
  }

  function createUser(input: UserAccountInput) {
    return realtimeRequest<AdminUser>('users.create', { ...input })
  }

  function editUser(userId: string, fields: Partial<UserAccountInput>) {
    return realtimeRequest<AdminUser>('users.update', { ...fields, user_id: userId })
  }

  function deleteUser(userId: string) {
    return realtimeRequest<{ id: string }>('users.delete', { user_id: userId })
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

  /** Every dashboard card for the dashboard filter (Cairo dates; user counts only for Admin/Dev). */
  function getDashboardSummary(params: { startDate: string; endDate: string; merchantId?: string | null; productId?: string | null }) {
    return realtimeRequest<AdminDashboardSummary>('dashboard.summary', {
      start_date: params.startDate, end_date: params.endDate,
      merchant_id: params.merchantId || undefined, product_id: params.productId || undefined,
    })
  }

  /** Newest first; `order: 'asc'` lists the oldest first (Stock Out). */
  function getProducts(params: { search?: string; stockStatus?: string; order?: 'asc' | 'desc'; productIds?: string[]; limit?: number; offset?: number }) {
    return realtimeRequest<AdminProductsResponse>('products.list', {
      search: params.search?.trim() || undefined,
      stock_status: params.stockStatus || undefined,
      order: params.order === 'asc' ? 'asc' : undefined,
      product_ids: params.productIds?.length ? params.productIds : undefined,
      limit: params.limit ?? 25,
      offset: params.offset ?? 0,
    })
  }

  function createProduct(payload: {
    name: string
    brand?: string | null
    description_ar?: string | null
    description_en?: string | null
    merchant_id?: string | null
    batches?: Array<{
      quantity: number
      color_name: string
      color_hex: string
      price?: string
      description_ar?: string | null
      description_en?: string | null
      merchant_skus?: Array<{ merchant_id: string; sku: string }>
    }>
  }) {
    return realtimeRequest<{ product: AdminProduct }>('products.create', payload as unknown as Record<string, unknown>)
  }

  /** The product that already uses this name + brand (a product can't be added twice), or null. */
  function findProductIdentity(name: string, brand: string, excludeId?: string) {
    const query = new URLSearchParams({ name, brand })
    if (excludeId) query.set('exclude_id', excludeId)
    return request<{ product: AdminProduct | null }>(`/api/v1/products/identity?${query}`)
  }

  /** Add Inventory: product, variants, merchant SKUs and every photo in one transaction (multipart HTTP). Videos are
   *  uploaded afterwards, one request each (uploadProductVideo / uploadProductBatchVideo). */
  function importProduct(url: string, signal?: AbortSignal) {
    return request<ImportedListing>('/api/v1/product-import', { method: 'POST', body: JSON.stringify({ url }), signal })
  }

  /** "Send to AI Warehouse": the pages the person's browser fetched (utils/browserImport.ts). The answer is the product,
   *  or the pages the browser should fetch next. */
  function importFromPages(bundle: Blob, signal?: AbortSignal) {
    const form = new FormData()
    form.append('bundle', bundle, bundle.type === 'application/json' ? 'pages.json' : 'pages.json.gz')
    return request<PagesAnswer>('/api/v1/product-import/pages', { method: 'POST', body: form, signal })
  }

  /** One store photo or video of an import: through the API, else straight from the store's image host when it allows
   *  that (some refuse our server too). One that cannot be downloaded is skipped. */
  async function importMedia(url: string, kind: 'photo' | 'video', signal?: AbortSignal): Promise<Blob | null> {
    for (const [address, options] of [
      [apiUrl(`/api/v1/product-import/media?${new URLSearchParams({ url, kind })}`), { credentials: 'include' as const }],
      [url, { mode: 'cors' as const, credentials: 'omit' as const }],
    ] as const) {
      try {
        const response = await fetch(address, { ...options, signal })
        const blob = response.ok ? await response.blob() : null
        if (blob?.size && blob.type.startsWith(kind === 'photo' ? 'image/' : 'video/')) return blob
      } catch (cause) {
        if (signal?.aborted) throw cause
      }
    }
    return null
  }

  /** The product's photo is its first variant's first photo: only the variants' photos are sent. */
  function createInventoryProduct(payload: InventoryProductPayload, variantPhotos: File[]) {
    const form = new FormData()
    form.append('payload', JSON.stringify(payload))
    for (const photo of variantPhotos) form.append('variant_photos', photo)
    return request<{ product: AdminProduct; created_batch_ids: string[] }>('/api/v1/products/inventory', { method: 'POST', body: form })
  }

  /** Send to website from Reports & tools: the ticked variants, by product (one notification per Admin and Dev). */
  function sendVariantsToWebsite(variantIds: string[]) {
    return request<{ status: string; products: number; variants: number; notified: number }>('/api/v1/products/send-to-website', {
      method: 'POST', body: JSON.stringify({ variant_ids: variantIds }),
    })
  }
  /** "Send to website": records the action and notifies every Admin and Dev (backend: product.sent_to_website). */
  function sendProductToWebsite(productId: string) {
    return request<{ status: string; product_id: string; notified: number }>(`/api/v1/products/${productId}/send-to-website`, { method: 'POST' })
  }

  /** The categories ("Other" always included) and the form's other lists, each name with its id. */
  function getProductCategories() {
    return request<{ items: Array<DetailOption & { products: number }>; manufacturers: DetailOption[]; subcategories: DetailOption[]; attributes: DetailOption[]; units: UnitOptions }>('/api/v1/products/categories')
  }

  function createDetailOption(kind: 'category' | 'manufacturer' | 'subcategory' | 'attribute', name: string, category?: { category_id: string } | { category: string }) {
    return request<DetailOption>('/api/v1/products/detail-options', {
      method: 'POST', body: JSON.stringify({ kind, name, ...category }),
    })
  }

  function updateProduct(productId: string, payload: Partial<ProductDetailsPayload> & { name?: string; name_ar?: string; brand?: string | null; category_id?: string; category?: string; fn_sku?: string | null; description_ar?: string; description_en?: string; color_name?: string; color_hex?: string; price?: string; currency?: string; product_prop_id?: string; status?: string; merchant_id?: string | null; }) {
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

  function createProductProp(productId: string, payload: { price: string; quantity: number; color_name?: string; color_hex?: string; currency?: string; note?: string; description_ar?: string; description_en?: string; merchant_skus?: Array<{ merchant_id: string; sku: string }>; set_of?: number | null; shape?: string | null; material?: string | null; style?: string | null; size?: string | null; label?: string | null; fn_sku?: string | null }) {
    return realtimeRequest<{ product_prop: ProductPropBatch; product: AdminProduct }>('products.create_batch', { product_id: productId, ...payload })
  }

  function updateProductProp(productId: string, propId: string, payload: { price?: string; color_name?: string; color_hex?: string; currency?: string; quantity?: number; set_of?: number | null; shape?: string | null; material?: string | null; style?: string | null; size?: string | null; label?: string | null; fn_sku?: string | null; description_ar?: string; description_en?: string; merchant_skus?: Array<{ merchant_id: string; sku: string }> }) {
    return realtimeRequest<{ product_prop: ProductPropBatch; product: AdminProduct }>('products.update_batch', { product_id: productId, product_prop_id: propId, ...payload })
  }

  /** Restock: new batches copied from existing ones with a new quantity and price (one transaction). */
  function copyBatches(productId: string, items: Array<{ source_product_prop_id: string; quantity: number; price: string }>) {
    return realtimeRequest<{ created_batch_ids: string[]; product: AdminProduct }>('products.copy_batches', { product_id: productId, items })
  }

  function withdrawBatch(productId: string, propId: string, payload: { merchant_id: string; quantity?: number; receipt_id?: string; note?: string }) {
    return realtimeRequest<{ withdrawal: BatchWithdrawal; product: AdminProduct }>('products.withdraw_batch', { product_id: productId, product_prop_id: propId, ...payload })
  }

  /** Reports & tools of the selected variants (of one product or several). Prepare to stock-out: the plan (nothing
   *  changes), the file (PDF / Excel, without prices) and the stock-out. */
  function planStockOutOrder(body: { items: StockOutOrderItem[]; merchant_id?: string | null }, signal?: AbortSignal) {
    return request<StockOutPlan>('/api/v1/stock-out-orders/plan', { method: 'POST', body: JSON.stringify(body), signal })
  }
  function stockOutOrder(body: { items: StockOutOrderItem[]; merchant_id: string }) {
    return request<{ plan: StockOutPlan; withdrawals: BatchWithdrawal[]; products: AdminProduct[] }>('/api/v1/stock-out-orders', { method: 'POST', body: JSON.stringify(body) })
  }
  function exportStockOutOrder(body: { items: StockOutOrderItem[]; merchant_id?: string | null }, format: 'pdf' | 'xlsx', lang: 'ar' | 'en') {
    return downloadPost(`/api/v1/stock-out-orders/export?${new URLSearchParams({ format, lang })}`, body, `order.${format}`)
  }
  /** Download barcodes: a printable PDF, one strip per variant (its barcode on the left, its main photo on the right). */
  function downloadBarcodeLabels(productPropIds: string[], lang: 'ar' | 'en') {
    return downloadPost(`/api/v1/barcode-labels?${new URLSearchParams({ lang })}`, { product_prop_ids: productPropIds }, 'barcodes.pdf')
  }
  /** A POST that answers with a file: its contents and the name the server gave it. */
  async function downloadPost(path: string, body: unknown, fallback: string) {
    const url = apiUrl(path)
    let response: Response
    try {
      response = await fetch(url, { method: 'POST', credentials: 'include', cache: 'no-store', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    } catch (cause) {
      throw new ApiError(friendlyError(undefined, `Cannot reach ${url}: ${cause instanceof Error ? cause.message : String(cause)}`))
    }
    if (!response.ok) {
      const data = await response.json().catch(() => ({})) as ErrorBody
      throw new ApiError(friendlyError(response.status, errorText(data, `HTTP ${response.status}`)), { status: response.status, detail: data.detail })
    }
    const named = /filename\*=UTF-8''([^;]+)/i.exec(response.headers.get('content-disposition') ?? '')?.[1]
    return { blob: await response.blob(), filename: named ? decodeURIComponent(named) : fallback }
  }

  /** Stock In: add units to one variant from one of its merchants (price defaults to the variant price). */
  function stockInVariant(productId: string, propId: string, payload: { merchant_id: string; quantity: number; unit_price?: string; note?: string }) {
    return realtimeRequest<{ receipt: MerchantReceipt; product: AdminProduct }>('products.stock_in', { product_id: productId, product_prop_id: propId, ...payload })
  }

  /** Stock-ins, newest first (`order: 'asc'`: oldest first). `productPropId` + `openOnly`: one variant's stock rows that still hold units. */
  function getReceipts(params: { search?: string; merchantId?: string; productId?: string; productPropId?: string; openOnly?: boolean; order?: 'asc' | 'desc'; limit?: number; offset?: number } = {}) {
    return realtimeRequest<MerchantReceiptsResponse>('products.receipts', {
      search: params.search || undefined, merchant_id: params.merchantId || undefined, product_id: params.productId || undefined,
      product_prop_id: params.productPropId || undefined, open_only: params.openOnly || undefined,
      order: params.order === 'asc' ? 'asc' : undefined,
      limit: params.limit ?? 25, offset: params.offset ?? 0,
    })
  }

  function getWithdrawals(params: { search?: string; merchantId?: string; limit?: number; offset?: number } = {}) {
    return realtimeRequest<BatchWithdrawalsResponse>('products.withdrawals', {
      search: params.search || '', merchant_id: params.merchantId || '', limit: params.limit ?? 25, offset: params.offset ?? 0
    })
  }

  /** Uploads go through request() so a server reason (wrong type, too large …) reaches the input it is about. */
  function sendFile<T>(path: string, file: File) {
    const form = new FormData()
    form.append('file', file)
    return request<T>(path, { method: 'POST', body: form })
  }
  const productPath = (productId: string) => `/api/v1/products/${encodeURIComponent(productId)}`
  const batchPath = (productId: string, batchId: string) => `${productPath(productId)}/props/${encodeURIComponent(batchId)}`

  /** Add one more photo / video to a product or to one of its variants. */
  function uploadProductImage(productId: string, file: File) {
    return sendFile<{ image_id: string; url: string; product?: AdminProduct }>(`${productPath(productId)}/images`, file)
  }
  function uploadProductBatchImage(productId: string, batchId: string, file: File) {
    return sendFile<{ product_id: string; product_prop_id: string; photo_url: string; media: AdminMedia | null; product?: AdminProduct }>(`${batchPath(productId, batchId)}/image`, file)
  }
  function uploadProductVideo(productId: string, file: File) {
    return sendFile<{ media: AdminMedia | null; product?: AdminProduct }>(`${productPath(productId)}/videos`, file)
  }
  function uploadProductBatchVideo(productId: string, batchId: string, file: File) {
    return sendFile<{ media: AdminMedia | null; product?: AdminProduct }>(`${batchPath(productId, batchId)}/videos`, file)
  }

  /** Delete one saved photo of a product, or one photo / video of a variant (or a product video). */
  function deleteProductImage(productId: string, imageId: string) {
    return request<Record<string, never>>(`${productPath(productId)}/images/${encodeURIComponent(imageId)}`, { method: 'DELETE' })
  }
  function deleteProductMedia(productId: string, mediaId: string) {
    return request<Record<string, never>>(`${productPath(productId)}/media/${encodeURIComponent(mediaId)}`, { method: 'DELETE' })
  }

  /** The Products page: variants, newest first unless a sort is given. */
  function getVariants(params: { search?: string; stockStatus?: string; sort?: VariantSort | 'name_ar'; order?: SortOrder; grouped?: boolean; limit?: number; offset?: number } = {}) {
    return realtimeRequest<VariantsResponse>('products.variants', {
      search: params.search || '', stock_status: params.stockStatus || '', sort: params.sort || 'created', order: params.order || 'desc',
      grouped: params.grouped ?? false, limit: params.limit ?? 25, offset: params.offset ?? 0,
    })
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
      console.warn('AI Warehouse server-side logout could not be confirmed:', cause)
      return false
    }
  }

  return { apiUrl, request, getMe, getUsers, createUser, editUser, deleteUser, updateUserSuperadmin, getUserForReview, updateUserAccess, getProductApproval, confirmProductApproval, declineProductApproval, getDashboard, getDashboardStockAnalytics, getDashboardSummary, getProducts, createProduct, createInventoryProduct, importProduct, importFromPages, importMedia, sendProductToWebsite, sendVariantsToWebsite, findProductIdentity, getProductCategories, createDetailOption, updateProduct, deleteProduct, getMerchants, createMerchant, updateMerchant, getProductInventory, getMerchantInventory, stockProduct, createProductProp, updateProductProp, copyBatches, withdrawBatch, stockInVariant, planStockOutOrder, stockOutOrder, exportStockOutOrder, downloadBarcodeLabels, getWithdrawals, getReceipts, uploadProductImage, uploadProductBatchImage, uploadProductVideo, uploadProductBatchVideo, deleteProductImage, deleteProductMedia, getVariants, imageDownloadUrl, barcodePreviewUrl, barcodeDownloadUrl, logout }
}
