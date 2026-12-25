<script setup lang="ts">
/**
 * Prepare to stock-out (تحرير الطلبية للصرف), from Reports & tools: the variants ticked on the Products page (of one
 * product or several), a quantity for each, then export the order (PDF / Excel without prices, named after the product
 * when there is one) or stock it out to one merchant in one go.
 * Only selected variants with units available are listed, ticked, each waiting for its quantity. A quantity is typed, then
 * saved with ✓ or Enter into a label that can be edited again (like the merchant codes in Add product). Prices come from
 * the API's plan: each variant's oldest stock first, at that stock's price; when it is not enough the rest comes from the
 * next stock, and the dialog says so.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { Check, ChevronDown, Download, FileSpreadsheet, FileText, LoaderCircle, PackageMinus, Pencil, Tag, TriangleAlert, X } from '@lucide/vue'
import EntityAutocomplete from '~/components/common/EntityAutocomplete.vue'
import { useAdminApi, type AdminProduct, type OrderVariant, type SelectedVariant, type StockOutPart, type StockOutPlan } from '~/composables/useAdminApi'
import { useActionToast } from '~/composables/useActionToast'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useConfirm } from '~/composables/useConfirm'
import { useFieldErrors } from '~/composables/useFieldErrors'
import { useMerchantsStore } from '~/stores/merchants'
import { variantLabel } from '~/utils/variantLabel'

const props = defineProps<{ lines: SelectedVariant[] }>()
const emit = defineEmits<{ close: []; done: [products: AdminProduct[]] }>()
const api = useAdminApi()
const { t, locale, intlLocale } = useAppPreferences()
const { confirm } = useConfirm()
const actionToast = useActionToast()
const merchants = useMerchantsStore()

interface Pick { text: string | number; quantity: number | null; editing: boolean }
/** Units that can leave now: what is not held by a merchant balance (same rule as Stock Out). */
const available = (variant: OrderVariant) => Math.max(0, variant.unassigned_quantity ?? variant.quantity)
const stocked = computed(() => props.lines.filter(line => available(line.variant) > 0))
const variants = computed(() => stocked.value.map(line => line.variant))
const productOf = (variant: OrderVariant) => props.lines.find(line => line.variant.id === variant.id)!.product
const products = computed(() => [...new Map(props.lines.map(line => [line.product.id, line.product])).values()])
/** Selected variants with nothing to stock out are left out of the list (and counted). */
const leftOut = computed(() => props.lines.length - stocked.value.length)
const picks = reactive(new Map<string, Pick>(stocked.value.map(line => [line.variant.id, { text: '', quantity: null, editing: true }])))
const merchantText = ref('')
const merchantId = ref<string | null>(null)
const plan = ref<StockOutPlan | null>(null)
const planning = ref(false)
const working = ref<'' | 'pdf' | 'xlsx' | 'stockOut'>('')
const error = ref('')
const menuOpen = ref(false)
const productName = (product: SelectedVariant['product']) => (locale.value === 'ar' && product.name_ar?.trim()) || product.name
/** The product's name, or "3 products" when the variants come from several. */
const name = computed(() => products.value.length === 1 ? productName(products.value[0]!) : fill('orderProducts', { count: count(products.value.length) }))
const merchantItems = computed(() => merchants.items.map(item => ({ id: item.id, label: item.name })).sort((a, b) => a.label.localeCompare(b.label)))
/** Saved quantities, in the order of the variants. */
const items = computed(() => variants.value.flatMap(variant => {
  const pick = picks.get(variant.id)
  return pick?.quantity && !pick.editing ? [{ product_prop_id: variant.id, quantity: pick.quantity }] : []
}))
const editing = computed(() => [...picks.values()].some(pick => pick.editing))
const lineOf = (id: string) => plan.value?.lines.find(line => line.product_prop_id === id)
const money = (amount: string, currency: string) => new Intl.NumberFormat(intlLocale.value, { style: 'currency', currency }).format(Number(amount))
const date = (value: string) => new Intl.DateTimeFormat(intlLocale.value, { dateStyle: 'medium' }).format(new Date(value))
const count = (value: number) => new Intl.NumberFormat(intlLocale.value).format(value)
const fill = (key: string, values: Record<string, string | number>) => Object.entries(values).reduce((text, [k, v]) => text.replaceAll(`{${k}}`, String(v)), t(key))
const brokenPhotos = reactive(new Set<string>())
/** The variant's main photo, from the API's address (as the catalogue shows it); its colour when it has none or it fails. */
const photo = (variant: OrderVariant) => {
  const url = brokenPhotos.has(variant.id) ? null : variant.photos?.[0]?.url || variant.photo_url
  return url ? api.apiUrl(url) : null
}
const skuOf = (variant: OrderVariant) => (variant.merchant_skus?.find(item => item.merchant_id === merchantId.value) ?? variant.merchant_skus?.[0])?.sku ?? null
const partText = (part: StockOutPart, currency: string) => fill(part.received_at ? 'orderPart' : 'orderPartEarlier', {
  count: count(part.quantity), price: money(part.unit_price, currency), date: part.received_at ? date(part.received_at) : '',
})

