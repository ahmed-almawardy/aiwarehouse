<script setup lang="ts">
/**
 * Stock In / Stock out: a variant's stocks in a pop-up, one tab per stock that still holds units (a stock withdrawn or sold
 * to 0 is no longer listed). Stock In shows them newest first, Stock out oldest first (the order they are used up).
 * The variant's numbers stay on top; the chosen stock's details are below its tab, with, on Stock out, "Withdraw from this
 * stock". The variant's other details fold under "Variant details". The page does the stock-in or withdrawal (``act``)
 * and calls ``reload`` (optionally choosing a stock) once it is done or the stock changed elsewhere.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ImageOff, LoaderCircle, PackageMinus, PackageOpen, X } from '@lucide/vue'
import FoldSection from './FoldSection.vue'
import { useAdminApi, type AdminProduct, type MerchantReceipt, type ProductPropBatch } from '~/composables/useAdminApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { descriptionBoth } from '~/utils/descriptions'
import { variantLabel } from '~/utils/variantLabel'

/** ``selectId``: the stock whose tab is chosen first (a search result opens its own stock); else the first tab. */
const props = defineProps<{ product: AdminProduct; batch: ProductPropBatch; mode: 'in' | 'out'; selectId?: string | null }>()
/** ``act``: Stock In: add stock to the variant; Stock out: withdraw from the stock (``null``: a variant with no stock rows). */
const emit = defineEmits<{ close: []; act: [row: MerchantReceipt | null] }>()
const api = useAdminApi()
const { t, intlLocale, locale } = useAppPreferences()

const PAGE = 100
const rows = ref<MerchantReceipt[]>([])
const total = ref(0)
const loading = ref(true)
const failed = ref(false)
const activeId = ref<string | null>(null)
const showDetails = ref(false)
const tabsEl = ref<HTMLElement | null>(null)
const dialogEl = ref<HTMLElement | null>(null)
/** Focus goes into the pop-up when it opens and back to the variant row when it closes. */
const opener = import.meta.client ? document.activeElement as HTMLElement | null : null
/** A save and a live update can reload at once: only the newest load is shown. */
let loadId = 0
const typeLabel = { initial: 'receiptInitial', stock_in: 'receiptStockIn', adjustment: 'receiptAdjustment' } as const

const active = computed(() => rows.value.find(row => row.id === activeId.value) ?? null)
const remaining = computed(() => rows.value.reduce((sum, row) => sum + row.remaining_quantity, 0))
/** Units that can leave now: what is not held by a merchant (Stock out), never more than the stock still holds. */
const available = computed(() => Math.max(0, props.batch.unassigned_quantity ?? props.batch.quantity))
const withdrawable = (row: MerchantReceipt) => Math.min(row.remaining_quantity, available.value)
const photo = computed(() => {
  const url = props.batch.photo_url || props.product.cover_url
  return url ? api.apiUrl(url) : ''
})
const number = (value: number) => value.toLocaleString(intlLocale.value)
function money(value: string | number | null | undefined, currency = 'EGP') {
  const amount = Number(value)
  if (value === null || value === undefined || !Number.isFinite(amount)) return '—'
  try { return new Intl.NumberFormat(intlLocale.value, { style: 'currency', currency }).format(amount) } catch { return `${amount.toFixed(2)} ${currency}` }
}
const date = (value?: string | null, style: 'short' | 'long' = 'long') => (value
  ? new Intl.DateTimeFormat(intlLocale.value, style === 'short' ? { day: 'numeric', month: 'short' } : { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))
  : '—')
const merchantFrom = computed(() => props.batch.merchant_from || props.product.merchant_from || '')
const name = computed(() => (locale.value === 'ar' && props.product.name_ar?.trim()) || props.product.name)

/** Load the open stocks (all of them, a hundred at a time); keep the chosen tab when it is still there. */
async function reload(selectId?: string | null) {
  const id = ++loadId
  loading.value = true
  failed.value = false
  try {
    const found: MerchantReceipt[] = []
    let count = 0
    do {
      const page = await api.getReceipts({ productPropId: props.batch.id, openOnly: true, order: props.mode === 'out' ? 'asc' : 'desc', limit: PAGE, offset: found.length })
      if (id !== loadId) return
      found.push(...page.items)
      count = page.total
      if (!page.items.length) break
    } while (found.length < count)
    rows.value = found
    total.value = count
    const wanted = selectId ?? activeId.value
    activeId.value = found.some(row => row.id === wanted) ? wanted : found[0]?.id ?? null
    // The chosen tab is in view, even far down a long list of stocks.
    void nextTick(() => tabsEl.value?.querySelector<HTMLElement>('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' }))
  } catch {
    if (id === loadId) failed.value = true
  } finally {
    if (id === loadId) loading.value = false
  }
}
defineExpose({ reload })

