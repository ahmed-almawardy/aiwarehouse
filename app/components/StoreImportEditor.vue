<script setup lang="ts">
/**
 * One imported product on the preview page: its details and each variant, every field red (wrong) or light yellow
 * (required and empty) until it is fixed. Edits are saved as they are made (a moment after typing stops, or on leaving
 * a field) and the checks come back with them. For a product AI Warehouse has, the changes show what it has now, and a
 * quantity or price change is applied only when its box is ticked. A skipped product says why and can be read again.
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { CircleAlert, ExternalLink, ImageOff, ImagePlus, LoaderCircle, RotateCcw, Trash2, TriangleAlert, X } from '@lucide/vue'
import FoldSection from './FoldSection.vue'
import StoreImportField from './StoreImportField.vue'
import { useAdminApi } from '~/composables/useAdminApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import type { ImportProductFields, ImportVariant, ItemPatch, StoreImportItem } from '~/composables/useStoreImportApi'
import { arabicColorName } from '~/utils/arabicColors'
import { fieldState, variantProblems } from '~/utils/storeImport'

const props = defineProps<{ item: StoreImportItem; editable: boolean; saving: boolean; retrying: boolean }>()
/** ``patch`` names its product: an edit still waiting when another product is opened goes to the right one. */
const emit = defineEmits<{ patch: [itemId: string, patch: ItemPatch]; photo: [key: string, file: File]; retry: [] }>()
const { t, locale, arrow } = useAppPreferences()
/** A photo kept with the import is on the API's server (like every media file); a store's photo is a full address. */
const { apiUrl } = useAdminApi()
const src = (value: string | null) => (value ? (value.startsWith('/') ? apiUrl(value) : value) : '')

type Form = { product: ImportProductFields; variants: ImportVariant[] }
const form = ref<Form>(copy(props.item))
function copy(item: StoreImportItem): Form {
  return { product: { ...item.product }, variants: item.variants.map(variant => ({ ...variant, photos: [...variant.photos] })) }
}
// Another product: its own fields. The same one (a save came back): only what the server decides (checks, photos).
watch(() => props.item, (next, before) => {
  if (!before || next.id !== before.id) {
    if (before) flushNow(before.id)
    form.value = copy(next)
    typedName.value = {}
    folds.value = {}
    return
  }
  for (const variant of form.value.variants) {
    const fresh = next.variants.find(entry => entry.key === variant.key)
    if (fresh) {
      variant.photos = [...fresh.photos]
      variant.existing_id = fresh.existing_id // another SKU may be another product's variant (matched again)
    }
  }
})

/* Edits are sent together a moment after typing stops, or at once on leaving a field. */
let pending: ItemPatch = {}
let timer: ReturnType<typeof setTimeout> | undefined
function queue(patch: ItemPatch, now = false) {
  if (patch.product) pending.product = { ...pending.product, ...patch.product }
  for (const change of patch.variants ?? []) {
    const list = pending.variants ?? (pending.variants = [])
    const found = list.find(entry => entry.key === change.key)
    if (found) Object.assign(found, change)
    else list.push({ ...change })
  }
  if (patch.include !== undefined) pending.include = patch.include
  clearTimeout(timer)
  if (now) flushNow()
  else timer = setTimeout(flushNow, 700)
}
function flushNow(itemId = props.item.id) {
  clearTimeout(timer)
  if (!pending.product && !pending.variants && pending.include === undefined) return
  const patch = pending
  pending = {}
  emit('patch', itemId, patch)
}
defineExpose({ flush: () => flushNow() })
onBeforeUnmount(() => flushNow())

const setProduct = (field: keyof ImportProductFields, value: string) => {
  form.value.product[field] = value
  queue({ product: { [field]: value } })
}
const setVariant = <K extends keyof ImportVariant>(variant: ImportVariant, field: K, value: ImportVariant[K], now = false) => {
  variant[field] = value
  queue({ variants: [{ key: variant.key, [field]: value }] }, now)
}
/* The colour name, as on Add / Edit product: the colour picker names the colour (Arabic), unless the person typed a
   name of their own. A name from the store, or one that is not the colour's own name, counts as typed. */