const quantityField = (variant: OrderVariant) => `quantity-${variant.id}`
/** The quantities being typed (a saved one is right), and the merchant. */
const errors = useFieldErrors(() => ({
  merchant: [merchantText.value, merchantId.value ? '' : t('orderNeedMerchant')],
  ...Object.fromEntries(variants.value.filter(variant => picks.get(variant.id)?.editing).map(variant => {
    const [text, max] = [picks.get(variant.id)!.text, available(variant)]
    const right = /^\d+$/.test(String(text ?? '').trim()) && Number(text) >= 1 && Number(text) <= max
    return [quantityField(variant), [text, right ? '' : fill('orderQuantityInvalid', { max: count(max) })]]
  })),
}))
watch([picks, merchantText], () => { error.value = '' }) // what it asked for may be done now

function toggle(variant: OrderVariant) {
  if (picks.has(variant.id)) {
    picks.delete(variant.id)
    return
  }
  picks.set(variant.id, { text: '', quantity: null, editing: true })
  void nextTick(() => document.getElementById(`sod-qty-${variant.id}`)?.focus())
}
function save(variant: OrderVariant) {
  const pick = picks.get(variant.id)
  if (!pick || !errors.check([quantityField(variant)])) return
  Object.assign(pick, { quantity: Number(pick.text), editing: false })
}
function edit(variant: OrderVariant) {
  const pick = picks.get(variant.id)
  if (!pick) return
  Object.assign(pick, { text: String(pick.quantity ?? ''), editing: true })
  void nextTick(() => (document.getElementById(`sod-qty-${variant.id}`) as HTMLInputElement | null)?.select())
}
function cancel(variant: OrderVariant) {
  const pick = picks.get(variant.id)
  if (!pick?.quantity) picks.delete(variant.id) // never saved: unpick
  else Object.assign(pick, { editing: false })
}

/* The plan: what each saved quantity costs, oldest stock first (nothing changes until Stock out). */
let planTimer: ReturnType<typeof setTimeout> | undefined
let planController: AbortController | null = null
watch([items, merchantId], () => {
  clearTimeout(planTimer)
  planController?.abort()
  if (!items.value.length) { plan.value = null; planning.value = false; return }
  planning.value = true
  planTimer = setTimeout(async () => {
    const controller = planController = new AbortController()
    try {
      plan.value = await api.planStockOutOrder({ items: items.value, merchant_id: merchantId.value }, controller.signal)
      error.value = ''
    } catch (cause) {
      if (!controller.signal.aborted) error.value = cause instanceof Error ? cause.message : t('orderPlanFailed')
    } finally {
      if (planController === controller) planning.value = false
    }
  }, 250)
}, { deep: true })

function ready(needMerchant: boolean) {
  const typing = variants.value.filter(variant => picks.get(variant.id)?.editing).map(quantityField)
  const right = errors.check(needMerchant ? ['merchant', ...typing] : typing)
  error.value = editing.value ? t('orderFinishEditing') : !items.value.length ? t('orderNeedVariant') : ''
  return right && !error.value
}

