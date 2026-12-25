/**
 * Add/Edit product draft: data shape, validation and API payloads. Pure functions (no Vue, no Nuxt), used by the
 * Pinia store `stores/productDraft.ts` and unit-tested by scripts/check-frontend-regressions.mjs.
 * Validation returns i18n keys; the component translates them.
 */
import type { AdminMedia, AdminProduct, ProductDetailsPayload, InventoryProductPayload, InventoryVariantPayload, ProductPropBatch } from '../composables/useAdminApi'

import { readBullets, writeBullets } from './bullets'
import { dimensionErrors, dimensionKeys, readDimensions, writeDimensions } from './dimensions'
import { FEATURE_KEYS, attributesError, readAttributes, readFeatures, writeAttributes, writeFeatures } from './features'

export const MAX_VARIANTS = 50
export const MAX_PHOTO_BYTES = 15 * 1024 * 1024
export const PHOTO_TYPES = ['image/jpeg', 'image/png', 'image/webp']
/** Videos are optional; the server accepts the same types and sizes (MAX_VIDEO_MB). */
export const MAX_VIDEO_BYTES = 100 * 1024 * 1024
export const VIDEO_TYPES = ['video/mp4', 'video/webm', 'video/quicktime']
export const MAX_PHOTOS = 20
export const MAX_VIDEOS = 10
export const CURRENCY = 'EGP'

/** A photo or video already on the server. */
export interface SavedMedia { id: string; url: string }
/** The product, or a variant: every photo (required, at least one) and video (optional) it holds. */
export interface MediaOwner { photos: File[]; videos: File[]; savedPhotos: SavedMedia[]; savedVideos: SavedMedia[] }
export type MediaKind = 'photo' | 'video'
export const mediaFiles = (owner: MediaOwner, kind: MediaKind) => (kind === 'photo' ? owner.photos : owner.videos)
export const savedMedia = (owner: MediaOwner, kind: MediaKind) => (kind === 'photo' ? owner.savedPhotos : owner.savedVideos)
const toSaved = (items: AdminMedia[] | undefined): SavedMedia[] => (items || []).map(item => ({ id: item.id, url: item.url }))
export const emptyMedia = (): MediaOwner => ({ photos: [], videos: [], savedPhotos: [], savedVideos: [] })

export interface SkuRow { key: number; sku: string; merchantId: string; merchantName: string }
export interface PendingSku { sku: string; merchantText: string; merchantId: string | null }
export interface VariantValues {
  price: string; quantity: string; setOf: string; shape: string; material: string; style: string; size: string; label: string; fnSku: string; colorHex: string; colorName: string
  descriptionAr: string; descriptionEn: string; skus: string
}
export interface Variant extends MediaOwner {
  key: number
  /** Set for a variant that already exists (edit mode, or created by an earlier partial save). */
  id?: string
  /** Units held by merchants: the quantity cannot go below this. */
  allocated: number
  original?: VariantValues
  price: string
  quantity: string
  /** Optional "Set of": how many pieces one unit holds (empty, or a positive whole number). */
  setOf: string
  /** Optional, beside the colour: the style (الشكل) and size (المقاس), the label (what else tells it apart: a store's
   *  "Number of Items: 2"); and the variant's own FN SKU. */
  shape: string
  material: string
  style: string
  size: string
  label: string
  fnSku: string
  colorHex: string
  colorName: string
  /** The colour name was typed by the user: picking another colour keeps it instead of re-naming the colour. */
  colorNameEdited?: boolean
  descriptionAr: string
  descriptionEn: string
  skus: SkuRow[]
  pending: PendingSku | null
}
/** Product status chosen in Edit product (a new product's status follows its quantity on the server). */
export const PRODUCT_STATUSES = ['draft', 'in_stock', 'out_of_stock'] as const
export type ProductStatus = typeof PRODUCT_STATUSES[number]
/** name is the English title and nameAr the Arabic one; the brand is optional; the category is required. */
export function productDetails(product?: AdminProduct | null) {
  return {
    ...readDimensions(product), ...readFeatures(product), attributes: readAttributes(product?.attributes),
    bulletsAr: readBullets(product?.bullets_ar), bulletsEn: readBullets(product?.bullets_en),
    manufacturerId: product?.manufacturer_id ?? null, subcategoryId: product?.subcategory_id ?? null,
    finishType: product?.finish_type ?? '', countryOfOrigin: product?.country_of_origin ?? null,
  }
}

