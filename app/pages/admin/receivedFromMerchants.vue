<script setup lang="ts">
/**
 * Received from merchants: every stock-in, newest first. A variant's opening stock (Add inventory), stock added on
 * Stock In (with the merchant it came from and the unit price paid), and quantity corrections made while editing a
 * variant. Product, colour and merchant names are shown as they are now. Same layout as Withdrawals (ledger.css).
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ChevronLeft, ChevronRight, ImageOff, PackageOpen, RefreshCw, Search } from '@lucide/vue'
import AdminShell from '../../components/AdminShell.vue'
import SearchSuggest from '../../components/common/SearchSuggest.vue'
import type { EntityAutocompleteItem } from '../../types/catalog'
import LedgerDetailModal, { type LedgerFact } from '../../components/LedgerDetailModal.vue'
import { useAdminApi, type AdminMerchant, type MerchantReceipt, type MerchantReceiptsResponse } from '../../composables/useAdminApi'
import { descriptionBoth, descriptionFor } from '../../utils/descriptions'
import { variantLabel } from '../../utils/variantLabel'
import { useAppPreferences } from '../../composables/useAppPreferences'
import { useAutosave } from '../../composables/useAutosave'
import { useCurrentUser } from '../../composables/useCurrentUser'
import { canViewDashboard } from '../../utils/access'

useSeoMeta({ title: 'Received from merchants — AI Warehouse', description: 'Every stock-in received from merchants.' })

const api = useAdminApi()
const currentUser = useCurrentUser()
const { t, intlLocale, locale, direction, arrow } = useAppPreferences()
const pageSize = 25

const data = ref<MerchantReceiptsResponse | null>(null)
const merchants = ref<AdminMerchant[]>([])
const search = ref('')
const merchantId = ref('')
const page = ref(0)
const loading = ref(true)
const error = ref('')
let searchTimer: ReturnType<typeof setTimeout> | undefined
const detail = ref<MerchantReceipt | null>(null) // the row whose info window is open

const canView = computed(() => canViewDashboard(currentUser.role.value))
const items = computed(() => data.value?.items || [])
/** Under the search bar while typing: each product found, once; choosing one searches for it. */
const suggestions = computed<EntityAutocompleteItem[]>(() => [...new Map(items.value.map(item => [item.product_id ?? item.product_name, item])).entries()].map(([id, item]) => ({
  id, label: item.product_name, photo: item.photo_url ? api.apiUrl(item.photo_url) : null, description: [item.color_name, item.sku].filter(Boolean).join(' · '),
})))
const totalPages = computed(() => Math.max(1, Math.ceil((data.value?.total || 0) / pageSize)))

const formatNumber = (value: number) => value.toLocaleString(intlLocale.value)
const typeLabel = { initial: 'receiptInitial', stock_in: 'receiptStockIn', adjustment: 'receiptAdjustment' } as const
const signed = (value: number) => (value > 0 ? '+' : '') + formatNumber(value)
const change = (before: number, after: number) => `${formatNumber(before)} ${arrow.value} ${formatNumber(after)}`
function formatMoney(value: string | number, currency = 'EGP') {
  const amount = Number(value)
  if (!Number.isFinite(amount)) return `${value} ${currency}`
  try { return new Intl.NumberFormat(intlLocale.value, { style: 'currency', currency }).format(amount) } catch { return `${amount.toFixed(2)} ${currency}` }
}
function formatDate(value?: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat(intlLocale.value, { dateStyle: 'medium', timeStyle: 'short' }).format(date)
}

/** Info window facts for one stock-in. */
function receiptFacts(item: MerchantReceipt): LedgerFact[] {
  return [
    { label: t('recordType'), value: t(typeLabel[item.receipt_type]) },
    { label: t('receivedAt'), value: formatDate(item.received_at) },
    { label: t('product'), value: [item.product_name, item.brand].filter(Boolean).join(' · ') },
    { label: t('color'), value: item.color_name || '—', color: item.color_hex },
    ...(item.style ? [{ label: t('invStyle'), value: item.style }] : []), ...(item.size ? [{ label: t('invSize'), value: item.size }] : []),
    { label: t('merchant'), value: item.merchant_name || '—' },
    { label: t('sku'), value: item.sku || '—', dir: 'ltr' },
    { label: t('quantity'), value: signed(item.quantity) },
    { label: t('stockInPrice'), value: formatMoney(item.unit_price, item.currency) },
    { label: t('totalValue'), value: formatMoney(item.total, item.currency) },
    { label: t('variantNow'), value: change(item.variant_quantity_before, item.variant_quantity_after), dir: direction.value },
    { label: t('receivedBy'), value: item.received_by || '—', dir: 'ltr' },
    { label: t('description'), value: descriptionBoth(item) || '—', wide: true },
    { label: t('noteLabel'), value: item.note || '—', wide: true },
  ]
}

