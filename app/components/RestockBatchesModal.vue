<script setup lang="ts">
/**
 * Restock: pick existing batches of one product and create new batches that copy them
 * (colour, currency, description, photo) with a new quantity and price.
 * The rows are auto-saved until they are confirmed or the modal is cancelled.
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ImageOff, LoaderCircle, PackagePlus, Trash2, X } from '@lucide/vue'
import EntityAutocomplete from './common/EntityAutocomplete.vue'
import type { EntityAutocompleteItem } from '~/types/catalog'
import { useAdminApi, type AdminProduct, type ProductPropBatch } from '../composables/useAdminApi'
import { useAppPreferences } from '../composables/useAppPreferences'
import { useAutosave } from '../composables/useAutosave'

const props = defineProps<{ product: AdminProduct }>()
const emit = defineEmits<{ close: []; restocked: [product: AdminProduct, count: number] }>()
const api = useAdminApi()
const { t, intlLocale } = useAppPreferences()

interface Row { key: number; source: ProductPropBatch; quantity: string; price: string }
const rows = ref<Row[]>([])
const search = ref('')
const selectedId = ref<string | null>(null)
const saving = ref(false)
const error = ref('')
let nextKey = 0

function money(value: string | number, currency: string) {
  const amount = Number(value)
  try { return new Intl.NumberFormat(intlLocale.value, { style: 'currency', currency }).format(amount) } catch { return `${amount.toFixed(2)} ${currency}` }
}
const batches = computed(() => [...(props.product.product_props || [])]
  .sort((a, b) => String(a.created_at || '').localeCompare(String(b.created_at || ''))))
// Labels must be unique (the picker matches by label), so each one carries the batch number.
const labelOf = (batch: ProductPropBatch) => {
  const number = batches.value.findIndex(item => item.id === batch.id) + 1
  return `#${number} · ${batch.color_name} · ${money(batch.price, batch.currency)}`
}
const options = computed<EntityAutocompleteItem[]>(() => batches.value
  .filter(batch => !rows.value.some(row => row.source.id === batch.id))
  .map(batch => ({
    id: batch.id,
    label: labelOf(batch),
    description: [`${batch.quantity.toLocaleString(intlLocale.value)} ${t('units')}`, batch.description].filter(Boolean).join(' · '),
  })))

// Unsaved rows survive a page refresh (auto-save); they are written only by "confirm".
const draft = useAutosave(
  `restock.${props.product.id}`,
  () => rows.value.map(row => ({ sourceId: row.source.id, quantity: row.quantity, price: row.price })),
  saved => {
    rows.value = saved.flatMap(item => {
      const source = batches.value.find(batch => batch.id === item.sourceId)
      return source ? [{ key: ++nextKey, source, quantity: String(item.quantity ?? ''), price: String(item.price ?? '') }] : []
    })
  },
)

// Picking a batch adds a row and clears the picker for the next one.
watch(selectedId, id => {
  const source = id ? batches.value.find(batch => batch.id === id) : undefined
  if (!source) return
  rows.value.push({ key: ++nextKey, source, quantity: '', price: Number(source.price).toFixed(2) })
  search.value = ''
  selectedId.value = null
})

function rowError(row: Row) {
  const quantity = Number(row.quantity)
  const price = Number(row.price)
  if (row.quantity === '' || !Number.isSafeInteger(quantity) || quantity < 1) return t('restockQuantityInvalid')
  if (row.price === '' || !Number.isFinite(price) || price < 0 || !/^\d+(\.\d{1,2})?$/.test(String(row.price))) return t('invalidBatchPrice')
  return ''
}
const valid = computed(() => rows.value.length > 0 && rows.value.every(row => !rowError(row)))
const totalUnits = computed(() => rows.value.reduce((sum, row) => sum + (Number(row.quantity) || 0), 0))

async function confirm() {
  if (!valid.value || saving.value) return
  saving.value = true
  error.value = ''
  try {
    const result = await api.copyBatches(props.product.id, rows.value.map(row => ({
      source_product_prop_id: row.source.id, quantity: Number(row.quantity), price: String(row.price),
    })))
    await draft.clear()
    emit('restocked', result.product, result.created_batch_ids.length)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('restockFailed')
  } finally {
    saving.value = false
  }
}

async function close() {
  if (saving.value) return
  await draft.clear()
  emit('close')
}

function onKey(event: KeyboardEvent) { if (event.key === 'Escape') void close() }
onMounted(() => window.addEventListener('keydown', onKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <div class="rs-backdrop" role="presentation" @click.self="close">
    <section class="rs-modal" role="dialog" aria-modal="true" aria-labelledby="rs-title">
      <header>
        <div><p>{{ product.name }}</p><h2 id="rs-title">{{ t('restockTitle') }}</h2></div>
        <button type="button" class="rs-icon" :aria-label="t('cancel')" :title="t('cancel')" :disabled="saving" @click="close"><X :size="18" /></button>
      </header>

      <form @submit.prevent="confirm">
        <p class="rs-hint">{{ t('restockHint') }}</p>
        <label class="rs-field">
          <span>{{ t('restockPickBatches') }}</span>
          <EntityAutocomplete
              v-model="search"
              v-model:selected-id="selectedId"
              :items="options"
              :allow-create="false"
              :placeholder="options.length ? t('restockSearchPlaceholder') : t('restockAllPicked')"
              :maxlength="120"
          />
        </label>

        <p v-if="!rows.length" class="rs-empty">{{ t('restockNoRows') }}</p>
        <div v-else class="rs-rows">
          <article v-for="(row, index) in rows" :key="row.key" class="rs-row">
            <div class="rs-source">
              <span class="rs-thumb">
                <img v-if="row.source.photo_url" :src="api.apiUrl(row.source.photo_url)" :alt="row.source.color_name">
                <ImageOff v-else :size="16" />
              </span>
              <span class="rs-source-copy">
                <strong><i :style="{ backgroundColor: row.source.color_hex }" /><bdi>{{ labelOf(row.source) }}</bdi></strong>
                <small dir="auto">{{ row.source.description || t('restockNoDescription') }}</small>
              </span>
              <button type="button" class="rs-icon danger" :aria-label="t('removeBatch')" :title="t('removeBatch')" :disabled="saving" @click="rows.splice(index, 1)"><Trash2 :size="15" /></button>
            </div>
            <div class="rs-inputs">
              <label><span>{{ t('batchQuantity') }} *</span><input v-model="row.quantity" type="number" min="1" step="1" required placeholder="0"></label>
              <label><span>{{ t('batchPrice') }} ({{ row.source.currency }}) *</span><input v-model="row.price" type="number" min="0" step="0.01" required></label>
            </div>
            <small v-if="(row.quantity !== '' || row.price === '') && rowError(row)" class="rs-row-error">{{ rowError(row) }}</small>
          </article>
        </div>

        <p v-if="error" class="rs-error" role="alert">{{ error }}</p>
        <footer>
          <span v-if="rows.length" class="rs-summary">{{ rows.length }} {{ t('batchesCount') }} · {{ totalUnits.toLocaleString(intlLocale) }} {{ t('units') }}</span>
          <button type="button" class="rs-secondary" :disabled="saving" @click="close">{{ t('cancel') }}</button>
          <button type="submit" class="rs-primary" :disabled="!valid || saving">
            <LoaderCircle v-if="saving" class="spin" :size="15" /><PackagePlus v-else :size="15" />{{ t('restockConfirm') }}
          </button>
        </footer>
      </form>
    </section>
  </div>
</template>

<style scoped>
.rs-backdrop { position: fixed; inset: 0; z-index: 120; display: grid; place-items: center; padding: 16px; background: var(--scrim); backdrop-filter: blur(3px); }
.rs-modal { width: min(680px, 100%); max-height: calc(100vh - 32px); overflow: auto; border: 1px solid var(--line); border-radius: var(--radius-xl); background: var(--panel); color: var(--text); box-shadow: var(--shadow); animation: rs-pop var(--dur-base) var(--ease-out); }
.rs-modal > header { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; padding: 20px 22px 14px; border-bottom: 1px solid var(--line); }
.rs-modal > header p { margin: 0 0 2px; color: var(--muted); font-size: 12.5px; }
.rs-modal > header h2 { margin: 0; font-size: 19px; }
form { display: grid; gap: 14px; padding: 18px 22px 22px; }
.rs-hint { margin: 0; color: var(--muted); font-size: 13px; line-height: 1.55; }
.rs-field { display: grid; gap: 7px; font-size: 13px; font-weight: 650; color: var(--muted); }
.rs-empty { margin: 0; padding: 18px; border: 1px dashed var(--line-strong); border-radius: var(--radius-md); color: var(--muted-2); font-size: 13px; text-align: center; }
.rs-rows { display: grid; gap: 10px; }
.rs-row { display: grid; gap: 10px; padding: 12px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); animation: rs-pop var(--dur-base) var(--ease-out); }
.rs-source { display: flex; align-items: center; gap: 10px; min-width: 0; }
.rs-thumb { width: 42px; height: 42px; flex: none; display: grid; place-items: center; overflow: hidden; border-radius: 10px; border: 1px solid var(--line); background: var(--panel-3); color: var(--muted-2); }
.rs-thumb img { width: 100%; height: 100%; object-fit: cover; }
.rs-source-copy { flex: 1; min-width: 0; display: grid; gap: 2px; }
.rs-source-copy strong { display: flex; align-items: center; gap: 7px; font-size: 13.5px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.rs-source-copy i { width: 12px; height: 12px; flex: none; border-radius: 50%; border: 1px solid color-mix(in srgb, var(--text) 18%, transparent); }
.rs-source-copy small { color: var(--muted); font-size: 12px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.rs-inputs { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.rs-inputs label { display: grid; gap: 5px; font-size: 12.5px; font-weight: 650; color: var(--muted); }
.rs-inputs input { height: 40px; padding-inline: 12px; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--input-bg); color: var(--text); font: inherit; }
.rs-row-error, .rs-error { margin: 0; color: var(--danger); font-size: 12.5px; }
.rs-error { padding: 10px 12px; border-radius: var(--radius-sm); background: var(--danger-soft); }
.rs-icon { width: 34px; height: 34px; flex: none; display: grid; place-items: center; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel); color: var(--muted); cursor: pointer; }
.rs-icon.danger:hover:not(:disabled) { color: var(--danger); border-color: var(--danger); }
footer { display: flex; align-items: center; justify-content: flex-end; gap: 10px; flex-wrap: wrap; padding-top: 2px; }
.rs-summary { margin-inline-end: auto; color: var(--muted); font-size: 13px; }
.rs-secondary, .rs-primary { display: inline-flex; align-items: center; gap: 7px; height: 40px; padding-inline: 16px; border-radius: var(--radius-sm); font: inherit; font-weight: 650; cursor: pointer; }
.rs-secondary { border: 1px solid var(--line); background: var(--panel); color: var(--text); }
.rs-primary { border: 1px solid var(--accent-dark); background: var(--accent); color: var(--accent-contrast); }
.rs-primary:disabled, .rs-secondary:disabled, .rs-icon:disabled { opacity: .5; cursor: not-allowed; }
.spin { animation: rs-spin 1s linear infinite; }
@keyframes rs-spin { to { transform: rotate(360deg); } }
@keyframes rs-pop { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
@media (max-width: 560px) { .rs-inputs { grid-template-columns: 1fr; } }
</style>