/** Arrow keys move between the tabs (Home / End: first / last), as in any tab list; right to left in Arabic. */
function onTabKey(event: KeyboardEvent, index: number) {
  const rtl = document.documentElement.dir === 'rtl'
  const steps: Record<string, number> = { ArrowRight: rtl ? -1 : 1, ArrowLeft: rtl ? 1 : -1, ArrowDown: 1, ArrowUp: -1 }
  const count = rows.value.length
  const next = event.key in steps ? index + steps[event.key]! : event.key === 'Home' ? 0 : event.key === 'End' ? count - 1 : null
  if (next === null || !count) return
  event.preventDefault()
  const row = rows.value[(next + count) % count]!
  activeId.value = row.id
  void nextTick(() => tabsEl.value?.querySelector<HTMLElement>(`[data-row="${row.id}"]`)?.focus())
}

watch(() => props.batch.id, () => { activeId.value = null; void reload() })
onMounted(() => { dialogEl.value?.focus(); void reload(props.selectId) })
onBeforeUnmount(() => { if (opener?.isConnected) opener.focus() })
</script>

<template>
  <div class="so-backdrop" @click.self="emit('close')">
    <section ref="dialogEl" tabindex="-1" class="so-modal vs-modal" role="dialog" aria-modal="true" aria-labelledby="vs-title">
      <header>
        <div><p dir="auto">{{ name }}</p><h2 id="vs-title"><bdi>{{ variantLabel(batch) }}</bdi></h2></div>
        <button type="button" class="so-icon-button" :aria-label="t('close')" :title="t('close')" @click="emit('close')"><X :size="18" /></button>
      </header>

      <div class="vs-body">
        <!-- The variant's numbers, always in view. -->
        <div class="vs-summary">
          <span class="vs-photo">
            <img v-if="photo" v-lightbox :title="t('lightboxHint')" :src="photo" :alt="variantLabel(batch)">
            <ImageOff v-else :size="20" />
          </span>
          <dl>
            <div><dt>{{ t('currentQuantity') }}</dt><dd>{{ number(batch.quantity) }}</dd></div>
            <div v-if="mode === 'out'"><dt>{{ t('available') }}</dt><dd>{{ number(available) }}</dd></div>
            <div><dt>{{ t('rowsInStock') }}</dt><dd>{{ number(remaining) }}</dd></div>
            <div><dt>{{ t('price') }}</dt><dd>{{ money(batch.stock_price ?? '0.00', batch.currency) }}</dd></div>
            <div><dt>{{ t('avgPrice') }}</dt><dd>{{ batch.avg_price ? money(batch.avg_price, batch.currency) : '—' }}</dd></div>
          </dl>
        </div>

        <!-- One tab per stock. -->
        <section class="vs-stocks" :aria-label="t('stockRecords')">
          <h3>{{ t('stockRecords') }} <span>({{ number(total) }})</span></h3>
          <p v-if="loading && !rows.length" class="vs-state"><LoaderCircle class="spin" :size="15" />{{ t('loading') }}</p>
          <p v-else-if="failed" class="vs-state so-error" role="alert">{{ t('receiptsLoadFailed') }}</p>
          <div v-else-if="!rows.length" class="vs-state vs-empty">
            <span>{{ t('noOpenStockRows') }}</span>
            <!-- Older stock with no stock rows is withdrawn as a whole. -->
            <button v-if="mode === 'out'" type="button" class="so-withdraw" :disabled="!available" @click="emit('act', null)"><PackageMinus :size="15" />{{ t('withdraw') }}</button>
          </div>
          <template v-else>
            <div ref="tabsEl" class="vs-tabs" role="tablist" :aria-label="t('stockRecords')" :class="{ busy: loading }">
              <button
                v-for="(row, index) in rows" :key="row.id" type="button" role="tab" :data-row="row.id"
                :id="`vs-tab-${row.id}`" :aria-selected="row.id === activeId" :aria-controls="`vs-panel-${row.id}`" :tabindex="row.id === activeId ? 0 : -1"
                :class="['vs-tab', { active: row.id === activeId }]" :title="t('stockTabTitle').replace('{date}', date(row.received_at)).replace('{count}', number(row.remaining_quantity))" @click="activeId = row.id" @keydown="onTabKey($event, index)"
              >
                <strong>#{{ number(index + 1) }}</strong>
                <span>{{ date(row.received_at, 'short') }}</span>
                <b>{{ number(row.remaining_quantity) }}</b>
              </button>
            </div>

            <Transition name="vs-swap" mode="out-in">
              <div v-if="active" :id="`vs-panel-${active.id}`" :key="active.id" class="vs-panel" role="tabpanel" :aria-labelledby="`vs-tab-${active.id}`">
                <dl class="so-facts">
                  <div><dt>{{ t('recordType') }}</dt><dd><small class="si-type" :class="active.receipt_type">{{ t(typeLabel[active.receipt_type]) }}</small></dd></div>
                  <div><dt>{{ t('receivedAt') }}</dt><dd><time :datetime="active.received_at || undefined">{{ date(active.received_at) }}</time></dd></div>
                  <div><dt>{{ t('stockInFrom') }}</dt><dd class="vs-merchant"><bdi>{{ active.merchant_name || '—' }}</bdi><code v-if="active.sku" dir="ltr">{{ active.sku }}</code></dd></div>
                  <div><dt>{{ t('receivedBy') }}</dt><dd dir="ltr" class="vs-start">{{ active.received_by || '—' }}</dd></div>
                  <div><dt>{{ t('stockInQuantity') }}</dt><dd>{{ number(active.quantity) }}</dd></div>
                  <div><dt>{{ t('rowsInStock') }}</dt><dd class="vs-left">{{ number(active.remaining_quantity) }}</dd></div>
                  <div><dt>{{ t('stockInPrice') }}</dt><dd>{{ money(active.unit_price, active.currency) }}</dd></div>
                  <div><dt>{{ t('totalValue') }}</dt><dd>{{ money(active.total, active.currency) }}</dd></div>
                  <div v-if="active.note" class="wide"><dt>{{ t('noteLabel') }}</dt><dd dir="auto">{{ active.note }}</dd></div>
                </dl>
                <div v-if="mode === 'out'" class="vs-actions">
                  <button type="button" class="so-primary" :disabled="!withdrawable(active)" :title="withdrawable(active) ? t('withdrawRow') : t('nothingToWithdraw')" @click="emit('act', active)">
                    <PackageMinus :size="15" />{{ t('withdrawRow') }}
                  </button>
                </div>
              </div>
            </Transition>
          </template>
        </section>

        <!-- The rest of the variant's details, folded. -->
        <FoldSection id="vs-details" v-model:open="showDetails" :title="t('variantDetails')" :summary="batch.merchant_skus?.map(entry => entry.merchant_name).filter(Boolean).join(' · ')">
          <dl class="so-facts">
            <div><dt>{{ t('color') }}</dt><dd class="so-color"><i :style="{ backgroundColor: batch.color_hex }" />{{ batch.color_name }} <code>{{ batch.color_hex }}</code></dd></div>
            <div v-if="batch.style"><dt>{{ t('invStyle') }}</dt><dd><bdi>{{ batch.style }}</bdi></dd></div>
            <div v-if="batch.size"><dt>{{ t('invSize') }}</dt><dd><bdi>{{ batch.size }}</bdi></dd></div>
            <div v-if="mode === 'out'"><dt>{{ t('heldByMerchants') }}</dt><dd>{{ number(Math.max(0, batch.quantity - available)) }}</dd></div>
            <div v-if="mode === 'out'"><dt>{{ t('batchTotalValue') }}</dt><dd>{{ money(batch.batch_total_value ?? '0.00', batch.currency) }}</dd></div>
            <div v-if="merchantFrom"><dt>{{ t('merchantFrom') }}</dt><dd><bdi>{{ merchantFrom }}</bdi></dd></div>
            <div><dt>{{ t('createdAt') }}</dt><dd>{{ date(batch.created_at) }}</dd></div>
            <div class="wide"><dt>{{ t('description') }}</dt><dd class="vs-description" dir="auto">{{ descriptionBoth(batch) || '—' }}</dd></div>
            <div class="wide">
              <dt>{{ t('variantMerchants') }}</dt>
              <dd class="vs-chips">
                <span v-for="entry in batch.merchant_skus || []" :key="entry.sku" class="vs-chip"><bdi>{{ entry.merchant_name || '—' }}</bdi><code dir="ltr">{{ entry.sku }}</code></span>
                <span v-if="!batch.merchant_skus?.length">—</span>
              </dd>
            </div>
            <div v-if="mode === 'out' && batch.merchant_stocks?.length" class="wide">
              <dt>{{ t('merchantInventory') }}</dt>
              <dd class="vs-chips"><span v-for="held in batch.merchant_stocks" :key="held.merchant_id" class="vs-chip">{{ held.merchant_name || '—' }} · {{ number(held.quantity) }}</span></dd>
            </div>
          </dl>
        </FoldSection>
      </div>

      <footer v-if="mode === 'in'" class="vs-footer">
        <button type="button" class="so-primary" @click="emit('act', null)"><PackageOpen :size="15" />{{ t('addStock') }}</button>
      </footer>
    </section>
  </div>
