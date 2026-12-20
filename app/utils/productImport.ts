/**
 * Import from a store link (Amazon, Noon, Jumia): which links are accepted, which photos and videos to download, and
 * the Add product draft made from what the API read. Pure functions, unit-tested by scripts/check-frontend-regressions.mjs.
 * Nothing here saves anything: the draft opens in the Add product dialog and the user creates the product from there.
 */
import type { ImportedListing } from '../composables/useAdminApi'
import { MAX_PHOTOS, MAX_VARIANTS, MAX_VIDEOS, emptyMedia, productDetails, type Draft, type Variant } from './inventoryDraft'

export const IMPORT_STORES = [
  { id: 'amazon', label: 'Amazon', domains: ['amazon.eg', 'amzn.eu', 'amzn.to', 'amzn.eg'] },
  { id: 'noon', label: 'Noon', domains: ['noon.com'] },
  { id: 'jumia', label: 'Jumia', domains: ['jumia.com.eg'] },
] as const
export type ImportStore = typeof IMPORT_STORES[number]['id']

/** The store of a pasted link, or null (not a link, or not Amazon / Noon / Jumia). */
export function importStore(text: string): ImportStore | null {
  let url: URL
  try { url = new URL(text.trim()) } catch { return null }
  if (url.protocol !== 'https:' && url.protocol !== 'http:') return null
  const host = url.hostname.toLowerCase()
  return IMPORT_STORES.find(store => store.domains.some(domain => host === domain || host.endsWith(`.${domain}`)))?.id ?? null
}

export interface MediaUrls { photos: string[]; videos: string[] }
export interface MediaPlan { product: MediaUrls; variants: MediaUrls[] }
export interface MediaFiles { product: { photos: File[]; videos: File[] }; variants: Array<{ photos: File[]; videos: File[] }> }

/** What each tab gets, within the form's limits. The product's videos are not repeated on its variants. */
/** The store's photo behind an address: one photo has an address per size (Amazon's ``…/I/71abc._AC_SL1500_.jpg`` and
 *  ``…/I/71abc._AC_.jpg``, Jumia's ``…/fit-in/500x500/…/product/50/1/1.jpg``), as the API's ``photo_key``. */
export function photoKey(url: string) {
  const amazon = /media-amazon\.com\/images\/[A-Z]\/([^./?#]+)/.exec(url)
  if (amazon) return `amazon:${amazon[1]}`
  const jumia = /jumia\.is\/.*?(\/product\/[^?#]+)/.exec(url)
  if (jumia) return `jumia:${jumia[1]}`
  return url.split('#')[0]!.split('?')[0]!
}
/** Each photo once, where it first appears: the variant's photo and the same photo at another size from the product's
 *  gallery are one photo. */
function oncePerPhoto(urls: string[]) {
  const seen = new Set<string>()
  return urls.filter(url => !seen.has(photoKey(url)) && Boolean(seen.add(photoKey(url))))
}

/** What to download for each variant: its own photos and videos only. The store's product photos are the linked
 *  page's colour, not necessarily the first tab's: they are never added to another variant (the API gives a variant
 *  without photos those of its colour, when it has them). */
export function mediaPlan(listing: ImportedListing): MediaPlan {
  const once = (urls: string[]) => [...new Set(urls)]
  return {
    product: { photos: [], videos: [] },
    variants: listing.variants.slice(0, MAX_VARIANTS).map(variant => ({
      photos: oncePerPhoto(variant.photos.length || listing.variants.length > 1 ? variant.photos : listing.photos).slice(0, MAX_PHOTOS),
      videos: once(variant.videos.length || listing.variants.length > 1 ? variant.videos : listing.videos).slice(0, MAX_VIDEOS),
    })),
  }
}

/** Every download of a plan, once per address (a photo shared by the product and a variant is fetched once). */
export function mediaJobs(plan: MediaPlan): Array<{ url: string; kind: 'photo' | 'video' }> {
  const jobs = new Map<string, { url: string; kind: 'photo' | 'video' }>()
  for (const owner of [plan.product, ...plan.variants]) {
    for (const url of owner.photos) jobs.set(`photo|${url}`, { url, kind: 'photo' })
    for (const url of owner.videos) jobs.set(`video|${url}`, { url, kind: 'video' })
  }
  return [...jobs.values()]
}

const EXTENSIONS: Record<string, string> = { 'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp', 'video/mp4': 'mp4', 'video/webm': 'webm', 'video/quicktime': 'mov' }
/** "amazon-B0H8QVNW90-2.jpg": unique per tab and kind, so a server message about a file finds its tab. */
export function mediaName(store: string, owner: string, index: number, type: string) {
  return `${store}-${owner.replace(/[^\w-]+/g, '').slice(0, 40) || 'item'}-${index + 1}.${EXTENSIONS[type] ?? 'bin'}`
}

const HEX = /^#[0-9A-F]{6}$/i
/** "أزرق ضبابي / 512 GB": the colour (Arabic when the store has it) and the variant's other choices. */
/** The store's colour name (Arabic when it has it): a colour only. The store's other choices ("2" of "Number of Items",
 *  a size, a style) go to the variant's label, size and style, never into its colour name. */
export function importedColorName(variant: ImportedListing['variants'][number]) {
  return (variant.color_name_ar || variant.color_name || '').slice(0, 80)
}

/**
 * The Add product draft of an import: every field the store showed, the store's dealer on each variant's SKU, and the
 * downloaded photos and videos. A field the store did not show stays empty (the form marks it). A variant follows the
 * product's descriptions, like a variant added by hand.
 */
export function importedDraft(listing: ImportedListing, files: MediaFiles): Draft {
  const descriptionAr = listing.description_ar ?? ''
  const descriptionEn = listing.description_en ?? ''
  const variants: Variant[] = listing.variants.slice(0, MAX_VARIANTS).map((item, index) => {
    const key = index + 1
    const colorName = importedColorName(item)
    return {
      key, allocated: 0, price: item.price ?? '', quantity: item.quantity === null ? '' : String(item.quantity),
      setOf: '', // stores do not say how many pieces a unit holds
      // The store's other choices: its size and style, and anything else as the variant's label.
      shape: '', material: '', style: (item.style ?? '').slice(0, 80), size: (item.size ?? '').slice(0, 40), label: (item.label ?? item.options ?? '').slice(0, 80), fnSku: '',
      colorHex: item.color_hex && HEX.test(item.color_hex) ? item.color_hex.toUpperCase() : '', colorName,
      // The store's colour name is kept when the user picks another swatch (it is still editable).
      colorNameEdited: Boolean(colorName),
      descriptionAr, descriptionEn,
      ...emptyMedia(), photos: files.variants[index]?.photos ?? [], videos: files.variants[index]?.videos ?? [], // see mediaPlan
      skus: [{ key: key * 100, sku: item.sku, merchantId: String(listing.merchant.id), merchantName: listing.merchant.name }],
      pending: null,
    }
  })
  return {
    product: {
      // The store's category (its breadcrumb): an existing category in other letter case keeps its spelling on save.
      name: listing.name ?? '', nameAr: listing.name_ar ?? '', brand: listing.brand ?? '', category: listing.category ?? '', descriptionAr, descriptionEn,
      fnSku: '', ...productDetails(), ...emptyMedia(),
    },
    variants, active: 'product', nextKey: variants.length * 100 + 1,
  }
}