export function detailsPayload(product: ProductFields): ProductDetailsPayload {
  return {
    ...writeDimensions(product), ...writeFeatures(product), attributes: writeAttributes(product.attributes),
    bullets_ar: writeBullets(product.bulletsAr), bullets_en: writeBullets(product.bulletsEn),
    manufacturer_id: product.manufacturerId || null, subcategory_id: product.subcategoryId || null,
    finish_type: optionalText(product.finishType) || null, country_of_origin: product.countryOfOrigin || null,
  }
}

export interface ProductFields extends MediaOwner, ReturnType<typeof productDetails> {
  /** The category's name, as written, and its id in the categories table once it is one of them (null: a new one, or not known yet). */
  name: string; nameAr: string; brand: string; category: string; categoryId?: string | null; descriptionAr: string; descriptionEn: string; status?: ProductStatus
  /** Optional: Amazon's fulfilment code of the product. */
  fnSku: string
}
/** The default category, for products from before categories existed (shown as "أخرى" in Arabic). */
export const OTHER_CATEGORY = 'Other'
/** The category as saved: spaces tidied (a draft saved before categories existed has none). */
export const categoryOf = (product: Pick<ProductFields, 'category'>) => (product.category ?? '').split(/\s+/).filter(Boolean).join(' ')
/** What is saved: the category's id; the name of one that is not in the table yet (the API adds it). */
export const categoryPayload = (product: Pick<ProductFields, 'category' | 'categoryId'>) =>
  product.categoryId ? { category_id: product.categoryId } : { category: categoryOf(product) }
export type DescriptionField = 'descriptionAr' | 'descriptionEn'
export interface Draft { product: ProductFields; variants: Variant[]; active: 'product' | number; nextKey: number }
export type DraftErrors = Record<string, string>
/** The product tab, or a variant (by its key). */
export type Scope = 'product' | number

export const emptyPending = (): PendingSku => ({ sku: '', merchantText: '', merchantId: null })
export const normalizeSku = (value: string) => value.split(/\s+/).filter(Boolean).join(' ')
export const skuSignature = (rows: SkuRow[]) => rows.map(row => `${row.merchantId}|${row.sku}`).sort().join(',')
/** The "Set of" as typed (a draft saved before the field existed has none). */
export const setOfText = (v: Pick<Variant, 'setOf'>) => String(v.setOf ?? '').trim()
/** An optional text as saved: spaces tidied, '' for none (a draft saved before the field existed has none). */
export const optionalText = (value: string | null | undefined) => String(value ?? '').split(/\s+/).filter(Boolean).join(' ')
export const variantValues = (v: Variant): VariantValues => ({
  price: v.price, quantity: v.quantity, setOf: setOfText(v), shape: optionalText(v.shape), material: optionalText(v.material), style: optionalText(v.style), size: optionalText(v.size), label: optionalText(v.label), fnSku: optionalText(v.fnSku),
  colorHex: v.colorHex, colorName: v.colorName, descriptionAr: v.descriptionAr, descriptionEn: v.descriptionEn, skus: skuSignature(v.skus),
})

/** The same file as a new File object: previews are tracked per File, so two variants must not share one. */
const copyFile = (file: File) => new File([file], file.name, { type: file.type, lastModified: file.lastModified })