async function exportAs(format: 'pdf' | 'xlsx') {
  menuOpen.value = false
  if (working.value || !ready(false)) return
  working.value = format
  try {
    const { blob, filename } = await api.exportStockOutOrder({ items: items.value, merchant_id: merchantId.value }, format, locale.value === 'ar' ? 'ar' : 'en')
    const link = Object.assign(document.createElement('a'), { href: URL.createObjectURL(blob), download: filename })
    document.body.append(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(link.href), 10_000)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('orderExportFailed')
  } finally {
    working.value = ''
  }
}

async function stockOut() {
  if (working.value || !ready(true)) return
  const merchant = merchants.items.find(item => item.id === merchantId.value)
  const units = items.value.reduce((sum, item) => sum + item.quantity, 0)
  if (!merchant || !await confirm({ title: t('orderConfirmTitle'), message: fill('orderConfirmMessage', { count: count(units), name: name.value, merchant: merchant.name }), confirmLabel: t('orderStockOut') })) return
  working.value = 'stockOut'
  try {
    const result = await api.stockOutOrder({ items: items.value, merchant_id: merchant.id })
    actionToast.done('withdrawn', { name: name.value, count: count(units), merchant: merchant.name })
    emit('done', result.products)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('orderFailed')
  } finally {
    working.value = ''
  }
}

function close() {
  if (working.value !== 'stockOut') emit('close')
}
function onKey(event: KeyboardEvent) {
  if (event.key !== 'Escape') return
  if (menuOpen.value) menuOpen.value = false
  else close()
}
function onPointer(event: PointerEvent) {
  if (menuOpen.value && !(event.target as Element | null)?.closest('.sod-export')) menuOpen.value = false
}
onMounted(() => {
  void merchants.load()
  void nextTick(() => variants.value[0] && document.getElementById(`sod-qty-${variants.value[0].id}`)?.focus())
  window.addEventListener('keydown', onKey)
  window.addEventListener('pointerdown', onPointer)
})
onBeforeUnmount(() => {
  clearTimeout(planTimer)
  planController?.abort()
  window.removeEventListener('keydown', onKey)
  window.removeEventListener('pointerdown', onPointer)
})
</script>

