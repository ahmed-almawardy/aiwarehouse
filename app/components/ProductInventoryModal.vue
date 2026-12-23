<script setup lang="ts">
/**
 * Add Inventory modal: a "Product" tab (English and Arabic titles, optional brand, Arabic and English descriptions, each
 * with its bullets) and one tab per variant (merchant SKUs, price, quantity, colour with its Arabic name, Arabic and English
 * descriptions, photo). Brand and the groups Product Details, Dimensions and Features & Attributes are optional. A product description is copied, as it is typed, to the
 * variants that still have the product's text in that language; a variant's own edits stay on the variant.
 *
 * Photos (required, one or many) and videos (optional, one or many) are picked in <MediaPicker>, with a Photos | Videos
 * switcher, on the product and on every variant. A colour is picked with the colour picker first; its name is then
 * editable and is saved with the variant. Every new variant gets a barcode when it is saved.
 *
 * State and rules live in the Pinia store `stores/productDraft.ts`; this component renders it and auto-saves the
 * draft (photos and videos included) so a refresh loses nothing until the user submits.
 * A product can't be added twice: a name + brand that already exists is flagged with a link to that product.
 *
 * Save checks every field here first: a wrong field turns red, shows its message under it and gets the focus.
 * When all is valid the dialog emits `submitted` with a copy of the draft and closes at once; the page saves it in
 * the background and, if the server rejects it, this dialog opens again with that draft and the server's errors.
 * "Add variant" stays locked until the product (and every variant so far) is complete.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Image as ImageIcon,
  Check, CloudCheck, Globe, Link2, Lock, Package, Plus, RotateCcw, Tag, Trash2, TriangleAlert, X
} from '@lucide/vue'
import { ar, en } from '@nuxt/ui/locale'
import EntityAutocomplete from './common/EntityAutocomplete.vue'
import CountryOfOrigin from './CountryOfOrigin.vue'
import DescriptionBullets from './DescriptionBullets.vue'
import { useProductDetails } from '~/composables/useProductDetails'
import ProductLookup from './ProductLookup.vue'
import ProductDimensions from './ProductDimensions.vue'
import ProductFeatures from './ProductFeatures.vue'
import { dimensionKeys } from '~/utils/dimensions'
import { FEATURE_KEYS, FEATURE_TEXTS, attributesError, shownErrors } from '~/utils/features'
import FoldSection from './FoldSection.vue'
import MediaPicker from './MediaPicker.vue'
import type { EntityAutocompleteItem } from '~/types/catalog'
import { useAdminApi, type AdminProduct } from '~/composables/useAdminApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useAutosave } from '~/composables/useAutosave'
import { useConfirm } from '~/composables/useConfirm'
import { previewOf, releaseAllPreviews, releasePreview } from '~/composables/useFilePreviews'
import { useMerchantsStore } from '~/stores/merchants'
import { useProductDraftStore, type SaveJob } from '~/stores/productDraft'
import { CURRENCY, MAX_VARIANTS, OTHER_CATEGORY, PRODUCT_STATUSES, optionalText, setOfText, type ProductStatus, type Scope, type SkuRow, type Variant } from '~/utils/inventoryDraft'
import { variantLabel } from '~/utils/variantLabel'

const STATUS_LABELS: Record<ProductStatus, string> = { draft: 'statusDraft', in_stock: 'statusInStock', out_of_stock: 'statusOutOfStock' }
/** The Arabic and English descriptions of the product and of each variant (Arabic typed right to left); `bullets` is the
 *  list under the product's. */
const DESCRIPTION_FIELDS = [
  { key: 'descriptionAr', bullets: 'bulletsAr', label: 'invDescriptionAr', dir: 'rtl', lang: 'ar' },
  { key: 'descriptionEn', bullets: 'bulletsEn', label: 'invDescriptionEn', dir: 'ltr', lang: 'en' },
] as const

const props = defineProps<{ product?: AdminProduct | null }>()
const emit = defineEmits<{ close: []; submitted: [job: SaveJob]; openExisting: [product: AdminProduct] }>()
const api = useAdminApi()
const { t, intlLocale, locale } = useAppPreferences()
const store = useProductDraftStore()
const merchants = useMerchantsStore()
const { confirm } = useConfirm()
/** Reopened after a failed save: keep that draft and its errors (no fresh start, no restore from the device). */
const resumed = store.takeResumed()
if (!resumed) store.start(props.product ?? null)

const MERCHANT_TYPE_KEYS: Record<string, string> = {
  marketplace: 'marketplace', website: 'websiteMerchant', dealer: 'dealer', other: 'otherMerchant', legacy: 'legacyUnassigned',
}
// Product variant SKU rows can select dealers only; other merchant types remain available in their own workflows.
const merchantItems = computed<EntityAutocompleteItem[]>(() => merchants.items
  .filter(merchant => merchant.merchant_type === 'dealer')
  .map(merchant => ({ id: String(merchant.id), label: merchant.name, description: t(MERCHANT_TYPE_KEYS[merchant.merchant_type] || 'otherMerchant') }))
  .sort((a, b) => a.label.localeCompare(b.label, locale.value)))

/** A merchant missing from the list can be added straight from the SKU row (it becomes a "dealer"). */
async function createMerchant(name: string): Promise<EntityAutocompleteItem> {
  const merchant = await merchants.create(name)
  return { id: String(merchant.id), label: merchant.name, description: t(MERCHANT_TYPE_KEYS[merchant.merchant_type] || 'otherMerchant') }
}

/* Category (required): suggestions from the categories in use; a new one is typed (or added from the list). The draft keeps
 * the saved name; the default "Other" shows as "أخرى" in Arabic, and either word means it. */
const { units, inputs, load, loading, loadFailed, busy, failure, select, create, categoryKey } = useProductDetails(store.draft, props.product)
const errorForProduct = (key: string) => fieldError('product', key)
const dimensionsInvalid = computed(() => dimensionKeys.some(errorForProduct))
const categories = ref<string[]>([OTHER_CATEGORY])
const categoryLabel = (name: string) => (name === OTHER_CATEGORY ? t('invCategoryOther') : name)
const categoryItems = computed<EntityAutocompleteItem[]>(() => categories.value
  .map(name => ({ id: name, label: categoryLabel(name) }))
  .sort((a, b) => a.label.localeCompare(b.label, locale.value)))
const categoryText = computed({
  get: () => categoryLabel(store.draft.product.category ?? ''),
  set: (value: string) => {
    const previous = categoryKey.value
    const typed = value.trim().toLowerCase()
    store.draft.product.category = ['other', 'أخرى', 'اخرى', t('invCategoryOther').toLowerCase()].includes(typed) ? OTHER_CATEGORY : value
    if (previous !== categoryKey.value) {
      store.draft.product.subcategoryId = null
      if (failure.value?.kind === 'subcategory') failure.value = null
    }
  },
})
async function createCategory(name: string): Promise<EntityAutocompleteItem> {
  const clean = name.split(/\s+/).filter(Boolean).join(' ')
  if (!categories.value.includes(clean)) categories.value.push(clean)
  return { id: clean, label: categoryLabel(clean) }
}
async function loadOptions() {
  categories.value = [...new Set([...categories.value, ...await load()])]
}
onMounted(loadOptions)

const firstField = ref<HTMLInputElement | null>(null)
const body = ref<HTMLElement | null>(null)
const addVariantButton = ref<HTMLButtonElement | null>(null)
const alertBox = ref<HTMLElement | null>(null)
/** A refused save: the wrong fields give a short nudge (the CSS animation; reduced motion turns it off). */
const nudging = ref(false)
let nudgeTimer: ReturnType<typeof setTimeout> | undefined
async function nudge() {
  nudging.value = false
  await nextTick()
  nudging.value = true
  clearTimeout(nudgeTimer)
  nudgeTimer = setTimeout(() => { nudging.value = false }, 450)
}
/** The field groups that fold (FoldSection), by "scope:group": they start open, except a variant's descriptions (they
 *  follow the product's). A group with a field to fix opens by itself. */
