<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ChevronLeft, ChevronRight, ImageOff, LoaderCircle, RefreshCw, ScrollText, Search } from '@lucide/vue'
import AdminShell from '../../components/AdminShell.vue'
import { useAdminApi, type AdminCurrentUser, type AdminMerchant, type BatchWithdrawalsResponse } from '../../composables/useAdminApi'
import { useAppPreferences } from '../../composables/useAppPreferences'

useSeoMeta({ title: 'Withdrawals · CatalogAI', description: 'Every product batch withdrawn from inventory to a merchant.' })

const api = useAdminApi()
const { t, intlLocale } = useAppPreferences()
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
const totalPages = computed(() => Math.max(1, Math.ceil((data.value?.total || 0) / pageSize)))

const formatNumber = (value: number) => value.toLocaleString(intlLocale.value)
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

async function load(quiet = false) {
  if (!quiet) loading.value = true
  error.value = ''
  try {
    data.value = await api.getWithdrawals({ search: search.value.trim(), merchantId: merchantId.value, limit: pageSize, offset: page.value * pageSize })
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('withdrawalsLoadFailed')
  } finally {
    loading.value = false
  }
}

watch(search, () => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => { page.value = 0; void load() }, 300)
})
watch(merchantId, () => { page.value = 0; void load() })

function goToPage(next: number) {
  if (next < 0 || next >= totalPages.value || next === page.value) return
  page.value = next
  void load()
}

const handleProductsChanged = () => { void load(true) }

onMounted(async () => {
  window.addEventListener('catalogai:products-changed', handleProductsChanged)
  try { user.value = await api.getMe() } catch { user.value = null }
  if (!canView.value) { error.value = t('accessRestricted'); loading.value = false; return }
  // The merchant filter needs the merchant directory (Admin/Dev); other roles simply get no filter.
  void api.getMerchants(true).then(result => { merchants.value = result.items }).catch(() => { merchants.value = [] })
  await load()
})
onBeforeUnmount(() => {
  clearTimeout(searchTimer)
  window.removeEventListener('catalogai:products-changed', handleProductsChanged)
})
</script>

<template>
  <AdminShell active="withdrawals" :title="t('withdrawals')" :subtitle="t('withdrawalsSubtitle')">
    <section class="wd-toolbar">
      <label class="wd-search">
        <Search :size="16" />
        <input v-model="search" type="search" :placeholder="t('searchWithdrawals')" :aria-label="t('searchWithdrawals')" maxlength="160">
      </label>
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

      <div v-if="loading" class="wd-state"><LoaderCircle class="spin" :size="20" />{{ t('loading') }}</div>
      <div v-else-if="!items.length" class="wd-state"><ScrollText :size="26" /><strong>{{ t('noWithdrawals') }}</strong></div>
      <template v-else>
        <article v-for="item in items" :key="item.id" class="wd-row wd-grid">
          <span class="wd-cell wd-date" :data-label="t('withdrawnAt')"><time :datetime="item.created_at || undefined">{{ formatDate(item.created_at) }}</time><small :title="item.actor_email || ''">{{ t('withdrawnBy') }}: {{ item.actor_email || '—' }}</small></span>
          <span class="wd-product">
            <span class="wd-thumb">
              <img v-if="item.photo_url" :src="api.apiUrl(item.photo_url)" :alt="item.product_name" loading="lazy">
              <ImageOff v-else :size="15" />
            </span>
            <span class="wd-title"><strong dir="auto">{{ item.product_name }}</strong><small>{{ item.product_sku || '—' }}<template v-if="item.note"> · {{ item.note }}</template></small></span>
          </span>
          <span class="wd-cell wd-color" :data-label="t('color')"><i :style="{ backgroundColor: item.color_hex || '#808080' }" /><bdi>{{ item.color_name || '—' }}</bdi></span>
          <span class="wd-cell wd-strong" :data-label="t('quantity')">{{ formatNumber(item.quantity) }}</span>
          <span class="wd-cell wd-money" :data-label="t('totalValue')"><b>{{ formatMoney(item.total, item.currency) }}</b><small>{{ formatNumber(item.quantity) }} × {{ formatMoney(item.unit_price, item.currency) }}</small></span>
          <span class="wd-cell" :data-label="t('merchant')"><span class="wd-chip">{{ item.merchant_name || '—' }}</span></span>
          <span class="wd-cell wd-muted" :data-label="t('batchBeforeAfter')" :title="`${t('productBeforeAfter')}: ${item.product_quantity_before} → ${item.product_quantity_after}`">{{ formatNumber(item.batch_quantity_before) }} → {{ formatNumber(item.batch_quantity_after) }}</span>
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
  </AdminShell>
</template>

