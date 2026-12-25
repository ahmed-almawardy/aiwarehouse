<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ChevronLeft, ChevronRight, ImageOff, RefreshCw, ScrollText, Search } from '@lucide/vue'
import AdminShell from '../../components/AdminShell.vue'
import SearchSuggest from '../../components/common/SearchSuggest.vue'
import type { EntityAutocompleteItem } from '../../types/catalog'
import LedgerDetailModal, { type LedgerFact } from '../../components/LedgerDetailModal.vue'
import { useAdminApi, type AdminCurrentUser, type AdminMerchant, type BatchWithdrawal, type BatchWithdrawalsResponse } from '../../composables/useAdminApi'
import { useCurrentUser } from '../../composables/useCurrentUser'
import { useAppPreferences } from '../../composables/useAppPreferences'
import { useAutosave } from '../../composables/useAutosave'
import { variantLabel } from '../../utils/variantLabel'

useSeoMeta({ title: 'Withdrawals · AI Warehouse', description: 'Every product batch withdrawn from inventory to a merchant.' })

const api = useAdminApi()
const currentUser = useCurrentUser() // shared signed-in user (useState): one request per page load
const { t, intlLocale, direction, arrow } = useAppPreferences()
const pageSize = 25

const user = ref<AdminCurrentUser | null>(null)
const data = ref<BatchWithdrawalsResponse | null>(null)
const merchants = ref<AdminMerchant[]>([])
const search = ref('')
const merchantId = ref('')
const page = ref(0)
const loading = ref(true)
const error = ref('')
let searchTimer: ReturnType<typeof setTimeout> | undefined

const canView = computed(() => ['admin', 'dev', 'moderator'].includes(user.value?.role || ''))
const items = computed(() => data.value?.items || [])
const detail = ref<BatchWithdrawal | null>(null) // the row whose info window is open
/** Under the search bar while typing: each product found, once; choosing one searches for it. */
const suggestions = computed<EntityAutocompleteItem[]>(() => [...new Map(items.value.map(item => [item.product_id ?? item.product_name, item])).entries()].map(([id, item]) => ({
  id, label: item.product_name, photo: item.photo_url ? api.apiUrl(item.photo_url) : null, description: [item.color_name, item.product_sku].filter(Boolean).join(' · '),
})))
const totalPages = computed(() => Math.max(1, Math.ceil((data.value?.total || 0) / pageSize)))

const formatNumber = (value: number) => value.toLocaleString(intlLocale.value)
function formatMoney(value: string | number, currency = 'EGP') {
  const amount = Number(value)
  if (!Number.isFinite(amount)) return `${value} ${currency}`
  try { return new Intl.NumberFormat(intlLocale.value, { style: 'currency', currency }).format(amount) } catch { return `${amount.toFixed(2)} ${currency}` }
}
const change = (before: number, after: number) => `${formatNumber(before)} ${arrow.value} ${formatNumber(after)}`
/** Info window facts for one withdrawal. */
function withdrawalFacts(item: BatchWithdrawal): LedgerFact[] {
  return [
    { label: t('withdrawnAt'), value: formatDate(item.created_at) },
    { label: t('withdrawnBy'), value: item.actor_email || '—', dir: 'ltr' },
    { label: t('product'), value: item.product_name },
    { label: t('sku'), value: item.product_sku || '—', dir: 'ltr' },
    { label: t('color'), value: item.color_name || '—', color: item.color_hex },
    ...(item.style ? [{ label: t('invStyle'), value: item.style }] : []), ...(item.size ? [{ label: t('invSize'), value: item.size }] : []),
    { label: t('merchant'), value: item.merchant_name || '—' },
    { label: t('quantity'), value: formatNumber(item.quantity) },
    { label: t('stockInPrice'), value: formatMoney(item.unit_price, item.currency) },
    { label: t('totalValue'), value: formatMoney(item.total, item.currency) },
    { label: t('batchBeforeAfter'), value: change(item.batch_quantity_before, item.batch_quantity_after), dir: direction.value },
    { label: t('productBeforeAfter'), value: change(item.product_quantity_before, item.product_quantity_after), dir: direction.value },
    { label: t('noteLabel'), value: item.note || '—', wide: true },
  ]
}

function formatDate(value?: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat(intlLocale.value, { dateStyle: 'medium', timeStyle: 'short' }).format(date)
}

let request = 0 // a slow answer never replaces the one asked for after it
async function load(quiet = false) {
  const ticket = ++request
  if (!quiet) loading.value = true
  error.value = ''
  try {
    const result = await api.getWithdrawals({ search: search.value.trim(), merchantId: merchantId.value, limit: pageSize, offset: page.value * pageSize })
    if (ticket !== request) return
    data.value = result
  } catch (cause) {
    if (ticket === request) error.value = cause instanceof Error ? cause.message : t('withdrawalsLoadFailed')
  } finally {
    if (ticket === request) loading.value = false
  }
}