/**
 * A new variant. Without a previous variant it starts with the product's descriptions (and follows them while they are
 * not edited there). After a previous variant it starts as a copy of it: price, quantity, "Set of", descriptions and the photos and
 * videos still waiting to be saved. The colour, style, size, label, FN SKU and the merchants (SKUs) are left empty: each variant has its own.
 * Media already saved on the server belongs to the previous variant and is not copied.
 */
export function newVariant(key: number, product?: Pick<ProductFields, DescriptionField>, previous?: Variant | null): Variant {
  return {
    key, allocated: 0, price: previous?.price ?? '', quantity: previous?.quantity ?? '', setOf: previous ? setOfText(previous) : '',
    shape: '', material: '', style: '', size: '', label: '', fnSku: '', colorHex: '', colorName: '',
    descriptionAr: previous?.descriptionAr ?? product?.descriptionAr ?? '', descriptionEn: previous?.descriptionEn ?? product?.descriptionEn ?? '',
    ...emptyMedia(), photos: previous?.photos.map(copyFile) ?? [], videos: previous?.videos.map(copyFile) ?? [],
    skus: [], pending: emptyPending(),
  }
}

/**
 * Typing a product description copies it, as it is typed, to every variant whose description in that language still
 * matches the product's (a new variant, or one never edited on its own). A variant edited on its own keeps its text,
 * and variant edits are never copied back to the product.
 */
export function setProductDescription(draft: Draft, field: DescriptionField, text: string) {
  const previous = draft.product[field]
  for (const variant of draft.variants) if (variant[field] === previous) variant[field] = text
  draft.product[field] = text
}

/** (Arabic, English) descriptions of a product or a variant as the API returns them. */
function descriptionsOf(item: { description_ar?: string | null; description_en?: string | null }) {
  return { ar: item.description_ar || '', en: item.description_en || '' }
}

function variantFromProp(prop: ProductPropBatch, key: number): Variant {
  const variant: Variant = {
    key,
    id: prop.id,
    allocated: Math.max(0, Number(prop.allocated_quantity) || 0),
    price: Number(prop.price).toFixed(2),
    quantity: String(prop.quantity ?? 0),
    setOf: prop.set_of ? String(prop.set_of) : '',
    shape: prop.shape || '', material: prop.material || '',
    style: prop.style || '',
    size: prop.size || '',
    label: prop.label || '',
    fnSku: prop.fn_sku || '',
    colorHex: (prop.color_hex || '').toUpperCase(),
    colorName: prop.color_name || '',
    descriptionAr: descriptionsOf(prop).ar,
    descriptionEn: descriptionsOf(prop).en,
    photos: [],
    videos: [],
    savedPhotos: toSaved(prop.photos),
    savedVideos: toSaved(prop.videos),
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
    return {
      product: { name: '', nameAr: '', brand: '', category: '', categoryId: null, ...productDetails(), fnSku: '', descriptionAr: '', descriptionEn: '', ...emptyMedia() },
      variants: [], active: 'product', nextKey: 1,
    }
  }
  const variants = [...(product.product_props || [])]
    .sort((a, b) => String(a.created_at || '').localeCompare(String(b.created_at || '')))
    .map((prop, index) => variantFromProp(prop, index + 1))
  return {
    product: {
      name: product.name, nameAr: product.name_ar || '', brand: product.brand || '', category: product.category || OTHER_CATEGORY, categoryId: product.category_id ?? null,
      ...productDetails(product),
      fnSku: product.fn_sku || '',
      descriptionAr: descriptionsOf(product).ar, descriptionEn: descriptionsOf(product).en,
      ...emptyMedia(), // the product's photo is its first variant's first photo; its media are the variants'
      status: (PRODUCT_STATUSES as readonly string[]).includes(product.status) ? product.status as ProductStatus : undefined,
    },
    variants,
    active: 'product',
    nextKey: variants.length * 100 + 1,
  }
}