</template>

<style scoped src="../assets/css/stock-browser.css"></style>
<style scoped>
.so-modal.vs-modal:focus { outline: none; }
.so-modal.vs-modal { display: flex; flex-direction: column; width: min(820px, 100%); overflow: hidden; }
.vs-body { display: grid; gap: 16px; padding: 18px 22px 20px; overflow-y: auto; }
.vs-summary { display: flex; align-items: center; gap: 16px; padding: 12px 14px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); }
.vs-photo { display: grid; place-items: center; flex: none; width: 64px; height: 64px; overflow: hidden; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel-3); color: var(--muted-2); }
.vs-photo img { width: 100%; height: 100%; object-fit: cover; }
.vs-summary dl { display: grid; grid-template-columns: repeat(auto-fit, minmax(90px, 1fr)); gap: 8px 16px; flex: 1; margin: 0; }
.vs-summary dt { color: var(--muted-2); font-size: 11.5px; font-weight: 700; }
.vs-summary dd { margin: 2px 0 0; font-size: 15px; font-weight: 750; font-variant-numeric: tabular-nums; }
.vs-stocks { display: grid; gap: 10px; }
.vs-stocks h3 { margin: 0; font-size: 14px; }
.vs-stocks h3 span { color: var(--muted); font-weight: 600; }
.vs-state { display: flex; align-items: center; gap: 8px; margin: 0; padding: 14px; border: 1px dashed var(--line-strong); border-radius: var(--radius-md); color: var(--muted); font-size: 13px; }
.vs-empty { justify-content: space-between; flex-wrap: wrap; }
/* The tabs wrap in rows; a long list scrolls inside its box, so the chosen stock's details stay in view. */
.vs-tabs { display: flex; flex-wrap: wrap; gap: 8px; max-height: 176px; overflow-y: auto; padding: 3px; transition: opacity var(--dur-fast); }
.vs-tabs.busy { opacity: .6; }
.vs-tab {
  display: inline-flex; align-items: center; gap: 8px; height: 38px; padding: 0 12px; border: 1px solid var(--line); border-radius: var(--radius-sm);
  background: var(--panel); color: var(--text); font: inherit; font-size: 12.5px; cursor: pointer; box-shadow: 0 1px 2px rgb(0 0 0 / .06);
  transition: border-color var(--dur-fast), background var(--dur-fast), box-shadow var(--dur-fast);
}
.vs-tab span { color: var(--muted); }
.vs-tab b { display: inline-grid; place-items: center; min-width: 24px; height: 22px; padding: 0 7px; border-radius: 99px; background: var(--panel-2); font-size: 12px; font-variant-numeric: tabular-nums; }
.vs-tab:hover { border-color: var(--line-strong); }
.vs-tab.active { border-color: var(--accent); background: var(--accent-soft); box-shadow: 0 4px 12px color-mix(in srgb, var(--accent) 18%, transparent); }
.vs-tab.active b { background: var(--accent); color: var(--accent-contrast); }
.vs-tab:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.vs-panel { display: grid; gap: 14px; padding: 14px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel); }
.vs-left { font-weight: 750; }
/* A flex gap, not a margin: the code is left-to-right inside Arabic text. */
.vs-merchant { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 8px; }
.vs-merchant code { color: var(--muted); font-size: 12px; }
.vs-start { text-align: start; }
.vs-actions { display: flex; justify-content: flex-end; }
.vs-description { white-space: pre-wrap; font-size: 13.5px; font-weight: 500; line-height: 1.7; }
.vs-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.vs-chip { display: inline-flex; align-items: center; gap: 6px; padding: 2px 9px; border: 1px solid var(--line); border-radius: 99px; background: var(--panel-2); font-size: 12px; }
.vs-chip code { color: var(--muted); font-size: 11px; }
.vs-footer { display: flex; justify-content: flex-end; padding: 12px 22px 18px; border-top: 1px solid var(--line); }
.vs-swap-enter-active, .vs-swap-leave-active { transition: opacity var(--dur-fast), transform var(--dur-fast); }
.vs-swap-enter-from { opacity: 0; transform: translateY(4px); }
.vs-swap-leave-to { opacity: 0; }
@media (max-width: 600px) {
  .vs-body { padding-inline: 16px; }
  .vs-summary { align-items: flex-start; }
  .vs-photo { width: 52px; height: 52px; }
  /* Two facts a row on a phone (the shared stylesheet stacks them one a row). */
  .vs-modal .so-facts { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 14px; }
}
@media (prefers-reduced-motion: reduce) { .vs-swap-enter-active, .vs-swap-leave-active { transition: none; } }
</style>
