/**
 * Add store (Admin / Dev): the API of store imports, dealers and the per-person New / Updated badges
 * (backend/app/api/store_imports.py).
 */
import { useAdminApi, type AdminMerchant } from './useAdminApi'
import type { NeedItem } from '../utils/browserImport'

export type StoreImportStatus = 'running' | 'needs_browser' | 'ready' | 'saving' | 'saved' | 'cancelled' | 'failed'
export type ImportTab = 'attention' | 'new' | 'updated' | 'unchanged' | 'skipped' | 'saved'

export interface StoreImportRow {
  id: string; position: number; status: 'ready' | 'skipped' | 'saved'; outcome: 'new' | 'updated' | 'unchanged' | null; tab: ImportTab
  /** ready: nothing red or yellow · missing: a required field is empty (yellow) · error: something is wrong (red). */
  state: 'ready' | 'missing' | 'error' | null; include: boolean
  name: string; name_ar: string; brand: string; photo: string | null; variants_count: number; variants_included: number
  errors: number; missing: number; source_url: string; error_reason: string | null; error_message: string | null; product_id: string | null
}

export interface StoreImport {
  group?: Array<{ id: string; dealer: string; auto_confirm: boolean }>
  id: string; status: StoreImportStatus; urls: string[]; auto_confirm: boolean; error: string | null
  created_at: string | null; finished_at: string | null; saved_at: string | null; created_by?: string | null
  merchant: { id: string; name: string | null }
  progress: { pages: number; found: number; read: number; capped: boolean; failed_pages: number; step: 'listing' | 'product' | null; starting?: boolean }
  counts: Record<ImportTab, number>; total: number; can_confirm: boolean; to_save: number
  /** Photos our server could not download (the page asks the person's browser for them). */
  photos_missing: string[]
  items?: StoreImportRow[]
}

export interface ImportPhoto { url: string; file: string | null; src: string }
export interface ImportVariant {
  key: string; include: boolean; sku: string; sku_generated: boolean; color_name: string; color_hex: string; style: string; size: string
  /** What else tells the variant apart (a store's "Number of Items: 2"); never part of its colour name. */
  label: string
  price: string; quantity: string; set_of: string; fn_sku: string; description_en: string; description_ar: string
  photos: ImportPhoto[]; existing_id: string | null; apply_quantity: boolean; apply_price: boolean
  /** The variant's own page in the store, kept with the variant when saved. */
  source_url?: string
}
export interface ImportProductFields { name: string; name_ar: string; brand: string; category: string; description_en: string; description_ar: string; fn_sku: string }
export interface StoreImportItem extends StoreImportRow {
  product: ImportProductFields; variants: ImportVariant[]
  /** What AI Warehouse has now (a product it updates). */
  current: (Partial<ImportProductFields> & { variants: Record<string, Record<string, string>> }) | null
  changes: { product: string[]; variants: Record<string, string[]>; new_variants: string[] } | null
  check: { errors: Record<string, string>; missing: string[]; save_message?: string }
  notes: string[]
  /** The store: amazon / noon (Amazon's fulfilment code, FN SKU, is asked for on Amazon's products). */
  source: 'amazon' | 'noon' | 'jumia' | null
}
export interface ItemPatch { include?: boolean; product?: Partial<ImportProductFields>; variants?: Array<Partial<ImportVariant> & { key: string }> }
export type BrowserTarget = { kind: 'listing' | 'product'; url: string }
export type BrowserAnswer =
  | { done: true; wait?: undefined }
  | { wait: true; target: null; need: NeedItem[]; done?: undefined }
  | { target: BrowserTarget; need: NeedItem[]; done?: undefined; wait?: undefined }

export interface Dealer extends AdminMerchant { products: number; imports: number; last_import_at?: string | null }
export interface DealerProduct {
  id: string; name: string; name_ar: string | null; brand: string | null; category: string | null; status: string
  cover_url: string | null; variants: number; quantity: number; created_at: string | null
}
export type BadgeKind = 'new' | 'updated'
export type ProductBadges = Record<string, { kind: BadgeKind | null; variants: Record<string, BadgeKind> }>

export function useStoreImportApi() {
  const { request } = useAdminApi()
  const base = '/api/v1/store-imports'
  const json = (method: string, body?: unknown) => ({ method, ...(body === undefined ? {} : { body: JSON.stringify(body) }) })
  return {
    startBatch: (links: Array<{ url: string; dealer?: string; auto_confirm: boolean }>) =>
      request<{ ids: string[] }>(base + '/batch', json('POST', { links })),
    create: (urls: string[], dealer: string, autoConfirm: boolean) => request<StoreImport>(base, json('POST', { urls, dealer, auto_confirm: autoConfirm })),
    get: (id: string) => request<StoreImport>(`${base}/${id}`),
    item: (id: string, itemId: string) => request<StoreImportItem>(`${base}/${id}/items/${itemId}`),
    edit: (id: string, itemId: string, patch: ItemPatch) => request<StoreImportItem>(`${base}/${id}/items/${itemId}`, json('PATCH', patch)),
    retry: (id: string, itemId: string) => request<StoreImportItem>(`${base}/${id}/items/${itemId}/retry`, json('POST')),
    confirm: (id: string) => request<StoreImport>(`${base}/${id}/confirm`, json('POST')),
    cancel: (id: string) => request<StoreImport>(`${base}/${id}/cancel`, json('POST')),
    discard: (id: string) => request<void>(`${base}/${id}`, json('DELETE')),
    /** Pages the person's browser fetched for a step (gzipped JSON {target, pages}). */
    browser(id: string, bundle: Blob, signal?: AbortSignal) {
      const form = new FormData()
      form.append('bundle', bundle, bundle.type === 'application/json' ? 'pages.json' : 'pages.json.gz')
      return request<BrowserAnswer>(`${base}/${id}/browser`, { method: 'POST', body: form, signal })
    },
    /** A photo our server could not download, fetched by the browser from the store's image host. */
    photo(id: string, url: string, blob: Blob) {
      const form = new FormData()
      form.append('url', url)
      form.append('file', blob, 'photo')
      return request<{ file: string; items: number }>(`${base}/${id}/photos`, { method: 'POST', body: form })
    },
    /** A photo of the person's own for one variant. */
    variantPhoto(id: string, itemId: string, key: string, file: File) {
      const form = new FormData()
      form.append('file', file)
      return request<StoreImportItem>(`${base}/${id}/items/${itemId}/variants/${key}/photos`, { method: 'POST', body: form })
    },
    dealers: () => request<{ items: Dealer[] }>('/api/v1/dealers'),
    dealer: (id: string) => request<{ dealer: Dealer; imports: StoreImport[] }>(`/api/v1/dealers/${id}`),
    dealerProducts: (id: string, params: { search?: string; limit?: number; offset?: number }) => request<{ total: number; items: DealerProduct[] }>(
      `/api/v1/dealers/${id}/products?${new URLSearchParams({ search: params.search ?? '', limit: String(params.limit ?? 25), offset: String(params.offset ?? 0) })}`),
    badges: (productIds: string[]) => request<ProductBadges>(`/api/v1/product-badges?${new URLSearchParams({ product_ids: productIds.join(',') })}`),
    seen: (productId: string) => request<void>(`/api/v1/product-badges/${productId}/seen`, json('POST')),
  }
}

/** The preview page of an import. */
export const importPreviewPath = (id: string) => `/admin/merchants/dealers/import-products-preview/${id}`
export const dealerPath = (id: string) => `/admin/merchants/dealers/${id}`