const folds = ref<Record<string, boolean>>({})
const foldOpen = (key: string, start = true) => folds.value[key] ?? start
const setFold = (key: string, open: boolean) => { folds.value = { ...folds.value, [key]: open } }
const anyError = (scope: Scope, fields: string[]) => fields.some(field => fieldError(scope, field))
const count = (value: number) => new Intl.NumberFormat(intlLocale.value).format(value)
/** The folded headers' lines: what the group holds. */
const productDetailsSummary = computed(() => {
  const product = store.draft.product
  const category = categoryText.value.trim()
  return [locale.value === 'ar' ? product.nameAr || product.name : product.name || product.nameAr, category].map(part => part.trim()).filter(Boolean).join(' · ')
    || t('invDescriptionsEmpty')
})
const productDescriptionsSummary = computed(() => {
  const product = store.draft.product
  const text = locale.value === 'ar' ? product.descriptionAr || product.descriptionEn : product.descriptionEn || product.descriptionAr
  return text.trim().split(/\s+/).join(' ') || t('invDescriptionsEmpty')
})
const productFeaturesSummary = computed(() => {
  const product = store.draft.product
  const attributes = product.attributes.filter(box => box.name).map(box => `${box.name}: ${box.value}`)
  return [...FEATURE_TEXTS.map(key => product[key].trim()), ...attributes].filter(Boolean).join(' · ') || t('invAllOptional')
})
function pricingSummary(variant: Variant) {
  const parts = [
    variant.price.trim() ? `${variant.price.trim()} ${CURRENCY}` : '',
    /^\d+$/.test(variant.quantity.trim()) ? t('orderUnits').replace('{count}', count(Number(variant.quantity))) : '',
    setOfText(variant) ? t('invSetOfShort').replace('{count}', setOfText(variant)) : '',
  ]
  return parts.filter(Boolean).join(' · ') || t('invDescriptionsEmpty')
}
const lookSummary = (variant: Variant) => [variantLabel({ color_name: variant.colorName, style: variant.style, size: variant.size, label: variant.label }), variant.shape, variant.material].filter(Boolean).join(' · ') || t('invDescriptionsEmpty')
/** Amazon's FN SKU is asked for only when one of the variant's merchants is Amazon (by its name or address name), or
 *  when it already has one (so it can be changed or cleared). */
const AMAZON = /amazon|أمازون|امازون/i
const isAmazon = (row: SkuRow) => {
  const merchant = merchants.items.find(item => item.id === row.merchantId)
  return [row.merchantName, merchant?.name, merchant?.slug].some(name => AMAZON.test(name || ''))
}
const showFnSku = (variant: Variant) => variant.skus.some(isAmazon) || Boolean(optionalText(variant.fnSku))
/** The folded header's line: "Same as the product's description", or the start of the variant's own text. */
function descriptionsSummary(variant: Variant) {
  if (DESCRIPTION_FIELDS.every(field => variant[field.key] === store.draft.product[field.key])) return t('invDescriptionsSame')
  const own = locale.value === 'ar' ? variant.descriptionAr || variant.descriptionEn : variant.descriptionEn || variant.descriptionAr
  return own.trim().split(/\s+/).join(' ') || t('invDescriptionsEmpty')
}
const confirmDiscard = ref(false)
let discardTimer: ReturnType<typeof setTimeout> | undefined
let duplicateTimer: ReturnType<typeof setTimeout> | undefined

/** Message under a field: the server's (until the value changes), a name + brand already used, or the field's own
 *  rule once the user tried to save. */
function fieldError(scope: Scope, field: string) {
  const variant = scope === 'product' ? null : store.draft.variants.find(v => v.key === scope)
  const translate = (key: string, values: string[] = []) =>
    t(key).replace('{count}', String(variant?.allocated ?? 0)).replace('{values}', values.join(', '))
  const server = store.serverError(scope, field)
  if (server) return server.key ? translate(server.key, server.values) : server.text || t('invSaveFailed')
  if (scope === 'product' && store.ui.duplicate && (field === 'name' || field === 'brand')) return t('invDuplicateField')
  if (field === 'attributes') return t(attributesError(store.draft.product.attributes, shownErrors)) // each box shows its own
  if (!store.ui.showErrors) return ''
  const key = scope === 'product' ? store.errors.product[field] : store.errors.variants[scope]?.[field]
  return key ? translate(key) : ''
}
const skuError = (variant: Variant) =>
  store.ui.skuErrors[variant.key] ? t(store.ui.skuErrors[variant.key]!) : fieldError(variant.key, 'skus')
/** Why the photos (or videos) of the product / a variant are wrong: a rejected file, the server's reason, or "no photo". */
const mediaError = (scope: Scope, kind: 'photo' | 'video') =>
  store.ui.photoErrors[`${scope}:${kind}`] ? t(store.ui.photoErrors[`${scope}:${kind}`]!) : fieldError(scope, kind)
/** A merchant SKU the server rejected (taken by another product, inactive merchant …). */
const skuRejected = (variant: Variant, row: SkuRow) =>
  Boolean(store.serverError(variant.key, 'skus')?.values.some(value => value.toLowerCase() === row.sku.toLowerCase()))
/** The names of a variant's fields that are missing or wrong ("Colour, Merchant SKUs"). */
const VARIANT_FIELD_LABELS: Record<string, string> = {
  skus: 'invMerchantSkus', price: 'invPrice', quantity: 'invQuantity', setOf: 'invFieldSetOf', color: 'invColor',
  shape: 'invShape', material: 'invMaterial', style: 'invStyle', size: 'invSize', label: 'invLabel', fnSku: 'invFnSku',
  descriptionAr: 'invDescriptionAr', descriptionEn: 'invDescriptionEn', photo: 'invPhotos',
}
/** Why "Add variant" is locked, naming the variant (by its tab number) and what it still needs, and how many more. */
const addVariantHint = computed(() => {
  if (store.addVariantBlocker !== 'invAddVariantFinish') return store.addVariantBlocker ? t(store.addVariantBlocker) : ''
  const [first, ...others] = store.blockingVariants
  if (!first) return t('invAddVariantFinish')
  const fields = Object.keys(store.errors.variants[first.key] ?? {}).map(field => t(VARIANT_FIELD_LABELS[field] ?? 'invVariant'))
  const list = new Intl.ListFormat(locale.value, { type: 'conjunction' }).format(fields.length ? fields : [t('invFieldServer')])
  const more = others.length === 1 ? t('invAddVariantFinishMoreOne') : others.length ? t('invAddVariantFinishMore').replace('{count}', String(others.length)) : ''
  return [t('invAddVariantFinishWhich').replace('{number}', String(store.draft.variants.indexOf(first) + 1)).replace('{fields}', list), more].filter(Boolean).join(' ')
})
const submitMessage = computed(() => [
  store.ui.submitKey === 'invAddVariantFinish' ? addVariantHint.value : store.ui.submitKey ? t(store.ui.submitKey) : '', store.ui.submitText,
].filter(Boolean).join(' '))

/** Focus (and scroll to) the first field marked wrong on the open tab; else the reason shown at the bottom. */
async function focusFirstInvalid() {
  await nextTick()
  // The wrong field can be under a group's other tab, the red one (GroupTabs): open that first.
  body.value?.querySelector<HTMLElement>('[role="tablist"]:not(:has(.invalid[aria-selected="true"])) .invalid')?.click()
  await nextTick()
  const field = body.value?.querySelector<HTMLElement>('[aria-invalid="true"], [data-invalid="true"]')
  const target = field ?? (store.ui.submitKey === 'invNeedVariant' ? addVariantButton.value : alertBox.value)
  if (!target) return
  target.focus({ preventScroll: true })
  target.scrollIntoView({ block: 'center', behavior: 'smooth' })
}
/** Imported from a store link: what the page did not show (to fill in by hand) and other things to check. */
const importMissing = computed(() => new Intl.ListFormat(locale.value, { type: 'conjunction' })
  .format((store.ui.imported?.skipped ?? []).map(field => t(`importField_${field}`))))
const importNotes = computed(() => {
  const info = store.ui.imported
  if (!info) return []
  const notes = info.notes.map(note => t(`importNote_${note}`))
  if (info.missingMedia) notes.push(t('importNote_media').replace('{count}', String(info.missingMedia)))
  return notes
})
const duplicateMessage = computed(() => {
  const existing = store.ui.duplicate
  return existing ? t('invDuplicate').replace('{name}', existing.name).replace('{brand}', existing.brand || '—') : ''
})