<template>
  <div class="sod-backdrop" @click.self="close">
    <section class="sod-box" role="dialog" aria-modal="true" aria-labelledby="sod-title">
      <header class="sod-head">
        <div>
          <small>{{ name }}</small>
          <h2 id="sod-title">{{ t('orderTitle') }}</h2>
        </div>
        <button type="button" class="sod-icon" :aria-label="t('close')" :title="t('close')" :disabled="working === 'stockOut'" @click="close"><X :size="17" /></button>
      </header>

      <div class="sod-body" @focusout="errors.leave">
        <p class="sod-lead">{{ t('orderLead') }}</p>
        <div class="sod-item"><label class="sod-field">
          <span>{{ t('orderTo') }}</span>
          <EntityAutocomplete v-bind="errors.field('merchant')" v-model="merchantText" v-model:selected-id="merchantId" :items="merchantItems" :placeholder="t('invMerchantPlaceholder')" :maxlength="160" />
        </label>
          <FieldError :errors="errors" name="merchant" />
          <small class="sod-hint">{{ t('orderToHint') }}</small></div>

        <h3>{{ t('orderVariants') }}</h3>
        <p v-if="!variants.length" class="sod-empty">{{ t('toolsNoStock') }}</p>
        <p v-else-if="leftOut" class="sod-note">{{ fill('orderLeftOut', { count: count(leftOut) }) }}</p>
        <ul v-else class="sod-variants">
          <li v-for="variant in variants" :key="variant.id" :class="{ picked: picks.has(variant.id) }">
            <div class="sod-row">
              <label class="sod-pick">
                <input type="checkbox" :checked="picks.has(variant.id)" :aria-label="`${productName(productOf(variant))} · ${variantLabel(variant)}`" @change="toggle(variant)">
                <img v-if="photo(variant)" :src="photo(variant)!" alt="" class="sod-photo" @error="brokenPhotos.add(variant.id)">
                <span v-else class="sod-photo" :style="{ background: variant.color_hex || undefined }" />
                <span class="sod-name">
                  <strong><bdi>{{ variantLabel(variant) }}</bdi></strong>
                  <small v-if="products.length > 1" class="sod-product"><bdi>{{ productName(productOf(variant)) }}</bdi></small>
                  <small><code v-if="skuOf(variant)" dir="ltr">{{ skuOf(variant) }}</code> · {{ fill('orderAvailable', { count: count(available(variant)) }) }}</small>
                </span>
              </label>
              <span v-if="picks.get(variant.id)?.quantity && !picks.get(variant.id)?.editing" class="sod-chip">
                <PackageMinus :size="13" />
                <strong>{{ fill('orderUnits', { count: count(picks.get(variant.id)!.quantity!) }) }}</strong>
                <bdi v-if="lineOf(variant.id)">{{ money(lineOf(variant.id)!.total, lineOf(variant.id)!.currency) }}</bdi>
                <button type="button" class="sod-icon small" :aria-label="t('orderEditQuantity')" :title="t('orderEditQuantity')" @click="edit(variant)"><Pencil :size="13" /></button>
                <button type="button" class="sod-icon small" :aria-label="t('orderRemove')" :title="t('orderRemove')" @click="toggle(variant)"><X :size="13" /></button>
              </span>
            </div>

            <div v-if="picks.get(variant.id)?.editing" class="sod-entry">
              <label class="sod-field">
                <span>{{ t('orderQuantity') }} *</span>
                <input
                  :id="`sod-qty-${variant.id}`"
                  v-model="picks.get(variant.id)!.text"
                  type="number"
                  inputmode="numeric"
                  min="1"
                  :max="available(variant)"
                  step="1"
                  v-bind="errors.field(quantityField(variant))"
                  @keydown.enter.prevent="save(variant)"
                >
                <small>{{ fill('orderQuantityHint', { max: count(available(variant)) }) }}</small>
              </label>
              <button type="button" class="sod-ok" :aria-label="t('orderConfirmQuantity')" :title="t('orderConfirmQuantity')" @click="save(variant)"><Check :size="16" /></button>
              <button type="button" class="sod-icon" :aria-label="t('cancel')" :title="t('cancel')" @click="cancel(variant)"><X :size="15" /></button>
            </div>
            <FieldError :errors="errors" :name="quantityField(variant)" />

            <div v-if="lineOf(variant.id) && !picks.get(variant.id)?.editing" :class="['sod-fifo', { split: lineOf(variant.id)!.split }]">
              <template v-if="lineOf(variant.id)!.split">
                <p><TriangleAlert :size="14" />{{ t('orderSplit') }}</p>
                <ol><li v-for="(part, index) in lineOf(variant.id)!.parts" :key="index">{{ partText(part, lineOf(variant.id)!.currency) }}</li></ol>
              </template>
              <p v-else><Tag :size="13" />{{ partText(lineOf(variant.id)!.parts[0]!, lineOf(variant.id)!.currency) }}</p>
            </div>
          </li>
        </ul>
      </div>

      <footer class="sod-foot">
        <p v-if="error" class="sod-error" role="alert">{{ error }}</p>
        <p class="sod-total" aria-live="polite">
          <LoaderCircle v-if="planning" :size="14" class="sod-spin" />
          <template v-for="total in plan?.totals ?? []" :key="total.currency">{{ fill('orderTotal', { count: count(total.quantity), amount: money(total.amount, total.currency) }) }}</template>
        </p>
        <div class="sod-actions">
          <div class="sod-export">
            <button type="button" class="sod-secondary" aria-haspopup="menu" :aria-expanded="menuOpen" :disabled="!!working" @click="menuOpen = !menuOpen">
              <LoaderCircle v-if="working === 'pdf' || working === 'xlsx'" :size="15" class="sod-spin" /><Download v-else :size="15" />
              {{ t('orderExport') }}<ChevronDown :size="14" />
            </button>
            <Transition name="sod-menu">
              <div v-if="menuOpen" class="sod-menu" role="menu">
                <button type="button" role="menuitem" @click="exportAs('pdf')"><FileText :size="15" />{{ t('orderExportPdf') }}</button>
                <button type="button" role="menuitem" @click="exportAs('xlsx')"><FileSpreadsheet :size="15" />{{ t('orderExportXlsx') }}</button>
              </div>
            </Transition>
          </div>
          <button type="button" class="sod-primary" :disabled="!!working" @click="stockOut">
            <LoaderCircle v-if="working === 'stockOut'" :size="15" class="sod-spin" /><PackageMinus v-else :size="15" />
            {{ working === 'stockOut' ? t('orderStockingOut') : t('orderStockOut') }}
          </button>
        </div>
      </footer>
    </section>
  </div>
