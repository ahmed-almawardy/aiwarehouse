<script setup lang="ts">
/**
 * Add Inventory modal: a "Product" tab (name, brand, description, photo) and one tab per variant
 * (merchant SKUs, price, quantity, colour with its Arabic name, description, photo). Every field is required.
 *
 * State and rules live in the Pinia store `stores/productDraft.ts`; this component renders it, keeps photo
 * previews and auto-saves the draft (photos included) so a refresh loses nothing until the user submits.
 * A product can't be added twice: a name + brand that already exists is flagged with a link to that product.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  Check, CloudCheck, ImagePlus, LoaderCircle, Package, Plus, RotateCcw, Tag, Trash2, TriangleAlert, X
} from '@lucide/vue'
import EntityAutocomplete from './common/EntityAutocomplete.vue'
import type { EntityAutocompleteItem } from '~/types/catalog'
import { useAdminApi, type AdminProduct } from '~/composables/useAdminApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useAutosave } from '~/composables/useAutosave'
import { useMerchantsStore } from '~/stores/merchants'
import { useProductDraftStore } from '~/stores/productDraft'
import { CURRENCY, MAX_VARIANTS, type Variant } from '~/utils/inventoryDraft'

const props = defineProps<{ product?: AdminProduct | null }>()
const emit = defineEmits<{ close: []; saved: [product: AdminProduct, created: boolean]; openExisting: [product: AdminProduct] }>()
const api = useAdminApi()
const { t, intlLocale } = useAppPreferences()
const store = useProductDraftStore()
const merchants = useMerchantsStore()
store.start(props.product ?? null)

const MERCHANT_TYPE_KEYS: Record<string, string> = {
  marketplace: 'marketplace', website: 'websiteMerchant', dealer: 'dealer', other: 'otherMerchant', legacy: 'legacyUnassigned',
}
const merchantItems = computed<EntityAutocompleteItem[]>(() => merchants.items
  .map(merchant => ({ id: String(merchant.id), label: merchant.name, description: t(MERCHANT_TYPE_KEYS[merchant.merchant_type] || 'otherMerchant') }))
  .sort((a, b) => a.label.localeCompare(b.label, intlLocale.value)))

/** A merchant missing from the list can be added straight from the SKU row (it becomes a "dealer"). */
async function createMerchant(name: string): Promise<EntityAutocompleteItem> {
  const merchant = await merchants.create(name)
  return { id: String(merchant.id), label: merchant.name, description: t(MERCHANT_TYPE_KEYS[merchant.merchant_type] || 'otherMerchant') }
}

const firstField = ref<HTMLInputElement | null>(null)
const confirmDiscard = ref(false)
let discardTimer: ReturnType<typeof setTimeout> | undefined
let duplicateTimer: ReturnType<typeof setTimeout> | undefined

/** Translated message of a field, shown once the user tried to submit. */
function fieldError(scope: 'product' | number, field: string) {
  if (!store.ui.showErrors) return ''
  const key = scope === 'product' ? store.errors.product[field] : store.errors.variants[scope]?.[field]
  if (!key) return ''
  const variant = scope === 'product' ? null : store.draft.variants.find(v => v.key === scope)
  return t(key).replace('{count}', String(variant?.allocated ?? 0))
}
const submitMessage = computed(() => store.ui.submitText || (store.ui.submitKey ? t(store.ui.submitKey) : ''))
const duplicateMessage = computed(() => {
  const existing = store.ui.duplicate
  return existing ? t('invDuplicate').replace('{name}', existing.name).replace('{brand}', existing.brand || '—') : ''
})

/* Photo previews (object URLs are released when replaced and on close) */
const previews = new Map<File, string>()
function previewOf(file: File | null, url: string | null) {
  if (file) {
    let preview = previews.get(file)
    if (!preview) {
      preview = URL.createObjectURL(file)
      previews.set(file, preview)
    }
    return preview
  }
  return url ? api.apiUrl(url) : null
}
function pickPhoto(event: Event, target: { photo: File | null }, errorKey: string) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = '' // choosing the same file again still fires change
  if (!file) return
  const replaced = store.setPhoto(target, file, errorKey)
  if (replaced && previews.has(replaced)) {
    URL.revokeObjectURL(previews.get(replaced)!)
    previews.delete(replaced)
  }
}
const onColor = (variant: Variant, event: Event) => store.setColor(variant, (event.target as HTMLInputElement).value)