/** The variant's first photo for its tab chip: a chosen file (preview) or the saved one. */
const coverOf = (variant: Variant) =>
  variant.photos[0] ? previewOf(variant.photos[0]) : variant.savedPhotos[0] ? api.apiUrl(variant.savedPhotos[0].url) : null
const onColor = (variant: Variant, event: Event) => store.setColor(variant, (event.target as HTMLInputElement).value)
const onColorName = (variant: Variant, event: Event) => store.setColorName(variant, (event.target as HTMLInputElement).value)
/** The barcode of a saved variant (a new variant gets its barcode when the product is saved). */
const barcodeOf = (variant: Variant) => store.product?.product_props.find(prop => prop.id === variant.id) ?? null

/** Removing a variant that is not saved yet loses what was typed into it, so the user confirms first. */
async function removeVariant(variant: Variant) {
  const number = store.draft.variants.indexOf(variant) + 1
  if (!await confirm({ title: `${t('invRemoveVariant')} ${number}`, message: t('confirmDeleteVariant'), confirmLabel: t('invRemoveVariant') })) return
  for (const file of [...variant.photos, ...variant.videos]) releasePreview(file)
  store.removeVariant(variant)
}

/* Auto-save: the draft survives a refresh until it is submitted or discarded */
const autosave = useAutosave(store.draftKey, () => store.draft, async saved => {
  if (resumed) return // the draft of the failed save is newer than the device copy
  await merchants.load() // the merchant picker matches restored names against the loaded list
  store.replace(saved)
})
const savedTime = computed(() => autosave.savedAt.value
  ? new Intl.DateTimeFormat(intlLocale.value, { hour: '2-digit', minute: '2-digit' }).format(autosave.savedAt.value)
  : '')

/** Valid: hand a copy to the page and close at once (the page saves it in the background). Not valid: show why.
 *  With `sendToWebsite` (Add product only) the page also sends the saved product to the website. */
async function submit(sendToWebsite = false) {
  if (busy.value) return
  if (!store.validate()) { void nudge(); return focusFirstInvalid() }
  const job = store.detach(sendToWebsite)
  await autosave.clear() // a failed save reopens this dialog with the job's copy, which is then saved again
  emit('submitted', job)
}

/** "Send to website": the same save as "Add product", then the page sends it on. Off until the form is complete. */
const sendToWebsite = () => store.canSendToWebsite ? submit(true) : undefined

/** "Add variant" is locked until the product (and every variant so far) is complete: then it shows what is missing. */
async function addVariant() {
  if (!store.addVariant()) { void nudge(); await focusFirstInvalid() }
}

async function discard() {
  if (!confirmDiscard.value) {
    confirmDiscard.value = true
    clearTimeout(discardTimer)
    discardTimer = setTimeout(() => { confirmDiscard.value = false }, 4000)
    return
  }
  confirmDiscard.value = false
  await autosave.clear()
  autosave.restored.value = false
  store.start(props.product ?? null)
}

const close = () => emit('close')
const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape' && !event.defaultPrevented && !document.querySelector('[role="listbox"]')) close() }

// "A product can't be added twice": check the name + brand shortly after the user stops typing.
watch(() => [store.draft.product.name, store.draft.product.brand], () => {
  clearTimeout(duplicateTimer)
  duplicateTimer = setTimeout(() => void store.checkDuplicate(), 450)
})

// Switching tabs: focus the first wrong field there, or the product name.
watch(() => store.draft.active, async active => {
  await nextTick()
  if (body.value?.querySelector('[aria-invalid="true"], [data-invalid="true"]')) await focusFirstInvalid()
  else if (active === 'product') firstField.value?.focus()
})

onMounted(async () => {
  window.addEventListener('keydown', onKey)
  firstField.value?.focus()
  await merchants.load()
  await autosave.ready
  void store.checkDuplicate()
  if (resumed) {
    autosave.restored.value = false
    await autosave.flush() // keep the reopened draft on this device again
    await focusFirstInvalid()
    if (!store.ui.imported) void nudge() // an import is not a refused save: just mark what is left to fill in
  }
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey)
  clearTimeout(discardTimer)
  clearTimeout(duplicateTimer)
  clearTimeout(nudgeTimer)
  releaseAllPreviews()
})
</script>