const HEX = /^#[0-9a-f]{6}$/i
const typedName = ref<Record<string, boolean>>({})
const nameTyped = (variant: ImportVariant) => typedName.value[variant.key]
  ?? (Boolean(variant.color_name.trim()) && variant.color_name !== arabicColorName(variant.color_hex))
function setColour(variant: ImportVariant, value: string, now = false) {
  const hex = value.toUpperCase()
  const named = !nameTyped(variant) && HEX.test(hex) // checked before the colour changes (its old name)
  variant.color_hex = hex
  const change: Partial<ImportVariant> & { key: string } = { key: variant.key, color_hex: hex }
  if (named) {
    variant.color_name = change.color_name = arabicColorName(hex)
    typedName.value[variant.key] = false
  }
  queue({ variants: [change] }, now)
}
function setColourName(variant: ImportVariant, name: string) {
  typedName.value[variant.key] = Boolean(name.trim()) // emptied: the next colour picked names it again
  setVariant(variant, 'color_name', name)
}
/** The variant's own page in the store (an https address only). */
const storeLink = (variant: ImportVariant) => (variant.source_url && /^https:\/\//i.test(variant.source_url) ? variant.source_url : '')

/* The variant's fields fold in two groups. A group with something to fix is open (and stays open once it was, so it
   does not close under the person's hands when the last field is fixed); a complete one starts folded. */
const GROUPS = { main: ['sku', 'color_name', 'color_hex', 'style', 'size', 'label'], stock: ['set_of', 'fn_sku', 'price', 'quantity'] } as const
type Group = keyof typeof GROUPS
const folds = ref<Record<string, boolean>>({})
const foldId = (variant: ImportVariant, group: Group) => `sv-${props.item.id}-${variant.key}-${group}`
const groupIssues = (variant: ImportVariant, group: Group) => GROUPS[group].some(field => fieldState(props.item, `variants.${variant.key}.${field}`).state)
watch(() => props.item.check, () => {
  for (const variant of form.value.variants) {
    for (const group of Object.keys(GROUPS) as Group[]) {
      if (groupIssues(variant, group)) folds.value[foldId(variant, group)] = true
    }
  }
}, { immediate: true })
const groupSummary = (variant: ImportVariant, group: Group) => (group === 'main'
  ? [variant.sku, variant.color_name, variant.color_hex, variant.style, variant.size, variant.label]
  : [variant.set_of && t('invSetOfShort').replace('{count}', variant.set_of), variant.fn_sku, variant.price && `${variant.price} EGP`,
      variant.quantity && `${t('invQuantity')}: ${variant.quantity}`]
).filter(Boolean).map(part => `\u2068${part}\u2069`).join(' · ') // each part in its own direction (an Arabic name beside "#8E8E93")

/** The photos kept, in their order (the API keeps those it knows). */
const removePhoto = (variant: ImportVariant, url: string) => setVariant(variant, 'photos', variant.photos.filter(photo => photo.url !== url), true)
function addPhoto(variant: ImportVariant, event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file) emit('photo', variant.key, file)
}

const isNew = computed(() => !props.item.current)
const current = computed(() => props.item.current)
const nowOf = (field: keyof ImportProductFields) => (current.value ? String(current.value[field] ?? '') : null)
const variantNow = (variant: ImportVariant, field: string) => (variant.existing_id && current.value ? String(current.value.variants[variant.existing_id]?.[field] ?? '') : null)
const showFnSku = computed(() => props.item.source === 'amazon')
const title = computed(() => (locale.value === 'ar' && props.item.product.name_ar) || props.item.product.name || t('siUnnamed'))
const problems = (variant: ImportVariant) => variantProblems(props.item, variant.key)
const variantState = (variant: ImportVariant) => {
  if (!variant.include) return 'off'
  const found = problems(variant)
  return found.errors ? 'error' : found.missing ? 'missing' : 'ready'
}
const photoNote = (variant: ImportVariant) => fieldState(props.item, `variants.${variant.key}.photos`)
/** The store's quantity / price differ from what AI Warehouse has: offered to apply. */
const differs = (variant: ImportVariant, field: 'quantity' | 'price') => Boolean(props.item.changes?.variants[variant.key]?.includes(field))
const open = ref<Record<string, boolean>>({})
const productError = computed(() => props.item.check.errors['product.variants'] || props.item.check.errors['product.save'])
</script>