/* Auto-save: the draft survives a refresh until it is submitted or discarded */
const autosave = useAutosave(store.draftKey, () => store.draft, async saved => {
  await merchants.load() // the merchant picker matches restored names against the loaded list
  store.replace(saved)
})
const savedTime = computed(() => autosave.savedAt.value
  ? new Intl.DateTimeFormat(intlLocale.value, { hour: '2-digit', minute: '2-digit' }).format(autosave.savedAt.value)
  : '')

async function submit() {
  const result = await store.submit()
  if (!result) return
  await autosave.clear()
  emit('saved', result.product, result.created)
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

const close = () => { if (!store.ui.saving) emit('close') }
const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') close() }

// "A product can't be added twice": check the name + brand shortly after the user stops typing.
watch(() => [store.draft.product.name, store.draft.product.brand], () => {
  clearTimeout(duplicateTimer)
  duplicateTimer = setTimeout(() => void store.checkDuplicate(), 450)
})

watch(() => store.draft.active, async active => {
  if (active === 'product') {
    await nextTick()
    firstField.value?.focus()
  }
})

onMounted(async () => {
  window.addEventListener('keydown', onKey)
  firstField.value?.focus()
  await merchants.load()
  await autosave.ready
  void store.checkDuplicate()
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey)
  clearTimeout(discardTimer)
  clearTimeout(duplicateTimer)
  for (const url of previews.values()) URL.revokeObjectURL(url)
})
</script>