<template>
  <UApp :locale="locale === 'ar' ? ar : en" :toaster="null">
  <div class="inv-backdrop" role="presentation" @click.self="close">
    <section class="inv-modal" role="dialog" aria-modal="true" aria-labelledby="inv-title">
      <header class="inv-header">
        <div>
          <p dir="auto">{{ product ? product.name : t('addInventory') }}</p>
          <h2 id="inv-title">{{ store.isEdit ? t('invEditTitle') : t('invAddTitle') }}</h2>
        </div>
        <div class="inv-header-actions">
          <!-- Add product only: save the product and send it to the website (needs a variant and no errors). -->
          <span v-if="!store.isEdit" class="inv-send" :title="store.sendToWebsiteBlocker ? t(store.sendToWebsiteBlocker) : undefined">
            <button type="button" class="inv-outline" :disabled="busy !== null || !store.canSendToWebsite" @click="sendToWebsite">
              <Globe :size="15" />{{ t('invSendToWebsite') }}
            </button>
          </span>
          <button type="button" class="inv-icon" :aria-label="t('close')" :title="t('close')" @click="close">
            <X :size="18" />
          </button>
        </div>
      </header>

      <nav class="inv-tabs" :aria-label="t('invTabsLabel')">
        <div class="inv-tablist" role="tablist" :aria-label="t('invTabsLabel')">
        <button
          type="button"
          role="tab"
          :aria-selected="store.draft.active === 'product'"
          :class="['inv-tab', { active: store.draft.active === 'product', invalid: store.scopeInvalid('product') }]"
          @click="store.draft.active = 'product'"
        >
          <Package :size="15" />{{ t('invProductTab') }}
        </button>

        <div v-for="(variant, index) in store.draft.variants" :key="variant.key" class="inv-chip-cell" role="presentation">
          <button
            type="button"
            role="tab"
            :aria-selected="store.draft.active === variant.key"
            :aria-label="`${t('invVariant')} ${index + 1}`"
            :title="`${t('invVariant')} ${index + 1}${variant.colorName ? ` · ${variant.colorName}` : ''}`"
            :class="['inv-chip', { active: store.draft.active === variant.key, invalid: store.scopeInvalid(variant.key) }]"
            @click="store.draft.active = variant.key"
          >
            <img v-if="coverOf(variant)" :src="coverOf(variant)!" alt="">
            <span v-else class="inv-chip-swatch" :style="{ backgroundColor: variant.colorHex || 'var(--panel-3)' }" />
            <span class="inv-chip-label">{{ index + 1 }}</span>
            <TriangleAlert v-if="store.scopeInvalid(variant.key)" :size="12" class="inv-chip-alert" />
          </button>
          <!-- a saved variant stays (the API has no variant delete); a new one is deleted from its tab, after a confirm -->
          <button
            v-if="!variant.id"
            type="button"
            class="inv-chip-delete"
            :aria-label="`${t('invRemoveVariant')} ${index + 1}`"
            :title="`${t('invRemoveVariant')} ${index + 1}`"
            @click="removeVariant(variant)"
          >
            <X :size="11" :stroke-width="2.6" />
          </button>
        </div>
        </div>

        <button
          ref="addVariantButton"
          type="button"
          :class="['inv-tab', 'inv-tab-add', { locked: store.addVariantBlocker, needed: store.ui.submitKey === 'invNeedVariant', nudge: nudging && (store.addVariantBlocker || store.ui.submitKey === 'invNeedVariant') }]"
          :disabled="store.draft.variants.length >= MAX_VARIANTS"
          :aria-disabled="Boolean(store.addVariantBlocker)"
          :title="store.addVariantBlocker ? addVariantHint : t('invAddVariant')"
          @click="addVariant"
        >
          {{ t('invAddVariant') }}<Lock v-if="store.addVariantBlocker" :size="14" /><Plus v-else :size="15" />
        </button>
      </nav>

      <form class="inv-form" novalidate @submit.prevent="submit()">
        <div ref="body" :class="['inv-body', { nudge: nudging }]">
        <p v-if="autosave.restored.value" class="inv-restored" role="status">
          <RotateCcw :size="14" />{{ t('invDraftRestored') }}
        </p>
        <div v-if="store.ui.imported" class="inv-imported" role="status">
          <Link2 :size="16" />
          <div>
            <p>{{ t('importLoaded').replace('{store}', store.ui.imported.store) }}
              <a :href="store.ui.imported.url" target="_blank" rel="noopener noreferrer">{{ t('importOpenSource') }}</a></p>
            <p v-if="importMissing">{{ t('importMissing') }} <strong>{{ importMissing }}</strong></p>
            <p v-for="note in importNotes" :key="note">{{ note }}</p>
          </div>
        </div>
        <div v-if="duplicateMessage" class="inv-duplicate" role="alert">
          <TriangleAlert :size="16" />
          <span>{{ duplicateMessage }}</span>
          <button type="button" @click="emit('openExisting', store.ui.duplicate!)">{{ t('invOpenExisting') }}</button>
        </div>
        <p v-if="merchants.error" class="inv-alert" role="alert">
          {{ merchants.error }}
          <button type="button" @click="merchants.load(true)">{{ t('tryAgain') }}</button>
        </p>

        <!-- Product tab -->
        <div v-if="store.draft.active === 'product'" class="inv-grid" role="tabpanel">
          <!-- The product's details, then its descriptions: two groups that fold under their headers. -->
          <FoldSection
            id="inv-product-details" class="inv-wide" :title="t('invGroupDetails')" :summary="productDetailsSummary"
            :invalid="anyError('product', ['name', 'nameAr', 'brand', 'category', 'subcategoryId', 'fnSku']) || failure?.kind === 'subcategory'" :open="foldOpen('product:details')" @update:open="setFold('product:details', $event)"
          >
            <div class="inv-grid">
              <label :class="['inv-field', { invalid: fieldError('product', 'name') }]">
                <span>{{ t('invTitleEn') }} *</span>
                <input ref="firstField" v-model="store.draft.product.name" maxlength="255" dir="ltr" lang="en" :aria-invalid="!!fieldError('product', 'name')">
                <small v-if="fieldError('product', 'name')" class="inv-error">{{ fieldError('product', 'name') }}</small>
              </label>
              <label :class="['inv-field', { invalid: fieldError('product', 'nameAr') }]">
                <span>{{ t('invTitleAr') }} *</span>
                <input v-model="store.draft.product.nameAr" maxlength="255" dir="rtl" lang="ar" :aria-invalid="!!fieldError('product', 'nameAr')">
                <small v-if="fieldError('product', 'nameAr')" class="inv-error">{{ fieldError('product', 'nameAr') }}</small>
              </label>
              <label :class="['inv-field', { invalid: fieldError('product', 'brand') }]">
                <span>{{ t('invBrandOptional') }}</span>
                <input v-model="store.draft.product.brand" maxlength="160" dir="auto" :aria-invalid="!!fieldError('product', 'brand')">
                <small v-if="fieldError('product', 'brand')" class="inv-error">{{ fieldError('product', 'brand') }}</small>
              </label>
              <label :class="['inv-field', 'inv-category', { invalid: fieldError('product', 'category') }]">
                <span>{{ t('invCategory') }} *</span>
                <EntityAutocomplete
                  v-model="categoryText"
                  :items="categoryItems"
                  allow-create
                  :create-option="createCategory"
                  :create-label="t('invCategoryCreate')"
                  :placeholder="t('invCategoryPlaceholder')"
                  :maxlength="80"
                />
                <small v-if="fieldError('product', 'category')" class="inv-error">{{ fieldError('product', 'category') }}</small>
              </label>
              <ProductLookup v-if="categoryKey" :key="categoryKey" id="subcategoryId" :title="t('invSubcategory')"
                :value="store.draft.product.subcategoryId" :items="inputs.subcategory"
                :disabled="!!busy || loading" :loading="busy === 'subcategory' || loading" :error="failure?.kind === 'subcategory' ? failure.message : fieldError('product', 'subcategoryId')"
                @select="select('subcategory', $event)" @create="create('subcategory', $event)"/>
              <label :class="['inv-field', { invalid: fieldError('product', 'fnSku') }]">
                <span>{{ t('invFnSkuOptional') }}</span>
                <input v-model="store.draft.product.fnSku" maxlength="40" dir="ltr" autocomplete="off" :placeholder="t('invFnSkuPlaceholder')" :aria-invalid="!!fieldError('product', 'fnSku')">
                <small v-if="fieldError('product', 'fnSku')" class="inv-error">{{ fieldError('product', 'fnSku') }}</small>
                <small v-else class="inv-note">{{ t('invFnSkuHint') }}</small>
              </label>
            </div>
          </FoldSection>
          <FoldSection
            id="inv-optional-details" class="inv-wide" :title="t('invOptionalDetails')" :summary="t('invAllOptional')"
            :invalid="anyError('product', ['manufacturerId', 'finishType', 'countryOfOrigin']) || failure?.kind === 'manufacturer'"
            :open="foldOpen('product:optional', false)" @update:open="setFold('product:optional', $event)"
          >
            <p v-if="loadFailed" class="inv-alert" role="alert">
              {{ t('invOptionsFailed') }} <button type="button" @click="loadOptions">{{ t('tryAgain') }}</button>
            </p>
            <div class="inv-grid">
              <ProductLookup id="manufacturerId" :title="t('invManufacturer')"
                :value="store.draft.product.manufacturerId" :items="inputs.manufacturer"
                :disabled="!!busy || loading" :loading="busy === 'manufacturer' || loading" :error="failure?.kind === 'manufacturer' ? failure.message : fieldError('product', 'manufacturerId')"
                @select="select('manufacturer', $event)" @create="create('manufacturer', $event)"/>
              <label :class="['inv-field', { invalid: fieldError('product', 'finishType') }]">
                <span>{{ t('invFinish') }}</span>
                <input v-model="store.draft.product.finishType" maxlength="160"
                  :placeholder="t('invFinishExample')" :aria-invalid="!!fieldError('product', 'finishType')">
                <small v-if="fieldError('product', 'finishType')" class="inv-error">{{ fieldError('product', 'finishType') }}</small>
              </label>
              <div :class="['inv-field', 'entity-autocomplete', { invalid: fieldError('product', 'countryOfOrigin') }]">
                <label for="countryOfOrigin">{{ t('invOrigin') }}</label>
                <CountryOfOrigin id="countryOfOrigin" v-model="store.draft.product.countryOfOrigin"
                  :aria-invalid="!!fieldError('product', 'countryOfOrigin')" />
                <small v-if="fieldError('product', 'countryOfOrigin')" class="inv-error">{{ fieldError('product', 'countryOfOrigin') }}</small>
              </div>
            </div>
          </FoldSection>
          <FoldSection id="inv-dimensions" class="inv-wide" :title="t('dimTitle')" :summary="t('invAllOptional')"
            :invalid="dimensionsInvalid" :open="foldOpen('product:dimensions', false)"
            @update:open="setFold('product:dimensions', $event)">
            <ProductDimensions :product="store.draft.product" :units="units" :error="errorForProduct"/>
          </FoldSection>
          <FoldSection
            id="inv-features" class="inv-wide" :title="t('featTitle')" :summary="productFeaturesSummary"
            :invalid="anyError('product', [...FEATURE_KEYS, 'attributes'])" :open="foldOpen('product:features', false)" @update:open="setFold('product:features', $event)"
          >
            <ProductFeatures :product="store.draft.product" :names="inputs.attribute" :error="errorForProduct" />
          </FoldSection>
          <!-- Edit product only: Draft / In stock / Out of stock -->
          <div v-if="props.product" class="inv-field inv-wide">
            <span id="inv-status-label">{{ t('productStatus') }}</span>
            <div class="inv-status" role="radiogroup" aria-labelledby="inv-status-label">
              <label v-for="option in PRODUCT_STATUSES" :key="option" :class="['inv-status-option', option, { selected: store.draft.product.status === option }]">
                <input v-model="store.draft.product.status" type="radio" name="inv-product-status" :value="option">
                <i aria-hidden="true" />{{ t(STATUS_LABELS[option]) }}
              </label>
            </div>
          </div>
          <FoldSection
            id="inv-product-descriptions" class="inv-wide" :title="`${t('invDescriptions')} *`" :summary="productDescriptionsSummary"
            :invalid="anyError('product', ['descriptionAr', 'descriptionEn'])" :open="foldOpen('product:descriptions')" @update:open="setFold('product:descriptions', $event)"
          >
              <!-- Arabic and English side by side in one row, each with its bullets under it (they stack on a phone). -->
              <div class="inv-pair">
                <div v-for="field in DESCRIPTION_FIELDS" :key="field.key" class="inv-described">
                  <label :class="['inv-field', { invalid: fieldError('product', field.key) }]">
                    <span>{{ t(field.label) }} *</span>
                    <textarea
                      :value="store.draft.product[field.key]" rows="4" maxlength="10000" :dir="field.dir" :lang="field.lang"
                      :aria-invalid="!!fieldError('product', field.key)"
                      @input="store.setDescription(field.key, ($event.target as HTMLTextAreaElement).value)"
                    />
                    <small v-if="fieldError('product', field.key)" class="inv-error">{{ fieldError('product', field.key) }}</small>
                  </label>
                  <DescriptionBullets :bullets="store.draft.product[field.bullets]" :lang="field.lang" :dir="field.dir" :of="t(field.label)" />
                </div>
              </div>
          </FoldSection>
          <!-- No photos or videos of the product's own: its photo is the first photo of its first variant. -->
          <p class="inv-field inv-wide inv-note inv-cover-note"><ImageIcon :size="14" />{{ t('invProductPhotoFromVariant') }}</p>
        </div>

        <!-- Variant tab -->
        <template v-else>
        <div v-for="variant in (store.activeVariant ? [store.activeVariant] : [])" :key="variant.key" class="inv-variant" role="tabpanel">
          <div class="inv-variant-head">
            <strong>{{ t('invVariant') }} {{ store.draft.variants.indexOf(variant) + 1 }}</strong>
            <span v-if="variant.id" class="inv-badge">{{ t('invExistingVariant') }}</span>
            <button
              v-else
              type="button"
              class="inv-icon danger"
              :aria-label="t('invRemoveVariant')"
              :title="t('invRemoveVariant')"
              @click="removeVariant(variant)"
            >
              <Trash2 :size="15" />
            </button>
          </div>

          <section :class="['inv-skus', { invalid: skuError(variant) }]" :aria-label="t('invMerchantSkus')">
            <div class="inv-section-title">
              <strong>{{ t('invMerchantSkus') }} *</strong>
              <small>{{ t('invSkusHint') }}</small>
            </div>

            <ul v-if="variant.skus.length" class="inv-sku-list">
              <li v-for="row in variant.skus" :key="row.key" :class="{ invalid: skuRejected(variant, row) }">
                <Tag :size="13" />
                <code dir="ltr">{{ row.sku }}</code>
                <bdi>{{ row.merchantName }}</bdi>
                <button type="button" class="inv-icon small" :aria-label="t('invRemoveSku')" :title="t('invRemoveSku')" @click="store.removeSku(variant, row)">
                  <X :size="13" />
                </button>
              </li>
            </ul>

            <div v-for="pending in (variant.pending ? [variant.pending] : [])" :key="variant.key" class="inv-sku-entry">
              <label class="inv-field">
                <span>{{ t('invSku') }} *</span>
                <input v-model="pending.sku" maxlength="100" dir="ltr" autocomplete="off" :aria-invalid="!!skuError(variant)" @keydown.enter.prevent="store.confirmSku(variant)">
              </label>
              <label class="inv-field">
                <span>{{ t('invMerchant') }} *</span>
                <EntityAutocomplete
                  v-model="pending.merchantText"
                  v-model:selected-id="pending.merchantId"
                  :items="merchantItems"
                  allow-create
                  :create-option="createMerchant"
                  :create-label="t('invCreateMerchant')"
                  :placeholder="merchantItems.length ? t('invMerchantPlaceholder') : t('invNoMerchants')"
                  :maxlength="160"
                />
              </label>
              <div class="inv-sku-actions">
                <button type="button" class="inv-ok" :aria-label="t('invConfirmSku')" :title="t('invConfirmSku')" @click="store.confirmSku(variant)">
                  <Check :size="16" />
                </button>
                <button
                  v-if="variant.skus.length"
                  type="button"
                  class="inv-icon"
                  :aria-label="t('cancel')"
                  :title="t('cancel')"
                  @click="store.cancelPending(variant)"
                >
                  <X :size="15" />
                </button>
              </div>
            </div>
            <button v-if="!variant.pending" type="button" class="inv-add-sku" :data-invalid="Boolean(skuError(variant))" :aria-label="t('invAddSku')" :title="t('invAddSku')" @click="store.openSkuRow(variant)">
              <Plus :size="15" />{{ t('invAddSku') }}
            </button>
            <small v-if="skuError(variant)" class="inv-error" role="alert">{{ skuError(variant) }}</small>
          </section>

          <!-- Amazon's fulfilment code: only for a variant sold on Amazon (one of its merchants above is Amazon). -->
          <label v-if="showFnSku(variant)" :class="['inv-field', 'inv-fn-sku', { invalid: fieldError(variant.key, 'fnSku') }]">
            <span>{{ t('invFnSkuOptional') }}</span>
            <input v-model="variant.fnSku" maxlength="40" dir="ltr" autocomplete="off" :placeholder="t('invFnSkuPlaceholder')" :aria-invalid="!!fieldError(variant.key, 'fnSku')">
            <small v-if="fieldError(variant.key, 'fnSku')" class="inv-error">{{ fieldError(variant.key, 'fnSku') }}</small>
            <small v-else class="inv-note">{{ t('invFnSkuVariantHint') }}</small>
          </label>

          <div class="inv-grid">
            <FoldSection
              :id="`inv-pricing-${variant.key}`" class="inv-wide" :title="t('invGroupPricing')" :summary="pricingSummary(variant)"
              :invalid="anyError(variant.key, ['price', 'quantity', 'setOf'])" :open="foldOpen(`${variant.key}:pricing`)" @update:open="setFold(`${variant.key}:pricing`, $event)"
            >
              <div class="inv-trio">
                <label :class="['inv-field', { invalid: fieldError(variant.key, 'price') }]">
                  <span>{{ t('invPrice') }} ({{ CURRENCY }}) *</span>
                  <input v-model="variant.price" type="text" inputmode="decimal" dir="ltr" placeholder="0.00" :aria-invalid="!!fieldError(variant.key, 'price')">
                  <small v-if="fieldError(variant.key, 'price')" class="inv-error">{{ fieldError(variant.key, 'price') }}</small>
                </label>
                <label :class="['inv-field', { invalid: fieldError(variant.key, 'quantity') }]">
                  <span>{{ t('invQuantity') }} *</span>
                  <input v-model="variant.quantity" type="text" inputmode="numeric" dir="ltr" placeholder="0" :aria-invalid="!!fieldError(variant.key, 'quantity')">
                  <small v-if="fieldError(variant.key, 'quantity')" class="inv-error">{{ fieldError(variant.key, 'quantity') }}</small>
                </label>
                <label :class="['inv-field', { invalid: fieldError(variant.key, 'setOf') }]">
                  <span>{{ t('invSetOf') }}</span>
                  <input v-model="variant.setOf" type="text" inputmode="numeric" dir="ltr" maxlength="7" :placeholder="t('invSetOfPlaceholder')" :aria-invalid="!!fieldError(variant.key, 'setOf')">
                  <small v-if="fieldError(variant.key, 'setOf')" class="inv-error">{{ fieldError(variant.key, 'setOf') }}</small>
                  <small v-else class="inv-note">{{ t('invSetOfHint') }}</small>
                </label>
              </div>
            </FoldSection>

            <!-- The colour, with the optional style, size and label beside it. -->
            <FoldSection
              :id="`inv-look-${variant.key}`" class="inv-wide" :title="t('invGroupLook')" :summary="lookSummary(variant)"
              :invalid="anyError(variant.key, ['color', 'style', 'size', 'label', 'shape', 'material'])" :open="foldOpen(`${variant.key}:look`)" @update:open="setFold(`${variant.key}:look`, $event)"
            >
              <div class="inv-look">
                <div :class="['inv-field', { invalid: fieldError(variant.key, 'color') }]">
                  <span>{{ t('invColor') }} *</span>
                  <div :class="['inv-color', { invalid: fieldError(variant.key, 'color') }]">
                    <input
                      type="color" :value="variant.colorHex || '#000000'" :aria-label="t('invPickColor')" :title="t('invPickColor')"
                      :aria-invalid="!!fieldError(variant.key, 'color')" @input="onColor(variant, $event)" @change="onColor(variant, $event)"
                    >
                    <span class="inv-color-copy">
                      <!-- The name is editable once a colour was picked; it is saved with the variant (not before). -->
                      <input
                        type="text" maxlength="80" autocomplete="off" :value="variant.colorName" :disabled="!variant.colorHex"
                        :placeholder="variant.colorHex ? t('invColorName') : t('invPickColor')" :aria-label="t('invColorName')"
                        :aria-invalid="!!fieldError(variant.key, 'color') && !!variant.colorHex" @input="onColorName(variant, $event)"
                      >
                      <small>{{ variant.colorHex || t('invColorPickFirst') }}</small>
                    </span>
                  </div>
                  <small v-if="fieldError(variant.key, 'color')" class="inv-error">{{ fieldError(variant.key, 'color') }}</small>
                </div>
                <label :class="['inv-field', { invalid: fieldError(variant.key, 'style') }]">
                  <span>{{ t('invStyleOptional') }}</span>
                  <input v-model="variant.style" maxlength="80" dir="auto" autocomplete="off" :placeholder="t('invStylePlaceholder')" :aria-invalid="!!fieldError(variant.key, 'style')">
                  <small v-if="fieldError(variant.key, 'style')" class="inv-error">{{ fieldError(variant.key, 'style') }}</small>
                </label>
                <label :class="['inv-field', { invalid: fieldError(variant.key, 'size') }]">
                  <span>{{ t('invSizeOptional') }}</span>
                  <input v-model="variant.size" maxlength="40" dir="auto" autocomplete="off" :placeholder="t('invSizePlaceholder')" :aria-invalid="!!fieldError(variant.key, 'size')">
                  <small v-if="fieldError(variant.key, 'size')" class="inv-error">{{ fieldError(variant.key, 'size') }}</small>
                </label>
                <label :class="['inv-field', { invalid: fieldError(variant.key, 'label') }]">
                  <span>{{ t('invLabelOptional') }}</span>
                  <input v-model="variant.label" maxlength="80" dir="auto" autocomplete="off" :placeholder="t('invLabelPlaceholder')" :aria-invalid="!!fieldError(variant.key, 'label')">
                  <small v-if="fieldError(variant.key, 'label')" class="inv-error">{{ fieldError(variant.key, 'label') }}</small>
                </label>
                <label v-for="attr in (['shape', 'material'] as const)" :key="attr"
                  :class="['inv-field', { invalid: fieldError(variant.key, attr) }]">
                  <span>{{ t(attr === 'shape' ? 'invShapeOptional' : 'invMaterialOptional') }}</span>
                  <input v-model="variant[attr]" maxlength="120" dir="auto" autocomplete="off" :aria-invalid="!!fieldError(variant.key, attr)">
                  <small v-if="fieldError(variant.key, attr)" class="inv-error">{{ fieldError(variant.key, attr) }}</small>
                </label>
              </div>
            </FoldSection>

            <!-- The variant's two descriptions, folded: they start as the product's and are opened to change them
                 (opened by themselves while one of them needs fixing). -->
            <FoldSection
              :id="`inv-descriptions-${variant.key}`" class="inv-wide" :title="`${t('invDescriptions')} *`" :summary="descriptionsSummary(variant)"
              :invalid="anyError(variant.key, ['descriptionAr', 'descriptionEn'])" :open="foldOpen(`${variant.key}:descriptions`, false)"
              @update:open="setFold(`${variant.key}:descriptions`, $event)"
            >
              <div class="inv-pair">
                <label v-for="field in DESCRIPTION_FIELDS" :key="field.key" :class="['inv-field', { invalid: fieldError(variant.key, field.key) }]">
                  <span>{{ t(field.label) }} *</span>
                  <textarea v-model="variant[field.key]" rows="3" maxlength="5000" :dir="field.dir" :lang="field.lang" :aria-invalid="!!fieldError(variant.key, field.key)" />
                  <small v-if="fieldError(variant.key, field.key)" class="inv-error">{{ fieldError(variant.key, field.key) }}</small>
                  <small v-else-if="variant[field.key] === store.draft.product[field.key]" class="inv-hint">{{ t('invDescriptionFollows') }}</small>
                </label>
              </div>
            </FoldSection>

            <div class="inv-field inv-wide">
              <MediaPicker
                :scope="variant.key" :owner="variant" :label="`${t('invVariant')} ${store.draft.variants.indexOf(variant) + 1}${variant.colorName ? ` · ${variant.colorName}` : ''}`"
                :photo-error="mediaError(variant.key, 'photo')" :video-error="mediaError(variant.key, 'video')"
              />
            </div>

            <div class="inv-field inv-wide inv-barcode">
              <span>{{ t('invBarcode') }}</span>
              <div v-if="barcodeOf(variant)?.barcode" class="inv-barcode-box">
                <img :src="api.apiUrl(barcodeOf(variant)!.barcode_image!)" :alt="barcodeOf(variant)!.barcode!" width="190" height="64">
                <code dir="ltr">{{ barcodeOf(variant)!.barcode }}</code>
              </div>
              <small v-else class="inv-hint">{{ t('invBarcodeAuto') }}</small>
            </div>
          </div>
        </div>
        </template>

        <p v-if="!store.draft.variants.length && store.draft.active === 'product'" class="inv-hint">{{ t('invVariantsHint') }}</p>
        <p v-if="submitMessage && store.ui.submitKey !== 'invDuplicate'" ref="alertBox" class="inv-alert" role="alert" tabindex="-1">
          <TriangleAlert :size="15" /><span>{{ submitMessage }}</span>
        </p>
        </div>

        <footer class="inv-footer">
          <span class="inv-autosave" aria-live="polite">
            <template v-if="savedTime"><CloudCheck :size="14" />{{ t('invDraftSaved').replace('{time}', savedTime) }}</template>
          </span>
          <button type="button" :class="['inv-secondary', { danger: confirmDiscard }]" @click="discard">
            {{ confirmDiscard ? t('invDiscardConfirm') : t('invDiscard') }}
          </button>
          <button type="submit" class="inv-primary" :disabled="!!busy">
            {{ store.isEdit ? t('invSaveChanges') : t('invSubmit') }}
          </button>
        </footer>
      </form>
    </section>
  </div>
  </UApp>