<template>
  <article class="se" :aria-label="title">
    <header class="se-head">
      <span class="se-photo">
        <img v-if="item.photo" :src="src(item.photo)" :alt="title" v-lightbox>
        <ImageOff v-else :size="20" />
      </span>
      <div class="se-title">
        <h2 dir="auto">{{ title }}</h2>
        <p>
          <span v-if="item.status === 'skipped'" class="se-pill skipped">{{ t('siTab_skipped') }}</span>
          <span v-else-if="item.status === 'saved'" class="se-pill saved">{{ t('siTab_saved') }}</span>
          <span v-else :class="['se-pill', item.outcome || 'new']">{{ t(`siTab_${item.outcome || 'new'}`) }}</span>
          <span v-if="item.brand" dir="auto">{{ item.brand }}</span>
          <a :href="item.source_url" target="_blank" rel="noopener noreferrer"><ExternalLink :size="13" />{{ t('siOpenInStore') }}</a>
        </p>
      </div>
      <label v-if="item.status === 'ready'" class="se-include">
        <input type="checkbox" :checked="item.include" :disabled="!editable" @change="queue({ include: ($event.target as HTMLInputElement).checked }, true)">
        <span>{{ t('siSaveProduct') }}</span>
      </label>
    </header>

    <!-- Skipped: why, and read it again. -->
    <section v-if="item.status === 'skipped'" class="se-skipped" role="alert">
      <TriangleAlert :size="18" />
      <div>
        <strong>{{ t(`importError_${item.error_reason}`) !== `importError_${item.error_reason}` ? t(`importError_${item.error_reason}`) : t('siSkippedGeneric') }}</strong>
        <small dir="ltr">{{ item.error_message }}</small>
      </div>
      <button type="button" :disabled="!editable || retrying" @click="emit('retry')">
        <LoaderCircle v-if="retrying" :size="15" class="se-spin" /><RotateCcw v-else :size="15" />{{ t('siRetry') }}
      </button>
    </section>

    <template v-else>
      <p v-if="!item.include" class="se-note">{{ t('siLeftOut') }}</p>
      <p v-else-if="!isNew" class="se-note info">{{ t('siExisting') }}</p>
      <p v-if="productError" class="se-note error" role="alert"><CircleAlert :size="15" />{{ t(`siErr_${productError}`) }}<template v-if="item.check.save_message"> ({{ item.check.save_message }})</template></p>

      <fieldset class="se-card" :disabled="!editable || !item.include">
        <legend>{{ t('siProductDetails') }}</legend>
        <div class="se-grid">
          <StoreImportField :model-value="form.product.name" :label="t('invTitleEn')" path="product.name" :item="item" dir="ltr" required :now="nowOf('name')" :maxlength="255" @update:model-value="setProduct('name', $event)" @commit="flushNow()" />
          <StoreImportField :model-value="form.product.name_ar" :label="t('invTitleAr')" path="product.name_ar" :item="item" dir="rtl" required :now="nowOf('name_ar')" :maxlength="255" @update:model-value="setProduct('name_ar', $event)" @commit="flushNow()" />
          <StoreImportField :model-value="form.product.brand" :label="t('invBrandOptional')" path="product.brand" :item="item" :now="nowOf('brand')" :maxlength="160" @update:model-value="setProduct('brand', $event)" @commit="flushNow()" />
          <StoreImportField :model-value="form.product.category" :label="t('invCategory')" path="product.category" :item="item" required :now="nowOf('category')" :maxlength="80" @update:model-value="setProduct('category', $event)" @commit="flushNow()" />
          <StoreImportField v-if="showFnSku" :model-value="form.product.fn_sku" :label="t('invFnSkuOptional')" path="product.fn_sku" :item="item" dir="ltr" :now="nowOf('fn_sku')" :maxlength="40" @update:model-value="setProduct('fn_sku', $event)" @commit="flushNow()" />
        </div>
        <div class="se-grid two">
          <StoreImportField :model-value="form.product.description_ar" :label="t('invDescriptionAr')" path="product.description_ar" :item="item" dir="rtl" multiline required :now="nowOf('description_ar')" @update:model-value="setProduct('description_ar', $event)" @commit="flushNow()" />
          <StoreImportField :model-value="form.product.description_en" :label="t('invDescriptionEn')" path="product.description_en" :item="item" dir="ltr" multiline required :now="nowOf('description_en')" @update:model-value="setProduct('description_en', $event)" @commit="flushNow()" />
        </div>
      </fieldset>

      <section class="se-variants" :aria-label="t('siVariants')">
        <h3>{{ t('siVariants') }} <span>({{ form.variants.filter(variant => variant.include).length }}/{{ form.variants.length }})</span></h3>
        <article v-for="variant in form.variants" :key="variant.key" :class="['sv', `sv-${variantState(variant)}`]">
          <header class="sv-head">
            <label class="sv-include" :title="t('siSaveVariant')">
              <input type="checkbox" :checked="variant.include" :disabled="!editable || !item.include" :aria-label="`${t('siSaveVariant')}: ${variant.color_name || variant.sku}`" @change="setVariant(variant, 'include', ($event.target as HTMLInputElement).checked, true)">
            </label>
            <i class="sv-swatch" :style="{ backgroundColor: /^#[0-9a-f]{6}$/i.test(variant.color_hex) ? variant.color_hex : 'transparent' }" />
            <strong dir="auto">{{ variant.color_name || t('siNoColour') }}</strong>
            <span v-if="variant.label" class="sv-label-chip" dir="auto">{{ variant.label }}</span>
            <code dir="ltr">{{ variant.sku }}</code>
            <a v-if="storeLink(variant)" class="sv-link" :href="storeLink(variant)" target="_blank" rel="noopener noreferrer" :title="storeLink(variant)" :aria-label="`${t('siOpenInStore')}: ${variant.color_name || variant.sku}`">
              <ExternalLink :size="13" />{{ t('siOpenInStore') }}
            </a>
            <span :class="['se-pill', variant.existing_id ? 'unchanged' : 'new']">{{ variant.existing_id ? t('siVariantExisting') : t('siVariantNew') }}</span>
            <span v-if="variant.include && problems(variant).errors" class="sv-count error">{{ t('siErrors').replace('{count}', String(problems(variant).errors)) }}</span>
            <span v-if="variant.include && problems(variant).missing" class="sv-count missing">{{ t('siMissing').replace('{count}', String(problems(variant).missing)) }}</span>
          </header>

          <fieldset v-if="variant.include" class="sv-body" :disabled="!editable || !item.include">
            <!-- Photos: the store's (kept with the import), and any of the person's own. An existing variant keeps its own. -->
            <div class="sv-photos" :class="photoNote(variant).state && `sv-photos-${photoNote(variant).state}`">
              <span class="sv-label">{{ t('siPhotos') }}<template v-if="!variant.existing_id"> *</template></span>
              <ul>
                <li v-for="photo in variant.photos" :key="photo.url" :class="{ waiting: !photo.file }">
                  <img :src="src(photo.src)" :alt="variant.color_name" loading="lazy" v-lightbox>
                  <small v-if="!photo.file">{{ t('siPhotoWaiting') }}</small>
                  <button type="button" :aria-label="t('siRemovePhoto')" :title="t('siRemovePhoto')" @click="removePhoto(variant, photo.url)"><X :size="13" /></button>
                </li>
                <li class="sv-add">
                  <label :title="t('siAddPhoto')">
                    <ImagePlus :size="18" /><span>{{ t('siAddPhoto') }}</span>
                    <input type="file" accept="image/jpeg,image/png,image/webp" @change="addPhoto(variant, $event)">
                  </label>
                </li>
              </ul>
              <small v-if="photoNote(variant).state" class="sv-photo-note">{{ t('siPhotosRequired') }}</small>
              <small v-else-if="variant.existing_id" class="sv-photo-note muted">{{ t('siPhotosKept') }}</small>
            </div>

            <FoldSection
              :id="foldId(variant, 'main')" :title="t('siGroupMain')" :summary="groupSummary(variant, 'main')" :invalid="groupIssues(variant, 'main')"
              :open="folds[foldId(variant, 'main')] ?? false" @update:open="folds[foldId(variant, 'main')] = $event"
            >
              <div class="se-grid">
                <StoreImportField :model-value="variant.sku" :label="t('invSku')" :path="`variants.${variant.key}.sku`" :item="item" dir="ltr" required :maxlength="100" @update:model-value="setVariant(variant, 'sku', $event)" @commit="flushNow()" />
                <StoreImportField :model-value="variant.color_name" :label="t('siColourName')" :path="`variants.${variant.key}.color_name`" :item="item" :required="!variant.existing_id" :now="variantNow(variant, 'color_name')" :maxlength="80" @update:model-value="setColourName(variant, $event)" @commit="flushNow()" />
                <div class="sv-colour">
                  <StoreImportField :model-value="variant.color_hex" :label="t('siColour')" :path="`variants.${variant.key}.color_hex`" :item="item" dir="ltr" :required="!variant.existing_id" :now="variantNow(variant, 'color_hex')" :maxlength="7" placeholder="#000000" @update:model-value="setColour(variant, $event)" @commit="flushNow()" />
                  <input type="color" :value="HEX.test(variant.color_hex) ? variant.color_hex : '#000000'" :aria-label="t('invPickColor')" :title="t('invPickColor')" @change="setColour(variant, ($event.target as HTMLInputElement).value, true)">
                </div>
                <StoreImportField :model-value="variant.style" :label="t('invStyleOptional')" :path="`variants.${variant.key}.style`" :item="item" :now="variantNow(variant, 'style')" :maxlength="80" @update:model-value="setVariant(variant, 'style', $event)" @commit="flushNow()" />
                <StoreImportField :model-value="variant.size" :label="t('invSizeOptional')" :path="`variants.${variant.key}.size`" :item="item" :now="variantNow(variant, 'size')" :maxlength="40" @update:model-value="setVariant(variant, 'size', $event)" @commit="flushNow()" />
                <!-- What else the store shows for the variant ("2" of "Number of Items"): its label, never its colour. -->
                <StoreImportField :model-value="variant.label" :label="t('invLabelOptional')" :path="`variants.${variant.key}.label`" :item="item" :now="variantNow(variant, 'label')" :maxlength="80" :placeholder="t('invLabelPlaceholder')" @update:model-value="setVariant(variant, 'label', $event)" @commit="flushNow()" />
              </div>
            </FoldSection>

            <!-- Set of, FN SKU, quantity and price: a new variant's opening stock; an existing one's change is applied only when ticked. -->
            <FoldSection
              :id="foldId(variant, 'stock')" :title="t('siGroupStock')" :summary="groupSummary(variant, 'stock')" :invalid="groupIssues(variant, 'stock')"
              :open="folds[foldId(variant, 'stock')] ?? false" @update:open="folds[foldId(variant, 'stock')] = $event"
            >
              <div class="se-grid">
                <StoreImportField :model-value="variant.set_of" :label="t('invSetOf')" :path="`variants.${variant.key}.set_of`" :item="item" dir="ltr" inputmode="numeric" :now="variantNow(variant, 'set_of')" :maxlength="9" @update:model-value="setVariant(variant, 'set_of', $event)" @commit="flushNow()" />
                <StoreImportField v-if="showFnSku" :model-value="variant.fn_sku" :label="t('invFnSkuOptional')" :path="`variants.${variant.key}.fn_sku`" :item="item" dir="ltr" :now="variantNow(variant, 'fn_sku')" :maxlength="40" @update:model-value="setVariant(variant, 'fn_sku', $event)" @commit="flushNow()" />
                <div v-for="field in (['price', 'quantity'] as const)" :key="field" class="sv-stock">
                  <StoreImportField
                    :model-value="variant[field]" :label="field === 'price' ? `${t('invPrice')} (EGP)` : t('invQuantity')" :path="`variants.${variant.key}.${field}`" :item="item"
                    dir="ltr" :inputmode="field === 'price' ? 'decimal' : 'numeric'" :required="!variant.existing_id || (field === 'price' ? variant.apply_price : variant.apply_quantity)" :maxlength="13"
                    @update:model-value="setVariant(variant, field, $event)" @commit="flushNow()"
                  />
                  <label v-if="variant.existing_id" :class="['sv-apply', { offered: differs(variant, field) }]">
                    <input type="checkbox" :checked="field === 'price' ? variant.apply_price : variant.apply_quantity" @change="setVariant(variant, field === 'price' ? 'apply_price' : 'apply_quantity', ($event.target as HTMLInputElement).checked, true)">
                    <span>
                      {{ field === 'price' ? t('siApplyPrice') : t('siApplyQuantity') }}
                      <small>{{ t('siNow') }}: <bdi dir="ltr">{{ variantNow(variant, field) || '—' }}</bdi><template v-if="differs(variant, field)"> {{ arrow }} <bdi dir="ltr">{{ variant[field] }}</bdi></template></small>
                    </span>
                  </label>
                </div>
              </div>
            </FoldSection>

            <details class="sv-descriptions" :open="open[variant.key] || Boolean(problems(variant).errors || problems(variant).missing)" @toggle="open[variant.key] = ($event.target as HTMLDetailsElement).open">
              <summary>{{ t('siVariantDescriptions') }}</summary>
              <div class="se-grid two">
                <StoreImportField :model-value="variant.description_ar" :label="t('invDescriptionAr')" :path="`variants.${variant.key}.description_ar`" :item="item" dir="rtl" multiline :required="!variant.existing_id" :now="variantNow(variant, 'description_ar')" @update:model-value="setVariant(variant, 'description_ar', $event)" @commit="flushNow()" />
                <StoreImportField :model-value="variant.description_en" :label="t('invDescriptionEn')" :path="`variants.${variant.key}.description_en`" :item="item" dir="ltr" multiline :required="!variant.existing_id" :now="variantNow(variant, 'description_en')" @update:model-value="setVariant(variant, 'description_en', $event)" @commit="flushNow()" />
              </div>
            </details>
          </fieldset>
          <p v-else class="sv-off"><Trash2 :size="14" />{{ t('siVariantLeftOut') }}</p>
        </article>
      </section>
      <p v-if="saving" class="se-saving" role="status"><LoaderCircle :size="14" class="se-spin" />{{ t('siSavingEdits') }}</p>
    </template>
  </article>