<template>
  <div class="inv-backdrop" role="presentation" @click.self="close">
    <section class="inv-modal" role="dialog" aria-modal="true" aria-labelledby="inv-title">
      <header class="inv-header">
        <div>
          <p dir="auto">{{ product ? product.name : t('addInventory') }}</p>
          <h2 id="inv-title">{{ store.isEdit ? t('invEditTitle') : t('invAddTitle') }}</h2>
        </div>
        <button type="button" class="inv-icon" :aria-label="t('close')" :title="t('close')" :disabled="store.ui.saving" @click="close">
          <X :size="18" />
        </button>
      </header>

      <nav class="inv-tabs" role="tablist" :aria-label="t('invTabsLabel')">
        <button
          type="button"
          role="tab"
          :aria-selected="store.draft.active === 'product'"
          :class="['inv-tab', { active: store.draft.active === 'product', invalid: store.ui.showErrors && !store.productComplete }]"
          @click="store.draft.active = 'product'"
        >
          <Package :size="15" />{{ t('invProductTab') }}
        </button>

        <button
          v-for="(variant, index) in store.draft.variants"
          :key="variant.key"
          type="button"
          role="tab"
          :aria-selected="store.draft.active === variant.key"
          :aria-label="`${t('invVariant')} ${index + 1}`"
          :title="`${t('invVariant')} ${index + 1}${variant.colorName ? ` · ${variant.colorName}` : ''}`"
          :class="['inv-chip', { active: store.draft.active === variant.key, invalid: store.ui.showErrors && !store.isComplete(variant) }]"
          @click="store.draft.active = variant.key"
        >
          <img v-if="previewOf(variant.photo, variant.photoUrl)" :src="previewOf(variant.photo, variant.photoUrl)!" alt="">
          <span v-else class="inv-chip-swatch" :style="{ backgroundColor: variant.colorHex || 'var(--panel-3)' }" />
          <span class="inv-chip-label">{{ store.draft.active === variant.key ? `${t('invVariant')} ${index + 1}` : index + 1 }}</span>
          <TriangleAlert v-if="store.ui.showErrors && !store.isComplete(variant)" :size="12" class="inv-chip-alert" />
        </button>

        <button type="button" class="inv-tab inv-tab-add" :disabled="store.draft.variants.length >= MAX_VARIANTS" @click="store.addVariant">
          {{ t('invAddVariant') }}<Plus :size="15" />
        </button>
      </nav>

      <form class="inv-form" novalidate @submit.prevent="submit">
        <div class="inv-body">
        <p v-if="autosave.restored.value" class="inv-restored" role="status">
          <RotateCcw :size="14" />{{ t('invDraftRestored') }}
        </p>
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
          <label class="inv-field">
            <span>{{ t('productName') }} *</span>
            <input ref="firstField" v-model="store.draft.product.name" maxlength="255" dir="auto" :aria-invalid="!!fieldError('product', 'name')">
            <small v-if="fieldError('product', 'name')" class="inv-error">{{ fieldError('product', 'name') }}</small>
          </label>
          <label class="inv-field">
            <span>{{ t('brand') }} *</span>
            <input v-model="store.draft.product.brand" maxlength="160" dir="auto" :aria-invalid="!!fieldError('product', 'brand')">
            <small v-if="fieldError('product', 'brand')" class="inv-error">{{ fieldError('product', 'brand') }}</small>
          </label>
          <label class="inv-field inv-wide">
            <span>{{ t('invDescription') }} *</span>
            <textarea v-model="store.draft.product.description" rows="4" maxlength="20000" dir="auto" :aria-invalid="!!fieldError('product', 'description')" />
            <small v-if="fieldError('product', 'description')" class="inv-error">{{ fieldError('product', 'description') }}</small>
          </label>
          <div class="inv-field inv-wide">
            <span>{{ t('invPhoto') }} *</span>
            <label :class="['inv-photo', { filled: previewOf(store.draft.product.photo, store.draft.product.photoUrl) }]">
              <img v-if="previewOf(store.draft.product.photo, store.draft.product.photoUrl)" :src="previewOf(store.draft.product.photo, store.draft.product.photoUrl)!" :alt="store.draft.product.name">
              <span class="inv-photo-copy">
                <ImagePlus :size="18" />
                <strong>{{ previewOf(store.draft.product.photo, store.draft.product.photoUrl) ? t('invChangePhoto') : t('invChoosePhoto') }}</strong>
                <small>{{ store.draft.product.photo?.name || t('invPhotoHint') }}</small>
              </span>
              <input type="file" accept="image/jpeg,image/png,image/webp" class="inv-file" @change="pickPhoto($event, store.draft.product, 'product')">
            </label>
            <small v-if="store.ui.photoErrors.product || fieldError('product', 'photo')" class="inv-error">{{ store.ui.photoErrors.product ? t(store.ui.photoErrors.product) : fieldError('product', 'photo') }}</small>
          </div>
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
              @click="store.removeVariant(variant)"
            >
              <Trash2 :size="15" />
            </button>
          </div>

          <section class="inv-skus" :aria-label="t('invMerchantSkus')">
            <div class="inv-section-title">
              <strong>{{ t('invMerchantSkus') }} *</strong>
              <small>{{ t('invSkusHint') }}</small>
            </div>

            <ul v-if="variant.skus.length" class="inv-sku-list">
              <li v-for="row in variant.skus" :key="row.key">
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
                <input v-model="pending.sku" maxlength="100" dir="ltr" autocomplete="off" @keydown.enter.prevent="store.confirmSku(variant)">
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
            <button v-if="!variant.pending" type="button" class="inv-add-sku" :aria-label="t('invAddSku')" :title="t('invAddSku')" @click="store.openSkuRow(variant)">
              <Plus :size="15" />{{ t('invAddSku') }}
            </button>
            <small v-if="store.ui.skuErrors[variant.key] || fieldError(variant.key, 'skus')" class="inv-error" role="alert">
              {{ store.ui.skuErrors[variant.key] ? t(store.ui.skuErrors[variant.key]!) : fieldError(variant.key, 'skus') }}
            </small>
          </section>

          <div class="inv-grid">
            <label class="inv-field">
              <span>{{ t('invPrice') }} ({{ CURRENCY }}) *</span>
              <input v-model="variant.price" type="text" inputmode="decimal" dir="ltr" placeholder="0.00" :aria-invalid="!!fieldError(variant.key, 'price')">
              <small v-if="fieldError(variant.key, 'price')" class="inv-error">{{ fieldError(variant.key, 'price') }}</small>
            </label>
            <label class="inv-field">
              <span>{{ t('invQuantity') }} *</span>
              <input v-model="variant.quantity" type="text" inputmode="numeric" dir="ltr" placeholder="0" :aria-invalid="!!fieldError(variant.key, 'quantity')">
              <small v-if="fieldError(variant.key, 'quantity')" class="inv-error">{{ fieldError(variant.key, 'quantity') }}</small>
            </label>

            <div class="inv-field inv-wide">
              <span>{{ t('invColor') }} *</span>
              <label class="inv-color">
                <input type="color" :value="variant.colorHex || '#000000'" :aria-label="t('invColor')" @input="onColor(variant, $event)">
                <span class="inv-color-copy">
                  <strong :class="{ placeholder: !variant.colorName }">{{ variant.colorName || t('invPickColor') }}</strong>
                  <small>{{ variant.colorHex || t('invColorHint') }}</small>
                </span>
              </label>
              <small v-if="fieldError(variant.key, 'color')" class="inv-error">{{ fieldError(variant.key, 'color') }}</small>
            </div>

            <label class="inv-field inv-wide">
              <span>{{ t('invDescription') }} *</span>
              <textarea v-model="variant.description" rows="3" maxlength="5000" dir="auto" :aria-invalid="!!fieldError(variant.key, 'description')" />
              <small v-if="fieldError(variant.key, 'description')" class="inv-error">{{ fieldError(variant.key, 'description') }}</small>
            </label>

            <div class="inv-field inv-wide">
              <span>{{ t('invPhoto') }} *</span>
              <label :class="['inv-photo', { filled: previewOf(variant.photo, variant.photoUrl) }]">
                <img v-if="previewOf(variant.photo, variant.photoUrl)" :src="previewOf(variant.photo, variant.photoUrl)!" :alt="variant.colorName">
                <span class="inv-photo-copy">
                  <ImagePlus :size="18" />
                  <strong>{{ previewOf(variant.photo, variant.photoUrl) ? t('invChangePhoto') : t('invChoosePhoto') }}</strong>
                  <small>{{ variant.photo?.name || t('invPhotoHint') }}</small>
                </span>
                <input type="file" accept="image/jpeg,image/png,image/webp" class="inv-file" @change="pickPhoto($event, variant, `v${variant.key}`)">
              </label>
              <small v-if="store.ui.photoErrors[`v${variant.key}`] || fieldError(variant.key, 'photo')" class="inv-error">
                {{ store.ui.photoErrors[`v${variant.key}`] ? t(store.ui.photoErrors[`v${variant.key}`]!) : fieldError(variant.key, 'photo') }}
              </small>
            </div>
          </div>
        </div>
        </template>

        <p v-if="!store.draft.variants.length && store.draft.active === 'product'" class="inv-hint">{{ t('invVariantsHint') }}</p>
        <p v-if="submitMessage && store.ui.submitKey !== 'invDuplicate'" class="inv-alert" role="alert">{{ submitMessage }}</p>
        </div>

        <footer class="inv-footer">
          <span class="inv-autosave" aria-live="polite">
            <template v-if="savedTime"><CloudCheck :size="14" />{{ t('invDraftSaved').replace('{time}', savedTime) }}</template>
          </span>
          <button type="button" :class="['inv-secondary', { danger: confirmDiscard }]" :disabled="store.ui.saving" @click="discard">
            {{ confirmDiscard ? t('invDiscardConfirm') : t('invDiscard') }}
          </button>
          <button type="submit" class="inv-primary" :disabled="store.ui.saving">
            <LoaderCircle v-if="store.ui.saving" :size="15" class="inv-spin" />
            {{ store.ui.saving ? t('invSaving') : store.isEdit ? t('invSaveChanges') : t('invSubmit') }}
          </button>
        </footer>
      </form>
    </section>
  </div>