</template>

<style scoped>
.inv-backdrop { position: fixed; inset: 0; z-index: 120; display: grid; place-items: center; padding: 16px; background: var(--scrim); backdrop-filter: blur(3px); }
.inv-modal { width: min(1200px, 100%); max-height: calc(100dvh - 32px); display: flex; flex-direction: column; overflow: hidden; border: 1px solid var(--line); border-radius: var(--radius-xl); background: var(--panel); color: var(--text); box-shadow: var(--shadow); animation: inv-pop var(--dur-base) var(--ease-out); }
.inv-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; padding: 20px 22px 14px; }
.inv-header p { margin: 0 0 2px; color: var(--muted); font-size: 12.5px; }
.inv-header h2 { margin: 0; font-size: 19px; }
.inv-header-actions { display: flex; align-items: center; gap: 10px; flex: none; }
.inv-header .inv-outline { height: 34px; padding-inline: 12px; font-size: 13px; } /* same height as the close button beside it */

/* Tabs in rows of up to 7 (a new row below for more); room around them so borders, corners and shadows show in full. */
.inv-tabs { flex: none; display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 9px 8px; max-height: 196px; padding: 7px 22px 14px; overflow-y: auto; border-bottom: 1px solid var(--line); scrollbar-width: thin; }
.inv-tablist { display: contents; } /* its tabs and Add variant share the rows */
.inv-tab, .inv-chip { flex: none; display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-width: 0; height: 40px; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel-2); color: var(--muted); font: inherit; font-size: 13px; font-weight: 700; cursor: pointer; box-shadow: 0 1px 2px rgb(0 0 0 / .08), 0 3px 8px rgb(0 0 0 / .07); transition: border-color var(--dur-fast), background var(--dur-fast), color var(--dur-fast), box-shadow var(--dur-fast), transform var(--dur-fast); }
.inv-tabs .inv-tab, .inv-tabs .inv-chip { width: 100%; padding-inline: 8px; }
.inv-tab:hover:not(:disabled), .inv-chip:hover { box-shadow: 0 2px 4px rgb(0 0 0 / .1), 0 6px 14px rgb(0 0 0 / .1); transform: translateY(-1px); }
.inv-tab.active, .inv-chip.active { box-shadow: 0 4px 14px color-mix(in srgb, var(--accent) 28%, transparent); }
.inv-tab.invalid, .inv-chip.invalid { box-shadow: 0 3px 10px color-mix(in srgb, var(--danger) 18%, transparent); }
.inv-tab { padding-inline: 13px; white-space: nowrap; overflow: hidden; }
.inv-tab svg { flex: none; }
.inv-tab:hover:not(:disabled), .inv-chip:hover { border-color: var(--accent-border); color: var(--text); }
.inv-tab.active, .inv-chip.active { border-color: var(--accent); background: var(--accent-soft); color: var(--accent-text); }
.inv-tab.invalid, .inv-chip.invalid { border-color: var(--danger); background: var(--danger-soft); }
.inv-tab-add { gap: 5px; border-style: dashed; color: var(--accent-text); font-size: 12.5px; }
.inv-tab-add.locked { border-style: solid; background: var(--panel-3); color: var(--muted-2); cursor: not-allowed; }
.inv-tab-add.needed { border-color: var(--danger); color: var(--danger); }
.inv-tab:disabled { opacity: .5; cursor: not-allowed; }
.inv-tabs .inv-chip { position: relative; justify-content: flex-start; padding: 4px; padding-inline-end: 8px; }
.inv-chip img, .inv-chip-swatch { width: 30px; height: 30px; flex: none; border-radius: 7px; object-fit: cover; border: 1px solid var(--line); }
.inv-chip-label { min-width: 0; overflow: hidden; text-overflow: ellipsis; font-variant-numeric: tabular-nums; white-space: nowrap; }
.inv-chip-cell { position: relative; min-width: 0; }
/* Delete: a small round button on the tab's top-left corner in both languages; the warning badge takes the top-right. */
.inv-chip-delete {
  position: absolute; top: -6px; left: -6px; z-index: 1; display: grid; place-items: center; width: 18px; height: 18px; padding: 0;
  border: 1px solid var(--line); border-radius: 50%; background: var(--panel); color: var(--muted); cursor: pointer;
  box-shadow: 0 1px 3px rgb(0 0 0 / .15); transition: color var(--dur-fast), background var(--dur-fast), border-color var(--dur-fast), transform var(--dur-fast);
}
.inv-chip-delete:hover, .inv-chip-delete:focus-visible { border-color: var(--danger); background: var(--danger); color: #fff; transform: scale(1.12); }
.inv-chip-delete:focus-visible { outline: 2px solid color-mix(in srgb, var(--danger) 40%, transparent); outline-offset: 1px; }
.inv-chip-alert { position: absolute; top: -6px; right: -6px; box-sizing: content-box; padding: 2px; border-radius: 50%; background: var(--panel); color: var(--danger); box-shadow: 0 1px 3px rgb(0 0 0 / .15); } /* a corner badge: the label keeps its room */

.inv-form { display: flex; flex-direction: column; flex: 1; min-height: 0; }
.inv-body { display: grid; align-content: start; gap: 16px; flex: 1; min-height: 0; padding: 18px 22px 20px; overflow-y: auto; }
.inv-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
/* The Arabic and English descriptions (product and variant) share one row, two equal columns. */
.inv-pair { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; align-items: start; }
.inv-described { display: grid; gap: 10px; min-width: 0; }
/* Folded groups (FoldSection): the colour (wider) with the optional style and size beside it; price, quantity, set of. */
/* Colour and style, then size and label (two by two). */
.inv-look { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; align-items: start; }
.inv-trio { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; align-items: start; }
.inv-fn-sku { max-width: 420px; }
.inv-wide { grid-column: 1 / -1; }
.inv-field { display: grid; align-content: start; gap: 6px; min-width: 0; font-size: 13px; font-weight: 650; color: var(--muted); } /* a message beside it doesn't stretch the input */
.inv-field input:not([type='color']):not([type='file']), .inv-field textarea {
  width: 100%; min-height: 40px; padding: 9px 12px; border: 1px solid var(--line); border-radius: var(--radius-sm);
  background: var(--input-bg); color: var(--text); font: inherit; font-weight: 500;
}
.inv-field textarea { resize: vertical; line-height: 1.7; font-size: 14px; font-weight: 500; letter-spacing: 0; }
.inv-field input:focus-visible, .inv-field textarea:focus-visible { outline: none; border-color: var(--accent); box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 18%, transparent); }
/* A wrong field: red border and tint, red label, its message right under it (!important: the theme styles every
   .admin-content input with !important, and its focus ring too). */
