<script setup lang="ts">
/**
 * Receive stock at a merchant: allocate already-recorded, unassigned units of a product to a merchant,
 * from the oldest variant (FIFO) or from a chosen variant. Merchants come from the shared Pinia store;
 * the reactive form is auto-saved until it is submitted or cancelled.
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { X } from '@lucide/vue'
import { useAdminApi, type AdminProduct } from '~/composables/useAdminApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useAutosave } from '~/composables/useAutosave'
import { useMerchantsStore } from '~/stores/merchants'

const props = defineProps<{ product: AdminProduct }>()
const emit = defineEmits<{ close: []; stocked: [product: AdminProduct] }>()
const api = useAdminApi()
const { t, intlLocale } = useAppPreferences()
const merchants = useMerchantsStore()

const form = reactive({ mode: 'fifo' as 'fifo' | 'selected', merchantId: '', productPropId: '', quantity: '', note: '' })
const busy = ref(false)
const error = ref('')

const batches = computed(() => [...(props.product.product_props || [])]
  .sort((a, b) => String(a.created_at || '').localeCompare(String(b.created_at || ''))))

function formatMoney(value: string, currency: string) {
  try {
    return new Intl.NumberFormat(intlLocale.value, { style: 'currency', currency, maximumFractionDigits: 2 }).format(Number(value))
  } catch {
    return `${value} ${currency}`
  }
}

// Default to the first merchant once the list is known (and keep a choice that is still active).
watch(() => merchants.items, items => {
  if (!items.some(item => item.id === form.merchantId)) form.merchantId = items[0]?.id || ''
})

const draft = useAutosave(`stock.${props.product.id}`, () => form, async saved => {
  await merchants.load()
  Object.assign(form, {
    mode: saved.mode === 'selected' ? 'selected' : 'fifo',
    merchantId: merchants.byId(saved.merchantId) ? saved.merchantId : form.merchantId,
    productPropId: batches.value.some(batch => batch.id === saved.productPropId) ? saved.productPropId : '',
    quantity: String(saved.quantity ?? ''),
    note: String(saved.note ?? ''),
  })
})

async function submit() {
  const quantity = Number(form.quantity)
  if (busy.value) return
  if (form.mode === 'selected' && !form.productPropId) {
    error.value = t('selectProductBatch')
    return
  }
  if (!form.merchantId || !Number.isSafeInteger(quantity) || quantity <= 0) {
    error.value = t('stockValidation')
    return
  }
  busy.value = true
  error.value = ''
  try {
    const result = await api.stockProduct(props.product.id, {
      mode: form.mode,
      merchant_id: form.merchantId,
      quantity,
      product_prop_id: form.mode === 'selected' ? form.productPropId : undefined,
      note: form.note.trim() || undefined,
    })
    await draft.clear()
    emit('stocked', result.product)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('stockFailed')
  } finally {
    busy.value = false
  }
}

async function cancel() {
  if (busy.value) return
  await draft.clear()
  emit('close')
}

const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') void cancel() }
onMounted(() => {
  window.addEventListener('keydown', onKey)
  void merchants.load()
})
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <div class="product-modal-backdrop" role="presentation" @click.self="cancel">
    <section class="product-editor-modal" role="dialog" aria-modal="true" aria-labelledby="stock-editor-title">
      <header>
        <div>
          <p>{{ t('merchantInventory') }}</p>
          <h2 id="stock-editor-title">{{ t('stockAtMerchant') }}</h2>
        </div>
        <button type="button" :aria-label="t('close')" :title="t('close')" @click="cancel"><X :size="18" /></button>
      </header>

      <form @submit.prevent="submit">
        <div class="stock-product-summary">
          <span class="color-dot" :style="{ backgroundColor: product.color_hex || 'var(--muted-2)' }" />
          <div>
            <strong dir="auto">{{ product.name }}</strong>
            <small>{{ product.barcode || product.id }}</small>
          </div>
        </div>

        <div class="product-form-grid">
          <label class="product-form-field product-form-wide">
            <span>{{ t('stockBatchMode') }}</span>
            <select v-model="form.mode">
              <option value="fifo">{{ t('fifoOldestBatch') }}</option>
              <option value="selected">{{ t('selectExistingBatch') }}</option>
            </select>
          </label>

          <label v-if="form.mode === 'selected'" class="product-form-field product-form-wide">
            <span>{{ t('selectProductBatch') }} *</span>
            <select v-model="form.productPropId" required>
              <option value="" disabled>{{ t('selectBatchPlaceholder') }}</option>
              <option v-for="batch in batches" :key="batch.id" :value="batch.id">
                {{ formatMoney(batch.price, batch.currency) }} · {{ batch.color_name }} ·
                {{ batch.unassigned_quantity ?? batch.quantity }} {{ t('unassignedQuantity') }}
              </option>
            </select>
          </label>

          <label class="product-form-field product-form-wide">
            <span>{{ t('receivingMerchant') }} *</span>
            <select v-model="form.merchantId" required>
              <option value="" disabled>{{ t('selectMerchant') }}</option>
              <option v-for="merchant in merchants.items" :key="merchant.id" :value="merchant.id">{{ merchant.name }}</option>
            </select>
          </label>

          <label class="product-form-field product-form-wide">
            <span>{{ t('quantityToReceive') }} *</span>
            <input v-model="form.quantity" type="number" min="1" step="1" required placeholder="0">
          </label>

          <label class="product-form-field product-form-wide">
            <span>{{ t('stockNote') }}</span>
            <textarea v-model="form.note" rows="2" maxlength="1000" :placeholder="t('stockNoteOptional')" />
          </label>
        </div>

        <p v-if="error || merchants.error" class="product-form-error" role="alert">{{ error || merchants.error }}</p>

        <footer>
          <span>{{ t('stockMovementRecorded') }}</span>
          <div>
            <button type="button" class="editor-cancel" @click="cancel">{{ t('cancel') }}</button>
            <button type="submit" class="editor-save" :disabled="busy || !merchants.items.length">
              {{ busy ? t('loading') : t('receiveStock') }}
            </button>
          </div>
        </footer>
      </form>
    </section>
  </div>
</template>

<style scoped>
.product-modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 120;
  background: var(--scrim);
  backdrop-filter: blur(3px);
  display: grid;
  place-items: center;
  padding: 18px;
}

.product-editor-modal {
  width: min(650px, 100%);
  max-height: min(92vh, 850px);
  overflow: auto;
  background: var(--panel);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow);
}

.product-editor-modal > header {
  padding: 20px 22px 16px;
  border-bottom: 1px solid var(--line);
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
}

.product-editor-modal > header p {
  font-size: 12.5px;
  letter-spacing: 1.3px;
  font-weight: 850;
  color: var(--muted-2);
  margin: 0 0 6px;
}

.product-editor-modal > header h2 {
  font-size: 22px;
  letter-spacing: -.4px;
  color: var(--text);
  margin: 0;
}

.product-editor-modal > header button {
  height: 30px;
  width: 30px;
  border: 0;
  border-radius: 8px;
  background: var(--panel-2);
  color: var(--muted);
  display: grid;
  place-items: center;
  cursor: pointer;
}

.product-editor-modal form {
  padding: 18px 22px 20px;
}

.product-form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.product-form-wide {
  grid-column: 1 / -1;
}

.product-form-field {
  display: grid;
  gap: 7px;
  color: var(--muted);
  font-size: 13px;
  font-weight: 750;
}

.product-form-field input,
.product-form-field textarea {
  width: 100%;
  min-width: 0;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: var(--panel);
  color: var(--text);
  padding: 10px 11px;
  font: inherit;
  font-size: 14px;
  outline: 0;
}

.product-form-field input:focus,
.product-form-field textarea:focus {
  border-color: var(--accent-border);
  background: var(--panel);
  box-shadow: 0 0 0 3px color-mix(in srgb, color-mix(in srgb, var(--accent) 100%, transparent) 8%, transparent);
}

.product-form-field input[type='file'] {
  padding: 8px;
  background: var(--panel);
}

.product-form-field small {
  font-size: 12.5px;
  color: var(--muted-2);
  font-weight: 600;
}

.product-editor-modal form > footer {
  margin-top: 19px;
  padding-top: 15px;
  border-top: 1px solid var(--line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
}

.product-editor-modal form > footer > span {
  max-width: 260px;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--muted-2);
}

.product-editor-modal form > footer > div {
  display: flex;
  gap: 8px;
}

.editor-cancel,
.editor-save {
  height: 36px;
  padding: 0 13px;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 800;
  cursor: pointer;
}

.editor-cancel {
  border: 1px solid var(--line);
  background: var(--panel);
  color: var(--muted);
}

.editor-save {
  border: 1px solid var(--accent);
  background: color-mix(in srgb, var(--accent) 55%, var(--panel));
  color: var(--accent-contrast);
}

.editor-save:disabled {
  opacity: .55;
  cursor: wait;
}

.product-form-error {
  margin: 14px 0 0;
  padding: 10px 12px;
  border-radius: 8px;
  font-size: 13px;
}

.product-form-error {
  color: var(--danger);
  background: var(--panel-2);
}

.color-dot {
  width: 18px;
  height: 18px;
  display: inline-block;
  border-radius: 50%;
  border: 1px solid color-mix(in srgb, var(--muted-2) 13%, transparent);
  flex-shrink: 0;
}

.product-form-field select {
  width: 100%;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: var(--panel);
  color: var(--text);
  padding: 10px 11px;
  font: inherit;
  font-size: 14px;
}

.stock-product-summary {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 15px 22px;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--panel);
}

.stock-product-summary > div {
  display: grid;
  gap: 4px;
}

.stock-product-summary strong {
  font-size: 15px;
  color: var(--text);
}

.stock-product-summary small {
  font-size: 13px;
  color: var(--muted);
}

@media (max-width: 600px) {
  .product-editor-modal form {
      padding: 15px;
  }
  .product-editor-modal > header {
      padding: 17px 15px;
  }
  .product-form-grid {
      grid-template-columns: 1fr;
  }
  .product-form-wide {
      grid-column: auto;
  }
  .product-editor-modal form > footer {
      align-items: flex-start;
      flex-direction: column;
  }
  .product-editor-modal form > footer > div {
      width: 100%;
  }
  .product-editor-modal form > footer > div button {
      flex: 1;
  }
}
</style>