</template>

<style scoped>
.inv-backdrop { position: fixed; inset: 0; z-index: 120; display: grid; place-items: center; padding: 16px; background: var(--scrim); backdrop-filter: blur(3px); }
.inv-modal { width: min(760px, 100%); max-height: calc(100dvh - 32px); display: flex; flex-direction: column; overflow: hidden; border: 1px solid var(--line); border-radius: var(--radius-xl); background: var(--panel); color: var(--text); box-shadow: var(--shadow); animation: inv-pop var(--dur-base) var(--ease-out); }
.inv-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; padding: 20px 22px 14px; }
.inv-header p { margin: 0 0 2px; color: var(--muted); font-size: 12.5px; }
.inv-header h2 { margin: 0; font-size: 19px; }

.inv-tabs { display: flex; align-items: center; gap: 8px; padding: 0 22px 12px; overflow-x: auto; border-bottom: 1px solid var(--line); scrollbar-width: thin; }
.inv-tab, .inv-chip { flex: none; display: inline-flex; align-items: center; gap: 7px; height: 38px; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel-2); color: var(--muted); font: inherit; font-size: 13px; font-weight: 700; cursor: pointer; transition: border-color var(--dur-fast), background var(--dur-fast), color var(--dur-fast); }
.inv-tab { padding-inline: 13px; }
.inv-tab:hover:not(:disabled), .inv-chip:hover { border-color: var(--accent-border); color: var(--text); }
.inv-tab.active, .inv-chip.active { border-color: var(--accent); background: var(--accent-soft); color: var(--accent-text); }
.inv-tab.invalid, .inv-chip.invalid { border-color: var(--danger); }
.inv-tab-add { border-style: dashed; color: var(--accent-text); }
.inv-tab:disabled { opacity: .5; cursor: not-allowed; }
.inv-chip { position: relative; padding: 3px; padding-inline-end: 10px; }
.inv-chip img, .inv-chip-swatch { width: 30px; height: 30px; flex: none; border-radius: 7px; object-fit: cover; border: 1px solid var(--line); }
.inv-chip-label { font-variant-numeric: tabular-nums; white-space: nowrap; }
.inv-chip-alert { color: var(--danger); }