/** A restored draft must look like a draft (an older app version may have saved another shape). */
export function isDraft(value: unknown): value is Draft {
  const draft = value as Draft | null
  return Boolean(draft && typeof draft === 'object' && draft.product && typeof draft.product.name === 'string'
    && typeof draft.product.nameAr === 'string' && typeof draft.product.descriptionEn === 'string'
    && Array.isArray(draft.product.photos) && Array.isArray(draft.product.videos)
    && Array.isArray(draft.variants) && typeof draft.nextKey === 'number'
    && draft.variants.every(v => typeof v?.descriptionEn === 'string' && Array.isArray(v.photos) && Array.isArray(v.videos)))
}

/** i18n key of the reason a photo is rejected, or ''. */
export function photoProblem(file: Pick<File, 'type' | 'size'>): string {
  if (!PHOTO_TYPES.includes(file.type)) return 'invPhotoType'
  if (file.size > MAX_PHOTO_BYTES) return 'invPhotoSize'
  return ''
}

/** i18n key of the reason a video is rejected, or ''. */
export function videoProblem(file: Pick<File, 'type' | 'size'>): string {
  if (!VIDEO_TYPES.includes(file.type)) return 'invVideoType'
  if (file.size > MAX_VIDEO_BYTES) return 'invVideoSize'
  return ''
}

/** The photo is required: at least one photo, new or already saved. */
export const hasPhoto = (owner: MediaOwner) => owner.photos.length + owner.savedPhotos.length > 0

/** i18n key of the reason a pending SKU row cannot be saved, or ''. */
export function skuProblem(draft: Draft, pending: PendingSku, merchantKnown: boolean): string {
  const sku = normalizeSku(pending.sku)
  if (!sku) return 'invSkuRequired'
  if (sku.length > 100) return 'invSkuTooLong'
  if (!merchantKnown) return 'invMerchantRequired'
  if (draft.variants.some(v => v.skus.some(row => row.sku.toLowerCase() === sku.toLowerCase()))) return 'invSkuDuplicate'
  return ''
}

export function productErrors(product: ProductFields): DraftErrors {
  const errors: DraftErrors = {}
  Object.assign(errors, dimensionErrors(product))
  const unfinished = attributesError(product.attributes)
  if (unfinished) errors.attributes = unfinished
  if (!product.name.trim()) errors.name = 'invRequired'
  if (!product.nameAr.trim()) errors.nameAr = 'invRequired'
  if (!categoryOf(product)) errors.category = 'invCategoryRequired'
  if (!product.descriptionAr.trim()) errors.descriptionAr = 'invRequired'
  if (!product.descriptionEn.trim()) errors.descriptionEn = 'invRequired'
  // No photo of its own: the product's photo is its first variant's first photo.
  return errors
}