</template>

<style scoped>
.se { display: grid; gap: 16px; min-width: 0; }
.se-head { display: flex; align-items: center; gap: 14px; }
.se-photo { display: grid; place-items: center; flex: none; width: 64px; height: 64px; overflow: hidden; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-3); color: var(--muted-2); }
.se-photo img { width: 100%; height: 100%; object-fit: cover; }
.se-title { flex: 1; min-width: 0; }
.se-title h2 { margin: 0; font-size: 17px; line-height: 1.4; overflow-wrap: anywhere; }
.se-title p { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px; margin: 6px 0 0; color: var(--muted); font-size: 12.5px; }
.se-title a { display: inline-flex; align-items: center; gap: 4px; color: var(--accent-text); font-weight: 700; text-decoration: none; }
.se-pill { padding: 1px 9px; border-radius: 99px; border: 1px solid var(--line); font-size: 11.5px; font-weight: 750; white-space: nowrap; }
.se-pill.new { border-color: color-mix(in srgb, var(--success) 40%, transparent); background: var(--success-soft); color: var(--success); }
.se-pill.updated { border-color: color-mix(in srgb, var(--info, #3b82f6) 40%, transparent); background: color-mix(in srgb, var(--info, #3b82f6) 12%, transparent); color: var(--info, #3b82f6); }
.se-pill.unchanged, .se-pill.skipped { color: var(--muted); background: var(--panel-2); }
.se-pill.saved { border-color: var(--accent-border); background: var(--accent-soft); color: var(--accent-text); }
.se-include { display: inline-flex; align-items: center; gap: 8px; padding: 8px 12px; border: 1px solid var(--line); border-radius: 99px; background: var(--panel-2); font-size: 13px; font-weight: 700; cursor: pointer; white-space: nowrap; }
.se-include input, .sv-include input, .sv-apply input { width: 17px; height: 17px; accent-color: var(--accent); }
.se-note { display: flex; align-items: center; gap: 8px; margin: 0; padding: 10px 12px; border-radius: var(--radius-sm); background: var(--panel-2); color: var(--muted); font-size: 13px; line-height: 1.6; }
.se-note.info { background: color-mix(in srgb, var(--info, #3b82f6) 10%, var(--panel)); color: var(--text); }
.se-note.error { background: var(--danger-soft); color: var(--danger); font-weight: 700; }
.se-skipped { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 12px; padding: 14px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: var(--radius-md); background: var(--danger-soft); color: var(--danger); }
.se-skipped div { display: grid; gap: 3px; min-width: 0; }
.se-skipped small { color: var(--muted); font-size: 12px; overflow-wrap: anywhere; text-align: start; }
.se-skipped button { display: inline-flex; align-items: center; gap: 6px; height: 36px; padding: 0 14px; border: 1px solid var(--line-strong); border-radius: var(--radius-sm); background: var(--panel); color: var(--text); font: inherit; font-size: 13px; font-weight: 750; cursor: pointer; }
.se-card { display: grid; gap: 14px; margin: 0; padding: 16px; border: 1px solid var(--line); border-radius: var(--radius-lg); background: var(--panel); min-width: 0; }
.se-card legend { padding: 0 6px; font-size: 13.5px; font-weight: 800; }
.se-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 12px 14px; }
.se-grid.two { grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); }
.se-variants { display: grid; gap: 12px; }
.se-variants h3 { margin: 4px 0 0; font-size: 14.5px; }
.se-variants h3 span { color: var(--muted); font-weight: 600; }
.sv { border: 1px solid var(--line); border-inline-start: 4px solid var(--success); border-radius: var(--radius-lg); background: var(--panel); overflow: hidden; }
.sv-error { border-inline-start-color: var(--danger); }
.sv-missing { border-inline-start-color: var(--warning); }
.sv-off { border-inline-start-color: var(--line-strong); opacity: .75; }
.sv-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 10px; padding: 10px 14px; background: var(--panel-2); border-bottom: 1px solid var(--line); }
.sv-head strong { font-size: 13.5px; }
.sv-head code { color: var(--muted); font-size: 12px; }
.sv-label-chip { padding: 0 8px; border: 1px solid var(--line-strong); border-radius: 99px; background: var(--panel); font-size: 12px; font-weight: 750; }
.sv-link { display: inline-flex; align-items: center; gap: 4px; color: var(--accent-text); font-size: 12.5px; font-weight: 750; text-decoration: none; }
.sv-link:hover { text-decoration: underline; }
.sv-link:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
.sv-swatch { width: 16px; height: 16px; flex: none; border-radius: 50%; border: 1px solid color-mix(in srgb, var(--text) 20%, transparent); }
.sv-count { padding: 1px 8px; border-radius: 99px; font-size: 11.5px; font-weight: 750; }
.sv-count.error { background: var(--danger-soft); color: var(--danger); }
.sv-count.missing { background: color-mix(in srgb, var(--warning) 16%, transparent); color: color-mix(in srgb, var(--warning) 80%, var(--text)); }
.sv-body { display: grid; gap: 14px; margin: 0; padding: 14px; border: 0; min-width: 0; }
.sv-off { display: flex; align-items: center; gap: 6px; margin: 0; padding: 10px 14px; color: var(--muted); font-size: 12.5px; }
.sv-label { font-size: 12.5px; font-weight: 700; color: var(--muted); }
.sv-photos { display: grid; gap: 6px; }
.sv-photos ul { display: flex; flex-wrap: wrap; gap: 8px; margin: 0; padding: 0; list-style: none; }
.sv-photos li { position: relative; width: 76px; height: 76px; border: 1px solid var(--line); border-radius: var(--radius-sm); overflow: hidden; background: var(--panel-3); }
.sv-photos li img { width: 100%; height: 100%; object-fit: cover; }
.sv-photos li.waiting img { opacity: .5; }
.sv-photos li small { position: absolute; inset-inline: 0; bottom: 0; padding: 1px 3px; background: color-mix(in srgb, var(--warning) 85%, black); color: #1a1406; font-size: 10px; font-weight: 750; text-align: center; }
.sv-photos li button { position: absolute; top: 3px; inset-inline-end: 3px; display: grid; place-items: center; width: 22px; height: 22px; border: 0; border-radius: 50%; background: rgb(0 0 0 / .6); color: #fff; cursor: pointer; opacity: 0; transition: opacity var(--dur-fast); }
.sv-photos li:hover button, .sv-photos li button:focus-visible { opacity: 1; }
.sv-add label { display: grid; place-items: center; align-content: center; gap: 2px; width: 100%; height: 100%; border: 1px dashed var(--accent-border); border-radius: inherit; color: var(--accent-text); font-size: 10.5px; font-weight: 750; text-align: center; cursor: pointer; }
.sv-add input { position: absolute; width: 1px; height: 1px; opacity: 0; }
.sv-add:focus-within { outline: 2px solid var(--accent); outline-offset: 1px; }
.sv-photos-missing ul, .sv-photos-error ul { padding: 6px; border: 1px solid var(--danger); border-radius: var(--radius-sm); background: color-mix(in srgb, var(--warning) 13%, transparent); }
.sv-photos-error ul { background: color-mix(in srgb, var(--danger) 7%, transparent); }
/* html[data-theme] + !important: the theme makes every small text of a page muted with !important. */
html[data-theme] .sv-photos .sv-photo-note { color: var(--danger) !important; font-size: 12px; font-weight: 700; }
html[data-theme] .sv-photos .sv-photo-note.muted { color: var(--muted) !important; font-weight: 500; }
.sv-colour { display: grid; grid-template-columns: minmax(0, 1fr) 40px; align-items: start; gap: 6px; }
.sv-colour input[type="color"] { width: 40px; height: 40px; margin-top: 22px; padding: 2px; border: 1px solid var(--line-strong); border-radius: var(--radius-sm); background: var(--panel); cursor: pointer; }
.sv-stock { display: grid; gap: 6px; align-content: start; }
.sv-apply { display: flex; align-items: flex-start; gap: 8px; padding: 8px 10px; border: 1px dashed var(--line-strong); border-radius: var(--radius-sm); font-size: 12.5px; font-weight: 700; cursor: pointer; }
.sv-apply.offered { border-style: solid; border-color: color-mix(in srgb, var(--info, #3b82f6) 45%, var(--line)); background: color-mix(in srgb, var(--info, #3b82f6) 8%, var(--panel)); }
.sv-apply span { display: grid; gap: 2px; }
.sv-apply small { color: var(--muted); font-weight: 500; }
.sv-descriptions summary { width: fit-content; color: var(--accent-text); font-size: 13px; font-weight: 750; cursor: pointer; }
.sv-descriptions[open] summary { margin-bottom: 10px; }
.se-saving { display: flex; align-items: center; gap: 6px; margin: 0; color: var(--muted); font-size: 12.5px; }
.se-spin { animation: se-spin 1s linear infinite; }
@keyframes se-spin { to { transform: rotate(360deg); } }
@media (max-width: 640px) {
  .se-head { flex-wrap: wrap; }
  .se-include { order: 3; }
  .se-skipped { grid-template-columns: auto minmax(0, 1fr); }
  .se-skipped button { grid-column: 1 / -1; justify-content: center; }
  .se-card, .sv-body { padding: 12px; }
}
@media (prefers-reduced-motion: reduce) { .se-spin { animation: none; } }
</style>