.inv-form { display: flex; flex-direction: column; flex: 1; min-height: 0; }
.inv-body { display: grid; align-content: start; gap: 16px; flex: 1; min-height: 0; padding: 18px 22px 20px; overflow-y: auto; }
.inv-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.inv-wide { grid-column: 1 / -1; }
.inv-field { display: grid; gap: 6px; min-width: 0; font-size: 13px; font-weight: 650; color: var(--muted); }
.inv-field input:not([type='color']):not([type='file']), .inv-field textarea {
  width: 100%; min-height: 40px; padding: 9px 12px; border: 1px solid var(--line); border-radius: var(--radius-sm);
  background: var(--input-bg); color: var(--text); font: inherit; font-weight: 500;
}
.inv-field textarea { resize: vertical; line-height: 1.6; }
.inv-field input:focus-visible, .inv-field textarea:focus-visible { outline: none; border-color: var(--accent); box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 18%, transparent); }
.inv-field [aria-invalid='true'] { border-color: var(--danger); }
.inv-error { color: var(--danger); font-size: 12.5px; font-weight: 600; }

.inv-photo { position: relative; display: flex; align-items: center; gap: 12px; min-height: 76px; padding: 10px; border: 1px dashed var(--line-strong); border-radius: var(--radius-md); background: var(--panel-2); cursor: pointer; transition: border-color var(--dur-fast); }
.inv-photo:hover, .inv-photo:focus-within { border-color: var(--accent); }
.inv-photo.filled { border-style: solid; }
.inv-photo img { width: 56px; height: 56px; flex: none; border-radius: 10px; object-fit: cover; border: 1px solid var(--line); }
.inv-photo-copy { display: grid; gap: 2px; min-width: 0; color: var(--muted); }
.inv-photo-copy strong { display: inline-flex; align-items: center; gap: 6px; color: var(--accent-text); font-size: 13.5px; }
.inv-photo-copy svg { color: var(--accent-text); }
.inv-photo-copy small { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-weight: 500; font-size: 12px; }
.inv-file { position: absolute; inset: 0; opacity: 0; cursor: pointer; }

.inv-variant { display: grid; gap: 16px; }
.inv-variant-head { display: flex; align-items: center; gap: 10px; }
.inv-variant-head strong { font-size: 16px; }
.inv-variant-head .inv-icon { margin-inline-start: auto; }
.inv-badge { margin-inline-start: auto; padding: 3px 10px; border-radius: 99px; background: var(--panel-3); color: var(--muted); font-size: 12px; font-weight: 800; }

.inv-skus { display: grid; gap: 10px; padding: 14px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); }
.inv-section-title { display: grid; gap: 2px; }
.inv-section-title strong { font-size: 14px; }
.inv-section-title small { color: var(--muted); font-size: 12px; }
.inv-sku-list { display: flex; flex-wrap: wrap; gap: 8px; margin: 0; padding: 0; list-style: none; }
.inv-sku-list li { display: inline-flex; align-items: center; gap: 7px; padding: 4px; padding-inline-start: 10px; border: 1px solid var(--accent-border); border-radius: 99px; background: var(--panel); font-size: 12.5px; animation: inv-pop var(--dur-base) var(--ease-out); }
.inv-sku-list svg { color: var(--accent-text); }
.inv-sku-list code { font-weight: 800; }
.inv-sku-list bdi { color: var(--muted); }
.inv-sku-entry { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.3fr) auto; align-items: end; gap: 10px; }
.inv-sku-actions { display: flex; gap: 6px; padding-bottom: 1px; }
/* The merchant picker (Nuxt UI input) matches the 40px SKU input beside it. */
.inv-field :deep(.entity-autocomplete input) { min-height: 40px; font: inherit; font-weight: 500; }
.inv-ok { width: 38px; height: 38px; display: grid; place-items: center; border: 1px solid var(--accent-dark); border-radius: var(--radius-sm); background: var(--accent); color: var(--accent-contrast); cursor: pointer; }
.inv-add-sku { justify-self: start; display: inline-flex; align-items: center; gap: 6px; height: 34px; padding-inline: 12px; border: 1px dashed var(--accent-border); border-radius: var(--radius-sm); background: transparent; color: var(--accent-text); font: inherit; font-size: 13px; font-weight: 700; cursor: pointer; }

