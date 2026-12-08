/**
 * Add/Edit product draft: data shape, validation and API payloads. Pure functions (no Vue, no Nuxt), used by the
 * Pinia store `stores/productDraft.ts` and unit-tested by scripts/check-frontend-regressions.mjs.
 * Validation returns i18n keys; the component translates them.
 */
import type { AdminProduct, InventoryProductPayload, InventoryVariantPayload, ProductPropBatch } from '../composables/useAdminApi'

export const MAX_VARIANTS = 50
export const MAX_PHOTO_BYTES = 15 * 1024 * 1024
export const PHOTO_TYPES = ['image/jpeg', 'image/png', 'image/webp']
export const CURRENCY = 'EGP'

export interface SkuRow { key: number; sku: string; merchantId: string; merchantName: string }
export interface PendingSku { sku: string; merchantText: string; merchantId: string | null }
export interface VariantValues { price: string; quantity: string; colorHex: string; colorName: string; description: string; skus: string }
export interface Variant {
  key: number
  /** Set for a variant that already exists (edit mode, or created by an earlier partial save). */
  id?: string
  /** Units held by merchants: the quantity cannot go below this. */
  allocated: number
  original?: VariantValues
  price: string
  quantity: string
  colorHex: string
  colorName: string
  description: string
  photo: File | null
  photoUrl: string | null
  skus: SkuRow[]
  pending: PendingSku | null
}
export interface ProductFields { name: string; brand: string; description: string; photo: File | null; photoUrl: string | null }
export interface Draft { product: ProductFields; variants: Variant[]; active: 'product' | number; nextKey: number }
export type FieldErrors = Record<string, string>

export const emptyPending = (): PendingSku => ({ sku: '', merchantText: '', merchantId: null })
export const normalizeSku = (value: string) => value.split(/\s+/).filter(Boolean).join(' ')
export const skuSignature = (rows: SkuRow[]) => rows.map(row => `${row.merchantId}|${row.sku}`).sort().join(',')
export const variantValues = (v: Variant): VariantValues => ({
  price: v.price, quantity: v.quantity, colorHex: v.colorHex, colorName: v.colorName, description: v.description, skus: skuSignature(v.skus),
})

export function newVariant(key: number): Variant {
  return {
    key, allocated: 0, price: '', quantity: '', colorHex: '', colorName: '', description: '',
    photo: null, photoUrl: null, skus: [], pending: emptyPending(),
  }
}

function variantFromProp(prop: ProductPropBatch, key: number): Variant {
  const variant: Variant = {
    key,
    id: prop.id,
    allocated: Math.max(0, Number(prop.allocated_quantity) || 0),
    price: Number(prop.price).toFixed(2),
    quantity: String(prop.quantity ?? 0),
    colorHex: (prop.color_hex || '').toUpperCase(),
    colorName: prop.color_name || '',
    description: prop.description || '',
    photo: null,
    photoUrl: prop.photo_url || null,
    skus: (prop.merchant_skus || []).map((entry, index) => ({
      key: key * 100 + index, sku: entry.sku, merchantId: String(entry.merchant_id), merchantName: entry.merchant_name || '',
    })),
    pending: null,
  }
  variant.original = variantValues(variant)
  if (!variant.skus.length) variant.pending = emptyPending()
  return variant
}

/** A fresh draft, or one filled from an existing product (edit mode). */
export function initialDraft(product: AdminProduct | null): Draft {
  if (!product) {
    return { product: { name: '', brand: '', description: '', photo: null, photoUrl: null }, variants: [], active: 'product', nextKey: 1 }
  }
  const variants = [...(product.product_props || [])]
    .sort((a, b) => String(a.created_at || '').localeCompare(String(b.created_at || '')))
    .map((prop, index) => variantFromProp(prop, index + 1))
  const original = product.images.find(image => image.image_type === 'original') || product.images[0]
  return {
    product: { name: product.name, brand: product.brand || '', description: product.description || '', photo: null, photoUrl: original?.url || null },
    variants,
    active: 'product',
    nextKey: variants.length * 100 + 1,
  }
}