<style scoped>
.wd-toolbar { display: flex; gap: 10px; align-items: center; margin-bottom: 16px; }
.wd-search { flex: 1; display: flex; align-items: center; gap: 9px; height: 42px; padding-inline: 14px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--input-bg); color: var(--muted); }
.wd-search input { flex: 1; min-width: 0; height: 100%; border: 0; outline: 0; background: transparent; color: var(--text); font: inherit; box-shadow: none !important; }
.wd-search:focus-within { border-color: var(--accent); box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 16%, transparent); }
.wd-select { height: 42px; min-width: 180px; padding-inline: 12px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--input-bg); color: var(--text); font: inherit; }
.wd-icon-button { display: inline-grid; place-items: center; width: 38px; height: 38px; flex: none; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel); color: var(--muted); cursor: pointer; }
.wd-icon-button:hover:not(:disabled) { color: var(--text); border-color: var(--line-strong); }
.wd-icon-button:disabled { opacity: .45; cursor: not-allowed; }
.wd-error { margin: 0 0 14px; padding: 10px 14px; border-radius: var(--radius-sm); font-size: 13.5px; color: var(--danger); background: var(--danger-soft); border: 1px solid color-mix(in srgb, var(--danger) 30%, transparent); }

.wd-totals { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 12px; margin-bottom: 16px; }
.wd-totals article { display: grid; gap: 3px; padding: 14px 16px; border: 1px solid var(--line); border-radius: var(--radius-lg); background: linear-gradient(180deg, var(--card-highlight), transparent 60%), var(--panel); box-shadow: var(--shadow-sm); }
.wd-totals span { font-size: 11.5px; font-weight: 700; letter-spacing: .06em; color: var(--accent-text); }
.wd-totals strong { font-size: 21px; letter-spacing: -.02em; font-variant-numeric: tabular-nums; }
.wd-totals small { color: var(--muted); font-size: 12.5px; }

.wd-card { border: 1px solid var(--line); border-radius: var(--radius-lg); background: var(--panel); box-shadow: var(--shadow-sm); overflow: hidden; }
.wd-grid { display: grid; grid-template-columns: minmax(150px, 1.1fr) minmax(0, 2.2fr) minmax(0, 1.2fr) 64px minmax(0, 1.5fr) minmax(0, 1.2fr) 96px; gap: 14px; align-items: center; }
.wd-head { padding: 11px 18px; font-size: 11.5px; font-weight: 700; letter-spacing: .05em; text-transform: uppercase; color: var(--muted-2); border-bottom: 1px solid var(--line); background: var(--panel-2); }
html[dir="rtl"] .wd-head { text-transform: none; font-size: 12.5px; }
.wd-state { display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 46px 16px; color: var(--muted); }
.wd-row { padding: 11px 18px; border-bottom: 1px solid var(--line); transition: background-color var(--dur-fast) var(--ease-out); }
.wd-row:last-of-type { border-bottom: 0; }
.wd-row:hover { background: color-mix(in srgb, var(--accent) 5%, transparent); }
.wd-product { display: flex; align-items: center; gap: 10px; min-width: 0; }
.wd-thumb { width: 40px; height: 40px; flex: none; display: grid; place-items: center; overflow: hidden; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--panel-3); color: var(--muted-2); }
.wd-thumb img { width: 100%; height: 100%; object-fit: cover; }
.wd-title { display: grid; gap: 2px; min-width: 0; }
.wd-title strong, .wd-title small, .wd-cell { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.wd-title strong { font-weight: 650; font-size: 13.5px; }
.wd-title small, .wd-muted { color: var(--muted); font-size: 12.5px; }
.wd-cell { min-width: 0; font-size: 13.5px; font-variant-numeric: tabular-nums; }
.wd-date, .wd-money { display: grid; gap: 2px; }
.wd-date time { font-size: 12.5px; color: var(--text); }
.wd-date small, .wd-money small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--muted); font-size: 12px; }
.wd-money b { font-weight: 700; }
.wd-strong { font-weight: 700; }
.wd-color { display: inline-flex; align-items: center; gap: 8px; white-space: normal; line-height: 1.35; }
.wd-color i { width: 13px; height: 13px; flex: none; border-radius: 50%; border: 1px solid color-mix(in srgb, var(--text) 18%, transparent); }
.wd-chip { display: inline-block; max-width: 100%; overflow: hidden; text-overflow: ellipsis; padding: 3px 10px; border-radius: 99px; background: var(--accent-soft); color: var(--accent-text); border: 1px solid var(--accent-border); font-size: 12.5px; font-weight: 650; }
.wd-pager { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 12px 18px; border-top: 1px solid var(--line); color: var(--muted); font-size: 13px; }
.wd-pager div { display: flex; gap: 8px; }
html[dir="rtl"] .flip-rtl { transform: scaleX(-1); }
.spin { animation: wd-spin 1s linear infinite; }
@keyframes wd-spin { to { transform: rotate(360deg); } }

@media (max-width: 1100px) {
  .wd-head { display: none; }
  .wd-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px 14px; }
  .wd-product { grid-column: 1 / -1; order: -1; }
  .wd-cell[data-label]::before { content: attr(data-label) ' · '; color: var(--muted-2); font-size: 12px; font-weight: 500; }
}
@media (max-width: 620px) {
  .wd-toolbar { flex-wrap: wrap; }
  .wd-select { flex: 1; }
  .wd-grid { grid-template-columns: 1fr; }
}
</style>