// Search and merchant filter survive a page refresh (auto-save); the first load waits for them.
let draftReady = false
const filtersDraft = useAutosave('withdrawals.filters', () => ({ search: search.value, merchantId: merchantId.value }), saved => {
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

const handleProductsChanged = () => { void load(true) }

onMounted(async () => {
  window.addEventListener('aiwarehouse:products-changed', handleProductsChanged)
  try { user.value = await currentUser.load() } catch { user.value = null }
  if (!canView.value) { error.value = t('accessRestricted'); loading.value = false; return }
  // The merchant filter needs the merchant directory (Admin/Dev); other roles simply get no filter.
  void api.getMerchants(true).then(result => { merchants.value = result.items }).catch(() => { merchants.value = [] })
  await filtersDraft.ready
  draftReady = true
  await load()
})
onBeforeUnmount(() => {
  clearTimeout(searchTimer)
  window.removeEventListener('aiwarehouse:products-changed', handleProductsChanged)
})
</script>

<template>
  <AdminShell active="withdrawals" :title="t('withdrawals')" :subtitle="t('withdrawalsSubtitle')">
    <section class="wd-toolbar">
      <SearchSuggest v-slot="{ field }" class="wd-search-list" v-model:query="search" :items="suggestions" :loading="loading" fill>
        <label class="wd-search">
          <Search :size="16" />
          <input v-model="search" v-bind="field" type="search" :placeholder="t('searchWithdrawals')" :aria-label="t('searchWithdrawals')" maxlength="160">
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
        <small>{{ formatNumber(sum.quantity) }} {{ t('withdrawnUnits') }}</small>
      </article>
    </section>

    <section v-if="canView" class="wd-card">
      <div class="wd-head wd-grid" aria-hidden="true">
        <span>{{ t('withdrawnAt') }}</span>
        <span>{{ t('product') }}</span>
        <span>{{ t('color') }}</span>
        <span>{{ t('quantity') }}</span>
        <span>{{ t('totalValue') }}</span>
        <span>{{ t('merchant') }}</span>
        <span>{{ t('batchBeforeAfter') }}</span>
      </div>

      <AppLoader v-if="loading" />
      <div v-else-if="!items.length" class="wd-state"><ScrollText :size="26" /><strong>{{ t('noWithdrawals') }}</strong></div>
      <template v-else>
        <article
          v-for="item in items"
          :key="item.id"
          class="wd-row wd-grid wd-clickable"
          role="button"
          tabindex="0"
          :aria-label="`${t('withdrawalDetails')}: ${item.product_name}`"
          :title="t('rowDetailsHint')"
          @click="detail = item"
          @keydown.enter.self.prevent="detail = item"
          @keydown.space.self.prevent="detail = item"
        >
          <span class="wd-cell wd-date" :data-label="t('withdrawnAt')"><time :datetime="item.created_at || undefined">{{ formatDate(item.created_at) }}</time><small :title="item.actor_email || ''">{{ t('withdrawnBy') }}: {{ item.actor_email || '—' }}</small></span>
          <span class="wd-product">
            <span class="wd-thumb">
              <img v-if="item.photo_url" v-lightbox :title="t('lightboxHint')" :src="api.apiUrl(item.photo_url)" :alt="item.product_name" loading="lazy">
              <ImageOff v-else :size="15" />
            </span>
            <span class="wd-title"><strong dir="auto">{{ item.product_name }}</strong><small v-if="item.product_sku" dir="ltr">{{ item.product_sku }}</small></span>
          </span>
          <span class="wd-cell wd-color" :data-label="t('color')"><i :style="{ backgroundColor: item.color_hex || 'var(--muted-2)' }" /><bdi>{{ variantLabel(item) || '—' }}</bdi></span>
          <span class="wd-cell wd-strong" :data-label="t('quantity')">{{ formatNumber(item.quantity) }}</span>
          <span class="wd-cell wd-money" :data-label="t('totalValue')"><b>{{ formatMoney(item.total, item.currency) }}</b><small>{{ formatNumber(item.quantity) }} × {{ formatMoney(item.unit_price, item.currency) }}</small></span>
          <span class="wd-cell" :data-label="t('merchant')"><span class="wd-chip" dir="auto">{{ item.merchant_name || '—' }}</span></span>
          <span class="wd-cell wd-muted" :data-label="t('batchBeforeAfter')" :title="`${t('productBeforeAfter')}: ${change(item.product_quantity_before, item.product_quantity_after)}`">{{ change(item.batch_quantity_before, item.batch_quantity_after) }}</span>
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
      :title="t('withdrawalDetails')"
      :subtitle="detail.product_name"
      :photo="detail.photo_url ? api.apiUrl(detail.photo_url) : null"
      :alt="detail.product_name"
      :facts="withdrawalFacts(detail)"
      :skus="detail.merchant_skus"
      @close="detail = null"
    />
  </AdminShell>
</template>

<style scoped src="../../assets/css/ledger.css"></style>