</template>

<style scoped>
.sod-backdrop { position: fixed; inset: 0; z-index: 80; display: grid; place-items: center; padding: 16px; background: rgb(8 12 20 / .55); backdrop-filter: blur(3px); animation: sod-fade var(--dur-base) var(--ease-out); }
.sod-box { display: flex; flex-direction: column; width: min(640px, 100%); max-height: calc(100dvh - 32px); border: 1px solid var(--line); border-radius: var(--radius-lg); background: var(--panel); color: var(--text); box-shadow: var(--shadow-lg, 0 24px 60px rgb(0 0 0 / .3)); animation: sod-rise var(--dur-base) var(--ease-out); }
.sod-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; padding: 20px 22px 12px; }
.sod-head small { color: var(--muted); font-size: 12.5px; }
.sod-head h2 { margin: 2px 0 0; font-size: 20px; }
.sod-body { display: grid; gap: 12px; padding: 4px 22px 16px; overflow-y: auto; }
.sod-lead { margin: 0; color: var(--muted); font-size: 13px; }
.sod-body h3 { margin: 4px 0 0; font-size: 14px; }
.sod-field, .sod-item { display: grid; gap: 5px; font-size: 13px; }
.sod-field > span { font-weight: 700; }
.sod-field small, .sod-hint { color: var(--muted); font-size: 12px; }
.sod-field input { height: 40px; padding: 0 12px; border: 1px solid var(--line-strong); border-radius: var(--radius-sm); background: var(--panel-2); color: var(--text); font: inherit; }
.sod-note { margin: 0; color: var(--muted); font-size: 12.5px; }
.sod-name .sod-product { color: var(--text); font-weight: 650; }
.sod-empty { margin: 0; padding: 14px; border: 1px dashed var(--line-strong); border-radius: var(--radius-md); color: var(--muted); font-size: 13px; }
.sod-variants { display: grid; gap: 10px; margin: 0; padding: 0; list-style: none; }
.sod-variants > li { display: grid; gap: 10px; padding: 10px 12px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); box-shadow: 0 1px 2px rgb(0 0 0 / .06); transition: border-color var(--dur-fast), box-shadow var(--dur-fast); }
.sod-variants > li.picked { border-color: var(--accent-border); box-shadow: 0 4px 14px color-mix(in srgb, var(--accent) 16%, transparent); }
.sod-row { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; }
.sod-pick { display: flex; align-items: center; gap: 10px; min-width: 0; cursor: pointer; }
.sod-pick input { width: 18px; height: 18px; accent-color: var(--accent); }
.sod-photo { flex: none; width: 38px; height: 38px; border: 1px solid var(--line); border-radius: 8px; object-fit: cover; }
.sod-name { display: grid; min-width: 0; }
.sod-name strong { font-size: 13.5px; }
.sod-name small { color: var(--muted); font-size: 12px; }
.sod-name code { font-weight: 700; }
.sod-chip { display: inline-flex; align-items: center; gap: 7px; padding: 4px; padding-inline-start: 10px; border: 1px solid var(--accent-border); border-radius: 99px; background: var(--panel); font-size: 12.5px; animation: sod-pop var(--dur-base) var(--ease-out); }
.sod-chip svg { color: var(--accent-text); }
.sod-chip bdi { color: var(--muted); }
.sod-entry { display: grid; grid-template-columns: minmax(0, 1fr) auto auto; align-items: start; gap: 8px; animation: sod-pop var(--dur-base) var(--ease-out); }
.sod-entry > button { margin-top: 23px; }
.sod-fifo { display: grid; gap: 4px; padding: 8px 10px; border-radius: var(--radius-sm); background: color-mix(in srgb, var(--accent-soft) 60%, transparent); font-size: 12.5px; line-height: 1.6; }
.sod-fifo.split { border: 1px solid color-mix(in srgb, var(--warning, #c98a10) 45%, transparent); background: color-mix(in srgb, var(--warning, #c98a10) 10%, transparent); }
.sod-fifo p { display: flex; align-items: center; gap: 6px; margin: 0; font-weight: 650; }
.sod-fifo.split p svg { color: var(--warning, #c98a10); }
.sod-fifo ol { margin: 0; padding-inline-start: 22px; }
.sod-icon, .sod-ok { display: inline-grid; place-items: center; width: 36px; height: 36px; border: 1px solid var(--line); border-radius: 50%; background: var(--panel); color: var(--muted); cursor: pointer; }
.sod-icon.small { width: 26px; height: 26px; }
.sod-icon:hover:not(:disabled) { color: var(--text); border-color: var(--line-strong); }
.sod-ok { border-color: var(--accent); background: var(--accent); color: var(--accent-contrast); }
.sod-foot { display: grid; gap: 8px; padding: 12px 22px 18px; border-top: 1px solid var(--line); }
.sod-error { margin: 0; color: var(--danger); font-size: 13px; font-weight: 650; }
.sod-total { display: flex; align-items: center; gap: 8px; min-height: 20px; margin: 0; font-size: 13.5px; font-weight: 750; }
.sod-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 10px; }
.sod-export { position: relative; }
.sod-secondary, .sod-primary { display: inline-flex; align-items: center; gap: 7px; height: 40px; padding: 0 16px; border-radius: 99px; font: inherit; font-size: 13.5px; font-weight: 750; cursor: pointer; }
.sod-secondary { border: 1px solid var(--line-strong); background: var(--panel-2); color: var(--text); }
.sod-primary { border: 1px solid var(--accent); background: var(--accent); color: var(--accent-contrast); box-shadow: 0 6px 16px color-mix(in srgb, var(--accent) 28%, transparent); }
.sod-secondary:disabled, .sod-primary:disabled { opacity: .6; cursor: not-allowed; }
.sod-menu { position: absolute; bottom: calc(100% + 6px); inset-inline-end: 0; z-index: 2; display: grid; min-width: 170px; padding: 6px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel); box-shadow: 0 14px 34px rgb(0 0 0 / .18); }
.sod-menu button { display: flex; align-items: center; gap: 9px; height: 38px; padding: 0 10px; border: 0; border-radius: var(--radius-sm); background: none; color: var(--text); font: inherit; font-size: 13.5px; font-weight: 650; text-align: start; cursor: pointer; }
.sod-menu button:hover, .sod-menu button:focus-visible { background: var(--panel-2); }
.sod-spin { animation: sod-spin 0.9s linear infinite; }
.sod-menu-enter-active, .sod-menu-leave-active { transition: opacity var(--dur-fast), transform var(--dur-fast); }
.sod-menu-enter-from, .sod-menu-leave-to { opacity: 0; transform: translateY(4px); }
@keyframes sod-fade { from { opacity: 0; } }
@keyframes sod-rise { from { opacity: 0; transform: translateY(12px) scale(.98); } }
@keyframes sod-pop { from { opacity: 0; transform: scale(.94); } }
@keyframes sod-spin { to { transform: rotate(360deg); } }
@media (max-width: 600px) {
  .sod-head, .sod-body, .sod-foot { padding-inline: 16px; }
  .sod-actions > * { flex: 1; }
  .sod-actions button { width: 100%; justify-content: center; }
}
@media (prefers-reduced-motion: reduce) { .sod-backdrop, .sod-box, .sod-chip, .sod-entry { animation: none; } }
</style>