let request = 0 // a slow answer never replaces the one asked for after it
async function load(quiet = false) {
  const ticket = ++request
  if (!quiet) loading.value = true
  error.value = ''
  try {
    const result = await api.getReceipts({ search: search.value.trim(), merchantId: merchantId.value, limit: pageSize, offset: page.value * pageSize })
    if (ticket !== request) return
    data.value = result
  } catch (cause) {
    if (ticket === request) error.value = cause instanceof Error ? cause.message : t('receiptsLoadFailed')
  } finally {
    if (ticket === request) loading.value = false
  }
}

// Search and merchant filter survive a page refresh (auto-save); the first load waits for them.
let draftReady = false
const filtersDraft = useAutosave('receipts.filters', () => ({ search: search.value, merchantId: merchantId.value }), saved => {
  search.value = typeof saved.search === 'string' ? saved.search : ''
  merchantId.value = typeof saved.merchantId === 'string' ? saved.merchantId : ''
})

watch(search, () => {
  if (!draftReady) return
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => { page.value = 0; void load() }, 300)
})
watch(merchantId, () => { if (draftReady) { page.value = 0; void load() } })

function goToPage(next: number) {
  if (next < 0 || next >= totalPages.value || next === page.value) return
  page.value = next
  void load()
}

// Variants and merchants edited anywhere (Add inventory, chat, another tab) refresh the list.
const reloadQuietly = () => { void load(true) }

onMounted(async () => {
  window.addEventListener('aiwarehouse:products-changed', reloadQuietly)
  window.addEventListener('aiwarehouse:merchants-changed', reloadQuietly)
  try { await currentUser.load() } catch { /* AdminShell shows the sign-in state */ }
  if (!canView.value) { error.value = t('accessRestricted'); loading.value = false; return }
  void api.getMerchants(true).then(result => { merchants.value = result.items }).catch(() => { merchants.value = [] })
  await filtersDraft.ready
  draftReady = true
  await load()
})
onBeforeUnmount(() => {
  clearTimeout(searchTimer)
  window.removeEventListener('aiwarehouse:products-changed', reloadQuietly)
  window.removeEventListener('aiwarehouse:merchants-changed', reloadQuietly)
})
</script>

