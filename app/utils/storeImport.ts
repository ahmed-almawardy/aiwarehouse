/**
 * Add store: which links are store pages (the same rule as backend/app/services/product_import/stores.py), and the
 * state of a preview field (red: an error, yellow: a required field left empty).
 */
import type { StoreImportItem } from '../composables/useStoreImportApi'

export type StoreKind = 'amazon' | 'noon'

/** "amazon" for a results page (a seller's: /s?me=…), "noon" for a store or category page; null for anything else
 *  (a product page is not a store). */
export function storeLinkKind(text: string): StoreKind | null {
  let url: URL
  try { url = new URL(text.trim()) } catch { return null }
  if (url.protocol !== 'https:' && url.protocol !== 'http:') return null
  const host = url.hostname.toLowerCase()
  const on = (domains: string[]) => domains.some(domain => host === domain || host.endsWith(`.${domain}`))
  if (on(['amazon.eg', 'amzn.eu', 'amzn.to', 'amzn.eg'])) return /(^|\/)s\/?$/.test(url.pathname) ? 'amazon' : null
  if (on(['noon.com'])) {
    const parts = url.pathname.split('/').filter(Boolean)
    return parts.length && !parts.includes('p') && !parts[0]!.startsWith('_svc') ? 'noon' : null
  }
  return null
}

export type FieldState = 'error' | 'missing' | null

/** A field's state on the preview: its error code (red), "missing" (yellow), or null. */
export function fieldState(item: Pick<StoreImportItem, 'check'> | null, path: string): { state: FieldState; reason: string | null } {
  const reason = item?.check.errors[path]
  if (reason) return { state: 'error', reason }
  if (item?.check.missing.includes(path)) return { state: 'missing', reason: 'required' }
  return { state: null, reason: null }
}

/** How many red / yellow fields one variant has. */
export function variantProblems(item: Pick<StoreImportItem, 'check'>, key: string) {
  const prefix = `variants.${key}.`
  return {
    errors: Object.keys(item.check.errors).filter(path => path.startsWith(prefix)).length,
    missing: item.check.missing.filter(path => path.startsWith(prefix)).length,
  }
}