/** A restored draft must look like a draft (an older app version may have saved another shape). */
export function isDraft(value: unknown): value is Draft {
  const draft = value as Draft | null
  return Boolean(draft && typeof draft === 'object' && draft.product && typeof draft.product.name === 'string'
    && Array.isArray(draft.variants) && typeof draft.nextKey === 'number')
}

/** i18n key of the reason a photo is rejected, or ''. */
export function photoProblem(file: Pick<File, 'type' | 'size'>): string {
  if (!PHOTO_TYPES.includes(file.type)) return 'invPhotoType'
  if (file.size > MAX_PHOTO_BYTES) return 'invPhotoSize'
  return ''
}

/** i18n key of the reason a pending SKU row cannot be saved, or ''. */
export function skuProblem(draft: Draft, pending: PendingSku, merchantKnown: boolean): string {
  const sku = normalizeSku(pending.sku)
  if (!sku) return 'invSkuRequired'
  if (sku.length > 100) return 'invSkuTooLong'
  if (!merchantKnown) return 'invMerchantRequired'
  if (draft.variants.some(v => v.skus.some(row => row.sku.toLowerCase() === sku.toLowerCase()))) return 'invSkuDuplicate'
  return ''
}

export function productErrors(product: ProductFields): FieldErrors {
  const errors: FieldErrors = {}
  if (!product.name.trim()) errors.name = 'invRequired'
  if (!product.brand.trim()) errors.brand = 'invRequired'
  if (!product.description.trim()) errors.description = 'invRequired'
  if (!product.photo && !product.photoUrl) errors.photo = 'invRequired'
  return errors
}

export function variantErrors(variant: Variant): FieldErrors {
  const errors: FieldErrors = {}
  const price = variant.price.trim()
  const quantity = Number(variant.quantity)
  if (!variant.skus.length) errors.skus = 'invSkusRequired'
  else if (variant.pending && (variant.pending.sku.trim() || variant.pending.merchantText.trim())) errors.skus = 'invSkuPending'
  if (!price) errors.price = 'invRequired'
  else if (!/^\d{1,10}(\.\d{1,2})?$/.test(price)) errors.price = 'invPriceInvalid'
  if (variant.quantity.trim() === '') errors.quantity = 'invRequired'
  else if (!Number.isSafeInteger(quantity) || quantity < 0 || quantity > 2_147_483_647) errors.quantity = 'invQuantityInvalid'
  else if (quantity < variant.allocated) errors.quantity = 'invQuantityAllocated'
  if (!variant.colorName || !/^#[0-9A-F]{6}$/i.test(variant.colorHex)) errors.color = 'invColorRequired'
  if (!variant.description.trim()) errors.description = 'invRequired'
  if (!variant.photo && !variant.photoUrl) errors.photo = 'invRequired'
  return errors
}

export function variantPayload(v: Variant): InventoryVariantPayload {
  return {
    price: Number(v.price).toFixed(2),
    quantity: Number(v.quantity),
    color_name: v.colorName,
    color_hex: v.colorHex.toUpperCase(),
    currency: CURRENCY,
    description: v.description.trim(),
    merchant_skus: v.skus.map(row => ({ merchant_id: row.merchantId, sku: row.sku })),
  }
}

export function createPayload(draft: Draft): InventoryProductPayload {
  return {
    name: draft.product.name.trim(),
    brand: draft.product.brand.trim(),
    description: draft.product.description.trim(),
    variants: draft.variants.map(variantPayload),
  }
}

/** Edit mode: only the fields of an existing variant that changed (merchant SKUs are replaced as a set). */
export function variantChanges(v: Variant): Partial<InventoryVariantPayload> {
  const before = v.original
  const data = variantPayload(v)
  if (!before) return data
  const changes: Partial<InventoryVariantPayload> = {}
  if (Number(v.price) !== Number(before.price)) changes.price = data.price
  if (v.quantity !== before.quantity) changes.quantity = data.quantity
  if (v.colorHex !== before.colorHex || v.colorName !== before.colorName) {
    changes.color_name = data.color_name
    changes.color_hex = data.color_hex
  }
  if (v.description !== before.description) changes.description = data.description
  if (skuSignature(v.skus) !== before.skus) changes.merchant_skus = data.merchant_skus
  return changes
}