.inv-field.invalid > span, .inv-field.invalid > label { color: var(--danger); }
.inv-field input[aria-invalid='true']:not([type='color']):not([type='file']), .inv-field textarea[aria-invalid='true'] {
  border-color: var(--danger) !important; background: color-mix(in srgb, var(--danger-soft) 55%, var(--input-bg)) !important;
}
.inv-field input[aria-invalid='true']:not([type='color']):not([type='file']):focus, .inv-field textarea[aria-invalid='true']:focus {
  border-color: var(--danger) !important; box-shadow: 0 0 0 4px color-mix(in srgb, var(--danger) 22%, transparent) !important;
}
.inv-color input[aria-invalid='true'] { border-color: var(--danger) !important; }
.inv-modal :deep(.inv-error) { display: flex; align-items: flex-start; gap: 5px; color: var(--danger); font-size: 12.5px; font-weight: 650; animation: inv-pop var(--dur-fast) var(--ease-out); }
.inv-modal :deep(.inv-error)::before { content: '!'; flex: none; display: grid; place-items: center; width: 15px; height: 15px; margin-top: 1px; border-radius: 50%; background: var(--danger); color: #fff; font-size: 10.5px; font-weight: 900; }


.inv-variant { display: grid; gap: 16px; }
.inv-variant-head { display: flex; align-items: center; gap: 10px; }
.inv-variant-head strong { font-size: 16px; }
.inv-variant-head .inv-icon { margin-inline-start: auto; }
.inv-badge { margin-inline-start: auto; padding: 3px 10px; border-radius: 99px; background: var(--panel-3); color: var(--muted); font-size: 12px; font-weight: 800; }

.inv-skus { display: grid; gap: 10px; padding: 14px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); }
.inv-skus.invalid { border-color: var(--danger); }
.inv-skus.invalid .inv-section-title strong { color: var(--danger); }
.inv-sku-list li.invalid { border-color: var(--danger); background: var(--danger-soft); color: var(--danger); }
.inv-add-sku[data-invalid='true'] { border-color: var(--danger); color: var(--danger); }
.inv-section-title { display: grid; gap: 2px; }
.inv-section-title strong { font-size: 14px; }
.inv-section-title small, .inv-hint { color: var(--muted); font-size: 12px; }
.inv-note { color: var(--muted); font-size: 12px; line-height: 1.5; }
.inv-cover-note { display: flex; align-items: center; gap: 7px; margin: 0; padding: 10px 12px; border: 1px dashed var(--line-strong); border-radius: var(--radius-sm); font-size: 12.5px; }
.inv-sku-list { display: flex; flex-wrap: wrap; gap: 8px; margin: 0; padding: 0; list-style: none; }
.inv-sku-list li { display: inline-flex; align-items: center; gap: 7px; padding: 4px; padding-inline-start: 10px; border: 1px solid var(--accent-border); border-radius: 99px; background: var(--panel); font-size: 12.5px; animation: inv-pop var(--dur-base) var(--ease-out); }
.inv-sku-list svg { color: var(--accent-text); }
.inv-sku-list code { font-weight: 800; }
.inv-sku-list bdi { color: var(--muted); }
.inv-sku-entry { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.3fr) auto; align-items: end; gap: 10px; }
.inv-sku-actions { display: flex; gap: 6px; padding-bottom: 1px; }
.inv-status { display: flex; flex-wrap: wrap; gap: 8px; }
.inv-status-option { position: relative; display: inline-flex; align-items: center; gap: 8px; height: 38px; padding-inline: 14px; border: 1px solid var(--line); border-radius: 99px; background: var(--panel-2); color: var(--muted); font-size: 13px; font-weight: 700; cursor: pointer; transition: border-color var(--dur-fast), background var(--dur-fast), color var(--dur-fast); }
.inv-status-option input { position: absolute; opacity: 0; pointer-events: none; }
.inv-status-option i { width: 9px; height: 9px; border-radius: 50%; background: var(--muted-2); }
.inv-status-option.in_stock i { background: var(--success); }
.inv-status-option.out_of_stock i { background: var(--danger); }
.inv-status-option.selected { border-color: var(--accent); background: var(--accent-soft); color: var(--text); }
.inv-status-option:focus-within { outline: 2px solid var(--accent); outline-offset: 2px; }
/* The merchant picker (Nuxt UI input) matches the 40px SKU input beside it. */
.inv-field :deep(.entity-autocomplete input), .inv-field.entity-autocomplete :deep(input) { min-height: 40px; font: inherit; font-weight: 500; }
.inv-ok { width: 38px; height: 38px; display: grid; place-items: center; border: 1px solid var(--accent-dark); border-radius: var(--radius-sm); background: var(--accent); color: var(--accent-contrast); cursor: pointer; }
.inv-add-sku { justify-self: start; display: inline-flex; align-items: center; gap: 6px; height: 34px; padding-inline: 12px; border: 1px dashed var(--accent-border); border-radius: var(--radius-sm); background: transparent; color: var(--accent-text); font: inherit; font-size: 13px; font-weight: 700; cursor: pointer; }