<template>
  <AdminShell active="received" :title="t('receivedFromMerchants')" :subtitle="t('receivedSubtitle')">
    <section class="wd-toolbar">
      <SearchSuggest v-slot="{ field }" class="wd-search-list" v-model:query="search" :items="suggestions" :loading="loading" fill>
        <label class="wd-search">
          <Search :size="16" />
          <input v-model="search" v-bind="field" type="search" :placeholder="t('searchReceipts')" :aria-label="t('searchReceipts')" maxlength="160">
        </label>
      </SearchSuggest>
      <select v-if="merchants.length" v-model="merchantId" class="wd-select" :aria-label="t('merchant')">
        <option value="">{{ t('allMerchants') }}</option>
        <option v-for="merchant in merchants" :key="merchant.id" :value="merchant.id">{{ merchant.name }}</option>
      </select>
      <button type="button" class="wd-icon-button" :title="t('refresh')" :aria-label="t('refresh')" @click="load()"><RefreshCw :size="16" /></button>
    </section>

    <p v-if="error" class="wd-error" role="alert">{{ error }}</p>

    <section v-if="canView && data?.totals.length" class="wd-totals">
      <article v-for="sum in data.totals" :key="sum.currency">
        <span>{{ sum.currency }}</span>
        <strong>{{ formatMoney(sum.amount, sum.currency) }}</strong>
        <small>{{ formatNumber(sum.receipts) }} {{ t('receivedStockIns') }} · {{ formatNumber(sum.quantity) }} {{ t('units') }}</small>
      </article>
    </section>

    <section v-if="canView" class="wd-card">
      <div class="wd-head wd-grid" aria-hidden="true">
        <span>{{ t('receivedAt') }}</span>
        <span>{{ t('product') }}</span>
        <span>{{ t('invVariant') }}</span>
        <span>{{ t('invSku') }}</span>
        <span>{{ t('quantity') }}</span>
        <span>{{ t('totalValue') }}</span>
        <span>{{ t('merchant') }}</span>
        <span>{{ t('variantNow') }}</span>
      </div>

      <AppLoader v-if="loading" />
      <div v-else-if="!items.length" class="wd-state"><PackageOpen :size="26" /><strong>{{ t('noReceipts') }}</strong></div>
      <template v-else>
        <article
          v-for="item in items"
          :key="item.id"
          class="wd-row wd-grid wd-clickable"
          role="button"
          tabindex="0"
          :aria-label="`${t('receiptDetails')}: ${item.product_name}`"
          :title="t('rowDetailsHint')"
          @click="detail = item"
          @keydown.enter.self.prevent="detail = item"
          @keydown.space.self.prevent="detail = item"
        >
          <span class="wd-cell wd-date" :data-label="t('receivedAt')">
            <time :datetime="item.received_at || undefined">{{ formatDate(item.received_at) }}</time>
            <small :title="item.received_by || ''">{{ t('receivedBy') }}: {{ item.received_by || '—' }}</small>
          </span>
          <span class="wd-product">
            <span class="wd-thumb">
              <img v-if="item.photo_url" v-lightbox :title="t('lightboxHint')" :src="api.apiUrl(item.photo_url)" :alt="item.product_name" loading="lazy">
              <ImageOff v-else :size="15" />
            </span>
            <span class="wd-title"><strong dir="auto">{{ item.product_name }}</strong><small v-if="item.brand" dir="auto">{{ item.brand }}</small></span>
          </span>
          <span class="wd-cell wd-color" :data-label="t('invVariant')">
            <i :style="{ backgroundColor: item.color_hex || 'var(--muted-2)' }" />
            <span class="wd-title"><bdi>{{ variantLabel(item) || '—' }}</bdi><small v-if="descriptionFor(item, locale)" class="wd-desc" dir="auto">{{ descriptionFor(item, locale) }}</small></span>
          </span>
          <span class="wd-cell" :data-label="t('invSku')"><code dir="ltr">{{ item.sku || '—' }}</code></span>
          <span class="wd-cell wd-qty" :data-label="t('quantity')">
            <b class="wd-strong" :class="{ negative: item.quantity < 0 }" dir="ltr">{{ signed(item.quantity) }}</b>
            <small class="wd-type" :class="item.receipt_type">{{ t(typeLabel[item.receipt_type]) }}</small>
          </span>
          <span class="wd-cell wd-money" :data-label="t('totalValue')">
            <b>{{ formatMoney(item.total, item.currency) }}</b>
            <small>{{ formatNumber(item.quantity) }} × {{ formatMoney(item.unit_price, item.currency) }}</small>
          </span>
          <span class="wd-cell wd-merchant" :data-label="t('merchant')">
            <span class="wd-chip" dir="auto">{{ item.merchant_name || '—' }}</span>
            <small v-if="item.note" class="wd-muted" :title="item.note" dir="auto">{{ item.note }}</small>
          </span>
          <span class="wd-cell wd-muted" :data-label="t('variantNow')">{{ change(item.variant_quantity_before, item.variant_quantity_after) }}</span>
        </article>
      </template>

      <footer v-if="!loading && items.length" class="wd-pager">
        <span>{{ t('showing') }} {{ formatNumber(page * pageSize + 1) }}–{{ formatNumber(page * pageSize + items.length) }} {{ t('of') }} {{ formatNumber(data?.total || 0) }}</span>
        <div>
          <button type="button" class="wd-icon-button" :disabled="page === 0" :aria-label="t('previousPage')" @click="goToPage(page - 1)"><ChevronLeft class="flip-rtl" :size="16" /></button>
          <button type="button" class="wd-icon-button" :disabled="page + 1 >= totalPages" :aria-label="t('nextPage')" @click="goToPage(page + 1)"><ChevronRight class="flip-rtl" :size="16" /></button>
        </div>
      </footer>
    </section>
    <LedgerDetailModal
      v-if="detail"
      :title="t('receiptDetails')"
      :subtitle="detail.product_name"
      :photo="detail.photo_url ? api.apiUrl(detail.photo_url) : null"
      :alt="detail.product_name"
      :facts="receiptFacts(detail)"
      :skus="detail.merchant_skus"
      @close="detail = null"
    />
  </AdminShell>
</template>

<style scoped src="../../assets/css/ledger.css"></style>

<style scoped>
.wd-grid { grid-template-columns: minmax(120px, .9fr) minmax(0, 1.6fr) minmax(0, 1.2fr) minmax(0, 1.1fr) minmax(88px, .7fr) minmax(0, 1.3fr) minmax(120px, 1.1fr) minmax(90px, .7fr); }
.wd-cell code { font-size: 12.5px; font-weight: 700; }
.wd-merchant { display: grid; gap: 4px; justify-items: start; white-space: normal; }
.wd-merchant small { max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 11.5px; }
.wd-qty { display: grid; gap: 3px; justify-items: start; }
.wd-qty .negative { color: var(--danger); }
.wd-type { padding: 1px 7px; border-radius: 99px; font-size: 11px; font-weight: 650; border: 1px solid var(--line); color: var(--muted); }
.wd-type.stock_in { color: var(--success); background: var(--success-soft); border-color: color-mix(in srgb, var(--success) 30%, transparent); }
.wd-type.adjustment { color: var(--accent-text); background: var(--accent-soft); border-color: var(--accent-border); }

@media (max-width: 1100px) {
  .wd-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 620px) {
  .wd-grid { grid-template-columns: 1fr; }
}
</style>