.inv-color { display: flex; align-items: center; gap: 12px; min-height: 52px; padding: 7px 10px; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--input-bg); cursor: pointer; }
.inv-color input { width: 40px; height: 36px; flex: none; padding: 0; border: 1px solid var(--line); border-radius: 8px; background: none; cursor: pointer; }
.inv-color-copy { display: grid; gap: 1px; }
.inv-color-copy strong { color: var(--text); font-size: 14px; }
.inv-color-copy strong.placeholder { color: var(--muted-2); font-weight: 600; }
.inv-color-copy small { color: var(--muted); font-size: 12px; font-variant-numeric: tabular-nums; direction: ltr; text-align: start; }

.inv-icon { width: 34px; height: 34px; flex: none; display: grid; place-items: center; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel); color: var(--muted); cursor: pointer; }
.inv-icon.small { width: 24px; height: 24px; border-radius: 99px; }
.inv-icon.danger:hover { border-color: var(--danger); color: var(--danger); }
.inv-icon:disabled { opacity: .5; cursor: not-allowed; }

.inv-restored, .inv-hint { display: flex; align-items: center; gap: 7px; margin: 0; color: var(--muted); font-size: 13px; }
.inv-restored { padding: 9px 12px; border-radius: var(--radius-sm); background: var(--accent-soft); color: var(--accent-text); }
.inv-alert { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin: 0; padding: 10px 12px; border-radius: var(--radius-sm); background: var(--danger-soft); color: var(--danger); font-size: 13px; }
.inv-alert button { border: 0; background: transparent; color: inherit; font: inherit; font-weight: 800; cursor: pointer; text-decoration: underline; }

.inv-footer { display: flex; align-items: center; justify-content: flex-end; gap: 10px; flex-wrap: wrap; padding: 14px 22px; border-top: 1px solid var(--line); background: var(--panel); }
.inv-autosave { display: inline-flex; align-items: center; gap: 6px; margin-inline-end: auto; color: var(--muted); font-size: 12.5px; }
.inv-autosave svg { color: var(--success); }
.inv-secondary, .inv-primary { display: inline-flex; align-items: center; gap: 7px; height: 40px; padding-inline: 16px; border-radius: var(--radius-sm); font: inherit; font-weight: 700; cursor: pointer; }
.inv-secondary { border: 1px solid var(--line); background: var(--panel); color: var(--text); }
.inv-secondary.danger { border-color: var(--danger); background: var(--danger-soft); color: var(--danger); }
.inv-primary { border: 1px solid var(--accent-dark); background: var(--accent); color: var(--accent-contrast); }
.inv-primary:disabled, .inv-secondary:disabled { opacity: .55; cursor: not-allowed; }
.inv-spin { animation: inv-spin 1s linear infinite; }
@keyframes inv-spin { to { transform: rotate(360deg); } }
@keyframes inv-pop { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }

.inv-duplicate { display: flex; align-items: center; gap: 9px; flex-wrap: wrap; margin: 0; padding: 10px 12px; border: 1px solid var(--warning); border-radius: var(--radius-sm); background: var(--warning-soft); color: var(--warning); font-size: 13px; font-weight: 650; }
.inv-duplicate span { flex: 1 1 220px; }
.inv-duplicate button { height: 32px; padding-inline: 12px; border: 1px solid var(--warning); border-radius: var(--radius-sm); background: var(--panel); color: var(--text); font: inherit; font-weight: 750; cursor: pointer; }

@media (max-width: 600px) {
  .inv-backdrop { padding: 0; align-items: end; }
  .inv-modal { max-height: 100dvh; border-radius: var(--radius-xl) var(--radius-xl) 0 0; }
  .inv-header, .inv-body { padding-inline: 16px; }
  .inv-tabs { padding-inline: 16px; }
  .inv-grid { grid-template-columns: 1fr; }
  .inv-sku-entry { grid-template-columns: 1fr; }
  .inv-sku-actions { justify-content: flex-end; }
  .inv-footer { padding-inline: 16px; }
  .inv-footer .inv-primary { flex: 1; justify-content: center; }
}
</style>