.inv-color { display: flex; align-items: center; gap: 12px; min-height: 52px; padding: 7px 10px; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--input-bg); }
.inv-color.invalid { border-color: var(--danger); background: color-mix(in srgb, var(--danger-soft) 55%, var(--panel-2)); }
.inv-color input[type='color'] { width: 40px; height: 36px; flex: none; padding: 0; border: 1px solid var(--line); border-radius: 8px; background: none; cursor: pointer; }
.inv-color-copy { display: grid; gap: 4px; flex: 1; min-width: 0; }
.inv-color-copy input { min-height: 36px; }
.inv-color-copy input:disabled { opacity: .6; cursor: not-allowed; }
.inv-barcode-box { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; padding: 10px 12px; border: 1px solid var(--line); border-radius: var(--radius-sm); background: #fff; }
.inv-barcode-box img { max-width: 100%; height: auto; }
.inv-barcode-box code { color: #111; font-size: 13px; font-weight: 700; letter-spacing: .06em; }
.inv-color-copy small { color: var(--muted); font-size: 12px; font-variant-numeric: tabular-nums; direction: ltr; text-align: start; }

.inv-icon { width: 34px; height: 34px; flex: none; display: grid; place-items: center; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel); color: var(--muted); cursor: pointer; }
.inv-icon.small { width: 24px; height: 24px; border-radius: 99px; }
.inv-icon.danger:hover { border-color: var(--danger); color: var(--danger); }
.inv-icon:disabled { opacity: .5; cursor: not-allowed; }

.inv-restored, .inv-hint { display: flex; align-items: center; gap: 7px; margin: 0; color: var(--muted); font-size: 13px; }
.inv-restored { padding: 9px 12px; border-radius: var(--radius-sm); background: var(--accent-soft); color: var(--accent-text); }
.inv-imported { display: flex; align-items: flex-start; gap: 10px; padding: 10px 12px; border: 1px solid var(--accent-border); border-radius: var(--radius-sm); background: var(--accent-soft); color: var(--accent-text); font-size: 13px; }
.inv-imported svg { flex: none; margin-top: 2px; }
.inv-imported div { display: grid; gap: 4px; min-width: 0; }
.inv-imported p { margin: 0; line-height: 1.5; }
.inv-imported a { color: inherit; font-weight: 800; margin-inline-start: 6px; }
.inv-alert { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin: 0; padding: 10px 12px; border-radius: var(--radius-sm); background: var(--danger-soft); color: var(--danger); font-size: 13px; }
.inv-alert[tabindex] { justify-content: flex-start; border: 1px solid var(--danger); font-weight: 650; outline: none; }
.inv-alert svg { flex: none; }
.inv-alert button { border: 0; background: transparent; color: inherit; font: inherit; font-weight: 800; cursor: pointer; text-decoration: underline; }

.inv-footer { display: flex; align-items: center; justify-content: flex-end; gap: 10px; flex-wrap: wrap; padding: 14px 22px; border-top: 1px solid var(--line); background: var(--panel); }
.inv-autosave { display: inline-flex; align-items: center; gap: 6px; margin-inline-end: auto; color: var(--muted); font-size: 12.5px; }
.inv-autosave svg { color: var(--success); }
.inv-secondary, .inv-primary, .inv-outline { display: inline-flex; align-items: center; gap: 7px; height: 40px; padding-inline: 16px; border-radius: var(--radius-sm); font: inherit; font-weight: 700; cursor: pointer; }
.inv-secondary { border: 1px solid var(--line); background: var(--panel); color: var(--text); }
.inv-secondary.danger { border-color: var(--danger); background: var(--danger-soft); color: var(--danger); }
.inv-primary { border: 1px solid var(--accent-dark); background: var(--accent); color: var(--accent-contrast); }
.inv-outline { border: 1px solid var(--accent); background: transparent; color: var(--accent-text); transition: background var(--dur-fast), color var(--dur-fast), border-color var(--dur-fast); }
.inv-outline:hover:not(:disabled) { background: var(--accent-soft); }
.inv-outline:disabled { border-color: var(--line-strong); color: var(--muted-2); }
.inv-send { display: inline-flex; } /* carries the "why it is off" tooltip: a disabled button shows none of its own */
.inv-primary:disabled, .inv-secondary:disabled, .inv-outline:disabled { opacity: .55; cursor: not-allowed; }
@keyframes inv-pop { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }

.inv-duplicate { display: flex; align-items: center; gap: 9px; flex-wrap: wrap; margin: 0; padding: 10px 12px; border: 1px solid var(--warning); border-radius: var(--radius-sm); background: var(--warning-soft); color: var(--warning); font-size: 13px; font-weight: 650; }
.inv-duplicate span { flex: 1 1 220px; }
.inv-duplicate button { height: 32px; padding-inline: 12px; border: 1px solid var(--warning); border-radius: var(--radius-sm); background: var(--panel); color: var(--text); font: inherit; font-weight: 750; cursor: pointer; }

/* Narrow columns: Product and Add variant take two places each, so their words and icons fit. */
@media (max-width: 900px) { .inv-tabs .inv-tab { grid-column: span 2; } }
@media (max-width: 600px) {
  .inv-backdrop { padding: 0; align-items: end; }
  .inv-modal { max-height: 100dvh; border-radius: var(--radius-xl) var(--radius-xl) 0 0; }
  .inv-header, .inv-body { padding-inline: 16px; }
  .inv-tabs { grid-template-columns: repeat(4, minmax(0, 1fr)); padding-inline: 16px; }
  .inv-grid, .inv-look, .inv-trio, .inv-pair { grid-template-columns: 1fr; }
  .inv-sku-entry { grid-template-columns: 1fr; }
  .inv-sku-actions { justify-content: flex-end; }
  .inv-footer { padding-inline: 16px; }
  .inv-footer .inv-primary { flex: 1; justify-content: center; }
  .inv-header { flex-wrap: wrap; } /* a narrow screen: the button wraps under the title instead of squeezing it */
  .inv-header-actions { margin-inline-start: auto; }
}
</style>