export function variantErrors(variant: Variant): DraftErrors {
  const errors: DraftErrors = {}
  const price = variant.price.trim()
  const quantity = Number(variant.quantity)
  if (!variant.skus.length) errors.skus = 'invSkusRequired'
  else if (variant.pending && (variant.pending.sku.trim() || variant.pending.merchantText.trim())) errors.skus = 'invSkuPending'
  if (!price) errors.price = 'invRequired'
  else if (!/^\d{1,10}(\.\d{1,2})?$/.test(price)) errors.price = 'invPriceInvalid'
  if (variant.quantity.trim() === '') errors.quantity = 'invRequired'
  else if (!Number.isSafeInteger(quantity) || quantity < 0 || quantity > 2_147_483_647) errors.quantity = 'invQuantityInvalid'
  else if (quantity < variant.allocated) errors.quantity = 'invQuantityAllocated'
  const setOf = setOfText(variant) // optional: empty, or a positive whole number
  if (setOf && (!/^\d{1,7}$/.test(setOf) || Number(setOf) < 1 || Number(setOf) > 1_000_000)) errors.setOf = 'invSetOfInvalid'
  // The colour is chosen with the colour picker first; its name (editable) is saved with it.
  if (!variant.colorName.trim() || !/^#[0-9A-F]{6}$/i.test(variant.colorHex)) errors.color = 'invColorRequired'
  if (!variant.descriptionAr.trim()) errors.descriptionAr = 'invRequired'
  if (!variant.descriptionEn.trim()) errors.descriptionEn = 'invRequired'
  if (!hasPhoto(variant)) errors.photo = 'invPhotoRequired'
  return errors
}

export function variantPayload(v: Variant): InventoryVariantPayload {
  return {
    price: Number(v.price).toFixed(2),
    quantity: Number(v.quantity),
    set_of: setOfText(v) ? Number(setOfText(v)) : null,
    shape: optionalText(v.shape) || null, material: optionalText(v.material) || null,
    style: optionalText(v.style) || null,
    size: optionalText(v.size) || null,
    label: optionalText(v.label) || null,
    fn_sku: optionalText(v.fnSku) || null,
    color_name: v.colorName.trim(),
    color_hex: v.colorHex.toUpperCase(),
    currency: CURRENCY,
    description_ar: v.descriptionAr.trim(),
    description_en: v.descriptionEn.trim(),
    merchant_skus: v.skus.map(row => ({ merchant_id: row.merchantId, sku: row.sku })),
  }
}

export function createPayload(draft: Draft): InventoryProductPayload {
  return {
    name: draft.product.name.trim(),
    name_ar: draft.product.nameAr.trim(),
    brand: draft.product.brand.trim() || null,
    ...categoryPayload(draft.product),
    ...detailsPayload(draft.product),
    fn_sku: optionalText(draft.product.fnSku) || null,
    description_ar: draft.product.descriptionAr.trim(),
    description_en: draft.product.descriptionEn.trim(),
    variants: draft.variants.map(v => ({ ...variantPayload(v), photo_count: v.photos.length })),
    photo_count: 0, // the product's photo is its first variant's first photo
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
  if (setOfText(v) !== (before.setOf ?? '')) changes.set_of = data.set_of // null clears it
  if (optionalText(v.shape) !== (before.shape ?? '')) changes.shape = data.shape
  if (optionalText(v.material) !== (before.material ?? '')) changes.material = data.material
  if (optionalText(v.style) !== (before.style ?? '')) changes.style = data.style // null clears it
  if (optionalText(v.size) !== (before.size ?? '')) changes.size = data.size
  if (optionalText(v.label) !== (before.label ?? '')) changes.label = data.label
  if (optionalText(v.fnSku) !== (before.fnSku ?? '')) changes.fn_sku = data.fn_sku
  if (v.colorHex !== before.colorHex || v.colorName !== before.colorName) {
    changes.color_name = data.color_name
    changes.color_hex = data.color_hex
  }
  if (v.descriptionAr !== before.descriptionAr) changes.description_ar = data.description_ar
  if (v.descriptionEn !== before.descriptionEn) changes.description_en = data.description_en
  if (skuSignature(v.skus) !== before.skus) changes.merchant_skus = data.merchant_skus
  return changes
}

const cloneMedia = (owner: MediaOwner): MediaOwner => ({
  photos: [...owner.photos], videos: [...owner.videos],
  savedPhotos: owner.savedPhotos.map(item => ({ ...item })), savedVideos: owner.savedVideos.map(item => ({ ...item })),
})

/** A copy of the draft that later typing does not change (the files are shared: files are never modified). */
export function cloneDraft(draft: Draft): Draft {
  return {
    ...draft,
    product: {
      ...draft.product, ...cloneMedia(draft.product),
      bulletsAr: draft.product.bulletsAr.map(bullet => ({ ...bullet })), bulletsEn: draft.product.bulletsEn.map(bullet => ({ ...bullet })),
      attributes: draft.product.attributes.map(box => ({ ...box, typing: box.typing && { ...box.typing } })),
    },
    variants: draft.variants.map(v => ({
      ...v, ...cloneMedia(v), original: v.original && { ...v.original }, skus: v.skus.map(row => ({ ...row })), pending: v.pending && { ...v.pending },
    })),
  }
}

/** After a product was created: its photos are saved, so they now count as saved media and the variants know their ids
 *  (a failed video upload then resumes as an edit instead of creating the product twice). */
export function markCreated(draft: Draft, product: AdminProduct, batchIds: string[]) {
  Object.assign(draft.product, { photos: [], savedPhotos: [] }) // the product's photo is its first variant's first photo
  draft.variants.forEach((variant, index) => {
    variant.id = batchIds[index]
    variant.photos = []
    variant.savedPhotos = toSaved(product.product_props.find(prop => prop.id === variant.id)?.photos)
    variant.original = variantValues(variant)
  })
}

const fileSignature = (file: File | null) => (file ? `${file.name}|${file.size}|${file.lastModified}` : '')
const mediaSignature = (owner: MediaOwner, kind: MediaKind) =>
  [...mediaFiles(owner, kind).map(fileSignature), ...savedMedia(owner, kind).map(item => item.id)].join('|')

/** The current value of one input, as text: a server error stays on the input until this changes. */
export function fieldValue(draft: Draft, scope: Scope, field: string): string {
  if (scope === 'product') {
    const product = draft.product
    if (field === 'photo' || field === 'video') return mediaSignature(product, field)
    if (field === 'attributes') return JSON.stringify(product.attributes)
    return String(product[field as keyof ProductFields] ?? '')
  }
  const v = draft.variants.find(item => item.key === scope)
  if (!v) return ''
  if (field === 'photo' || field === 'video') return mediaSignature(v, field)
  if (field === 'color') return `${v.colorHex}|${v.colorName}`
  if (field === 'skus') return `${skuSignature(v.skus)}|${v.pending?.sku ?? ''}|${v.pending?.merchantId ?? ''}`
  return String(v[field as 'price' | 'quantity' | 'shape' | 'material' | 'style' | 'size' | 'label' | 'fnSku' | DescriptionField] ?? '')
}

/** What the API said about a failed save (ApiError fields, or just a message for a network failure). */
export interface SaveProblem {
  message: string
  code?: string
  detail?: Record<string, unknown>
  issues?: Array<{ loc: Array<string | number>; msg: string }>
}
/** A server message placed under one input: ``key`` (i18n, from the server's reason) or the server's ``text``;
 *  ``values`` are the SKUs or file names it is about. */
export interface PlacedError { scope: Scope; field: string; text: string; key?: string; values: string[] }

/** The server's reason codes (FieldValueError.reason) -> i18n keys; {values} and {count} are filled in when shown. */
export const REASON_KEYS: Record<string, string> = {
  category_unknown: 'invCategoryRequired', manufacturer_unknown: 'invManufacturerUnknown', subcategory_mismatch: 'invSubcategoryMismatch', attribute_unknown: 'attrUnknown',
  sku_taken: 'invSkuTaken', sku_repeated: 'invSkuRepeated', sku_length: 'invSkuTooLong', merchant_inactive: 'invMerchantInactive',
  quantity_below_allocated: 'invQuantityAllocated', quantity_invalid: 'invQuantityInvalid', price_invalid: 'invPriceInvalid', set_of_invalid: 'invSetOfInvalid',
  photo_type: 'invPhotoType', photo_size: 'invPhotoSize', photo_required: 'invPhotoRequired', video_type: 'invVideoType', video_size: 'invVideoSize',
}

/** API field names -> the draft input that shows the message. */
const PRODUCT_INPUTS: Record<string, string> = {
  ...Object.fromEntries([...dimensionKeys, ...FEATURE_KEYS, 'attributes'].map(k => [k, k])),
  name: 'name', name_ar: 'nameAr', brand: 'brand', category: 'category', category_id: 'category', fn_sku: 'fnSku', description: 'descriptionEn', description_ar: 'descriptionAr', description_en: 'descriptionEn',
  manufacturer_id: 'manufacturerId', subcategory_id: 'subcategoryId', finish_type: 'finishType', country_of_origin: 'countryOfOrigin',
  product_photo: 'photo', product_photos: 'photo', photo: 'photo', video: 'video', status: 'status',
}
const VARIANT_INPUTS: Record<string, string> = {
  price: 'price', currency: 'price', quantity: 'quantity', set_of: 'setOf', shape: 'shape', material: 'material', style: 'style', size: 'size', label: 'label', fn_sku: 'fnSku', color_name: 'color', color_hex: 'color',
  description: 'descriptionEn', description_ar: 'descriptionAr', description_en: 'descriptionEn',
  merchant_skus: 'skus', skus: 'skus', sku: 'skus', merchant: 'skus', merchant_id: 'skus', photo: 'photo', variant_photos: 'photo', video: 'video',
}

/**
 * Put each server error under the input it is about. ``step`` is what was being saved when it failed: null when a new
 * product is created in one request, else the product tab or the variant (edit mode saves them one by one).
 * Anything that is not about one input is returned as ``banner`` text.
 */
export function placeServerErrors(draft: Draft, problem: SaveProblem, step: Scope | null): { placed: PlacedError[]; banner: string[] } {
  const placed: PlacedError[] = []
  const banner: string[] = []
  const key = REASON_KEYS[String(problem.detail?.reason ?? '')]
  const put = (scope: Scope | null | undefined, field: string | undefined, text: string, values: string[] = []) => {
    if (scope === null || scope === undefined || !field) banner.push(text)
    else placed.push({ scope, field, text, values, ...(key ? { key } : {}) })
  }
  const inputOf = (scope: Scope | null, name: string) =>
    scope === 'product' || scope === null ? PRODUCT_INPUTS[name] : VARIANT_INPUTS[name]

  const detail = problem.detail ?? {}
  if (problem.code === 'invalid_field') {
    const field = String(detail.field ?? '')
    const values = Array.isArray(detail.values) ? detail.values.map(String) : []
    if (field === 'photo' || field === 'video') {
      const name = values[0] ?? ''
      const kind: MediaKind = field
      const owner = mediaFiles(draft.product, kind).some(file => file.name === name) ? 'product'
        : draft.variants.find(v => mediaFiles(v, kind).some(file => file.name === name))?.key
      put(owner ?? (step === null ? null : step), field, problem.message, values)
    } else if (VARIANT_INPUTS[field] === 'skus') {
      const lower = values.map(value => value.toLowerCase())
      const owners = draft.variants.filter(v => v.skus.some(row => lower.includes(row.sku.toLowerCase())))
      if (owners.length) owners.forEach(v => put(v.key, 'skus', problem.message, values))
      else put(typeof step === 'number' ? step : null, 'skus', problem.message, values)
    } else {
      const scope = step ?? (field in VARIANT_INPUTS ? null : 'product') // a new product: a field no variant has is the product's
      put(scope, inputOf(scope, field), problem.message)
    }
  } else if (problem.issues?.length) {
    for (const issue of problem.issues) {
      const loc = issue.loc.filter(part => part !== 'body' && part !== 'payload')
      if (loc[0] === 'variants' && typeof loc[1] === 'number') {
        put(draft.variants[loc[1]]?.key, VARIANT_INPUTS[String(loc[2] ?? '')], issue.msg)
      } else {
        const scope = step === null ? 'product' : step
        put(scope, inputOf(scope, String(loc[0] ?? '')), issue.msg)
      }
    }
  } else {
    banner.push(problem.message)
  }
  return { placed, banner }
}
