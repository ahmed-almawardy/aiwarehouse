<script setup lang="ts">
import { defineAsyncComponent, computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { canManageMerchants as canManageMerchantsFor, canViewDashboard } from '~/utils/access'
import { useAutosave } from '~/composables/useAutosave'
import {
  ArrowUpRight, Boxes, CalendarDays, CircleCheck,
  Clock3, Package, PackageCheck, PackageX, RefreshCw, ShieldCheck,
  Users, UserRoundCheck
} from '@lucide/vue'
import AdminShell from '../../components/AdminShell.vue'
import { useAppPreferences } from '~/composables/useAppPreferences.ts'
import { useAdminApi, type AdminDashboardStockAnalytics, type AdminDashboardSummary } from '~/composables/useAdminApi.ts'
import { useMerchantsStore } from '~/stores/merchants'
import { useCurrentUser } from '~/composables/useCurrentUser'
import { useAdminNotifications } from '~/composables/useAdminNotifications.ts'
import type HoverBarChartComponent from '../../components/HoverBarChart.vue'
// Loaded on demand: the chart library is only downloaded when a chart is shown.
const HoverBarChart = defineAsyncComponent(() => import('../../components/HoverBarChart.vue')) as unknown as typeof HoverBarChartComponent
import AnimatedNumber from '../../components/AnimatedNumber.vue'
import { vReveal } from '~/utils/reveal.ts'

useSeoMeta({ title: 'Dashboard — AI Warehouse', description: 'Warehouse and user metrics for AI Warehouse administrators.' })
const api = useAdminApi()
const currentUser = useCurrentUser() // shared signed-in user (useState): one request per page load
const realtime = useAdminNotifications()
const { t, intlLocale, locale } = useAppPreferences()
/** Every card follows the dashboard filter (dates, merchant, product). */
const metrics = ref<AdminDashboardSummary | null>(null)
const merchants = useMerchantsStore()
const loading = ref(true)
const refreshing = ref(false)
const error = ref('')
const canManageMerchants = ref(false)
const canViewUsers = ref(false)
const realtimeConnected = ref(false)

// Stock analytics has its own request lifecycle so a chart/API failure never
// hides the existing catalog and user dashboard metrics.
const stockAnalytics = ref<AdminDashboardStockAnalytics | null>(null)
const stockAnalyticsLoading = ref(false)
const stockAnalyticsError = ref('')
const analyticsStartDate = ref('')
const analyticsEndDate = ref('')
const analyticsGroupBy = ref<'day' | 'week' | 'month'>('day')
const analyticsMerchantFilter = ref('')
const analyticsProductFilter = ref('')
const activeProductId = ref('')
const activeMerchantId = ref('')
const selectedPeriod = ref('')

function cairoDateString(value = new Date()): string {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Africa/Cairo', year: 'numeric', month: '2-digit', day: '2-digit'
  }).formatToParts(value)
  const get = (type: string) => parts.find(part => part.type === type)?.value || ''
  return `${get('year')}-${get('month')}-${get('day')}`
}
/** The same day of the previous month (clamped to that month's last day). */
function monthBefore(value: string): string {
  const [year, month, day] = value.split('-').map(Number) as [number, number, number]
  const lastDay = new Date(Date.UTC(year, month - 1, 0)).getUTCDate()
  return new Date(Date.UTC(year, month - 2, Math.min(day, lastDay))).toISOString().slice(0, 10)
}
// Default range: from the previous month until today.
const initialAnalyticsEnd = cairoDateString()
analyticsEndDate.value = initialAnalyticsEnd
analyticsStartDate.value = monthBefore(initialAnalyticsEnd)

// The analytics filters survive a page refresh (auto-save); the first load waits for them.
const isoDate = (value: unknown) => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)
const filtersDraft = useAutosave('dashboard.filters', () => ({
  start: analyticsStartDate.value, end: analyticsEndDate.value, groupBy: analyticsGroupBy.value,
  merchant: analyticsMerchantFilter.value, product: analyticsProductFilter.value,
}), saved => {
  if (isoDate(saved.start) && isoDate(saved.end) && saved.start <= saved.end) {
    analyticsStartDate.value = saved.start
    analyticsEndDate.value = saved.end
  }
  if (['day', 'week', 'month'].includes(saved.groupBy)) analyticsGroupBy.value = saved.groupBy
  analyticsMerchantFilter.value = String(saved.merchant || '')
  analyticsProductFilter.value = String(saved.product || '')
})

const userSegments = computed(() => {
  const users = metrics.value?.users
  if (!users) return []
  return [
    { key: 'admins', label: t('admin'), value: users.admins, tone: 'violet' },
    { key: 'developers', label: t('dev'), value: users.developers, tone: 'blue' },
    { key: 'moderators', label: t('moderator'), value: users.moderators, tone: 'amber' },
    { key: 'normal', label: t('normal'), value: users.normal, tone: 'green' }
  ].map(item => ({ ...item, percent: users.total ? Math.round(item.value / users.total * 100) : 0 }))
})
const loadedAt = ref<Date | null>(null)
const lastUpdated = computed(() => loadedAt.value ? loadedAt.value.toLocaleString(intlLocale.value) : '?')
const inventoryValueGroups = computed(() => metrics.value?.inventory_value_by_currency || [])
const receivedValueGroups = computed(() => metrics.value?.received_value_by_currency || [])
const avgPriceGroups = computed(() => metrics.value?.avg_price_by_currency || [])
function formatMoney(value: string, currency: string) {
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) return `${value} ${currency}`
  return new Intl.NumberFormat(intlLocale.value, { style: 'currency', currency, maximumFractionDigits: 2 }).format(numeric)
}

const productChartRows = computed(() => stockAnalytics.value?.products || [])
const merchantChartRows = computed(() => stockAnalytics.value?.merchants || [])
const merchantFilterOptions = computed(() => {
  const options = new Map(merchants.items.map(item => [String(item.id), item.name]))
  for (const row of stockAnalytics.value?.merchants || []) if (row.merchant_id) options.set(row.merchant_id, row.merchant_name)
  return [...options].map(([merchant_id, merchant_name]) => ({ merchant_id, merchant_name })).sort((a, b) => a.merchant_name.localeCompare(b.merchant_name, locale.value))
})
const productFilterOptions = computed(() => stockAnalytics.value?.products || [])
const rangeLabel = computed(() => {
  const format = (value: string) => new Intl.DateTimeFormat(intlLocale.value, { dateStyle: 'medium' }).format(new Date(`${value}T12:00:00`))
  return analyticsStartDate.value && analyticsEndDate.value ? `${format(analyticsStartDate.value)} – ${format(analyticsEndDate.value)}` : ''
})
const upToEnd = computed(() => t('upToDate').replace('{date}', rangeLabel.value.split(' – ')[1] || ''))
const drilldownRows = computed(() => {
  let rows = stockAnalytics.value?.product_merchants || []
  if (activeProductId.value) rows = rows.filter(row => row.product_id === activeProductId.value)
  if (activeMerchantId.value) {
    const merchantKey = activeMerchantId.value === 'no-merchant' ? null : activeMerchantId.value
    rows = rows.filter(row => row.merchant_id === merchantKey)
  }
  return rows
})
const drilldownTitle = computed(() => {
  if (activeProductId.value) {
    return stockAnalytics.value?.products.find(row => row.product_id === activeProductId.value)?.product_name || t('batchDrilldown')
  }
  if (activeMerchantId.value) {
    const merchant = stockAnalytics.value?.merchants.find(row => (row.merchant_id || 'no-merchant') === activeMerchantId.value)
    return merchant ? (merchant.merchant_id ? merchant.merchant_name : t('noMerchant')) : t('batchDrilldown')
  }
  return t('allPeriods')
})
// Chart series colours follow the active theme (see theme.css --chart-*).
const receivedSoldSeries = computed(() => [
  { key: 'received', label: t('received'), color: 'var(--chart-1)' },
  { key: 'sold', label: t('sold'), color: 'var(--chart-2)' }
])
const timelineRows = computed(() => stockAnalytics.value?.timeline || [])
const timelineTickEvery = computed(() => Math.max(1, Math.ceil(timelineRows.value.length / 6)))
const productBarRows = computed(() => productChartRows.value.map(row => ({ ...row, key: row.product_id })))
const merchantBarRows = computed(() => merchantChartRows.value.map(row => ({ ...row, key: row.merchant_id || 'no-merchant' })))
const rankChartHeight = (count: number) => Math.max(150, count * 62 + 34)
const roleColors: Record<string, string> = { violet: 'var(--chart-4)', blue: 'var(--chart-3)', amber: 'var(--chart-1)', green: 'var(--chart-2)' }
const roleDonutCategories = computed(() => Object.fromEntries(userSegments.value.map(s => [s.key, { name: s.label, color: roleColors[s.tone] }])))
function pickPeriod(row: { period: string }) { selectedPeriod.value = selectedPeriod.value === row.period ? '' : row.period }
const formatCount = (value: number) => Math.round(value).toLocaleString(intlLocale.value)
function formatAnalyticsNumber(value: number): string {
  return new Intl.NumberFormat(intlLocale.value, { maximumFractionDigits: 0 }).format(value)
}
function formatAnalyticsPeriod(value: string): string {
  const date = new Date(`${value}T12:00:00`)
  if (Number.isNaN(date.getTime())) return value
  const options: Intl.DateTimeFormatOptions = analyticsGroupBy.value === 'month'
    ? { month: 'short', year: '2-digit' }
    : { month: 'short', day: 'numeric' }
  return new Intl.DateTimeFormat(intlLocale.value, options).format(date)
}
function setAnalyticsPreset(preset: 'week' | 'month' | 'year') {
  const today = cairoDateString()
  const date = new Date(`${today}T00:00:00Z`)
  if (preset === 'week') {
    const day = date.getUTCDay() || 7
    date.setUTCDate(date.getUTCDate() - day + 1)
    analyticsStartDate.value = date.toISOString().slice(0, 10)
    analyticsGroupBy.value = 'day'
  } else if (preset === 'month') {
    analyticsStartDate.value = `${today.slice(0, 7)}-01`
    analyticsGroupBy.value = 'day'
  } else {
    analyticsStartDate.value = `${today.slice(0, 4)}-01-01`
    analyticsGroupBy.value = 'month'
  }
  analyticsEndDate.value = today
  void loadDashboard()
}
function setLastMonthToToday() {
  analyticsEndDate.value = cairoDateString()
  analyticsStartDate.value = monthBefore(analyticsEndDate.value)
  void loadDashboard()
}
/** Apply the filter to every card and chart. */
function loadDashboard() {
  return Promise.all([loadMetrics(true), loadStockAnalytics()])
}
async function loadStockAnalytics() {
  if (!analyticsStartDate.value || !analyticsEndDate.value) return
  stockAnalyticsLoading.value = true
  stockAnalyticsError.value = ''
  try {
    stockAnalytics.value = await api.getDashboardStockAnalytics({
      startDate: analyticsStartDate.value,
      endDate: analyticsEndDate.value,
      groupBy: analyticsGroupBy.value,
      merchantId: analyticsMerchantFilter.value || null,
      productId: analyticsProductFilter.value || null
    })
    selectedPeriod.value = ''
    activeProductId.value = ''
    activeMerchantId.value = ''
  } catch (cause) {
    stockAnalyticsError.value = cause instanceof Error ? cause.message : t('analyticsError')
    stockAnalytics.value = null
  } finally {
    stockAnalyticsLoading.value = false
  }
}
function selectProductDrilldown(productId: string) {
  activeProductId.value = productId
  activeMerchantId.value = ''
}
function selectMerchantDrilldown(merchantId: string | null) {
  activeMerchantId.value = merchantId || 'no-merchant'
  activeProductId.value = ''
}
function clearAnalyticsDrilldown() {
  activeProductId.value = ''
  activeMerchantId.value = ''
}
function exportAnalyticsCsv() {
  const rows = drilldownRows.value.length ? drilldownRows.value : (stockAnalytics.value?.product_merchants || [])
  if (!rows.length) return
  const csvRows = [['Product', 'Merchant', 'Batch ID', 'Color', 'Batch created at', 'Received', 'Sold']]
  for (const group of rows) {
    for (const batch of group.batches) {
      csvRows.push([
        group.product_name,
        group.merchant_name,
        batch.product_prop_id,
        batch.color_name || '',
        batch.batch_created_at || '',
        String(batch.received),
        String(batch.sold)
      ])
    }
  }
  const csv = csvRows.map(row => row.map(value => `"${String(value).replaceAll('"', '""')}"`).join(',')).join('\r\n')
  const url = URL.createObjectURL(new Blob([`\uFEFF${csv}`], { type: 'text/csv;charset=utf-8' }))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `aiwarehouse-stock-analytics-${analyticsStartDate.value}-${analyticsEndDate.value}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}
const refreshDashboard = loadDashboard

async function loadMetrics(isRefresh = false) {
  if (!analyticsStartDate.value || !analyticsEndDate.value || analyticsStartDate.value > analyticsEndDate.value) return
  if (isRefresh) refreshing.value = true
  else loading.value = true
  error.value = ''
  try {
    await realtime.start()
    loadedAt.value = new Date()
    metrics.value = await api.getDashboardSummary({
      startDate: analyticsStartDate.value, endDate: analyticsEndDate.value,
      merchantId: analyticsMerchantFilter.value || null, productId: analyticsProductFilter.value || null,
    })
  } catch (cause) { error.value = cause instanceof Error ? cause.message : t('analyticsError') }
  finally { loading.value = false; refreshing.value = false }
}

// A live catalogue change (pushed snapshot) reloads the cards for the current filter.
let snapshotTimer: ReturnType<typeof setTimeout> | undefined
function handleDashboardSnapshot() {
  clearTimeout(snapshotTimer)
  snapshotTimer = setTimeout(() => { if (!refreshing.value) void loadMetrics(true) }, 800)
}
function handleRealtimeStatus(event: Event) {
  const detail = (event as CustomEvent<{ connected?: boolean }>).detail
  realtimeConnected.value = Boolean(detail?.connected)
}

onMounted(async () => {
  window.addEventListener('aiwarehouse:dashboard-snapshot', handleDashboardSnapshot)
  window.addEventListener('aiwarehouse:realtime-status', handleRealtimeStatus)
  const user = await currentUser.load().catch(() => null)
  canManageMerchants.value = canManageMerchantsFor(user?.role)
  canViewUsers.value = canManageMerchants.value
  // A role without the dashboard sees AdminShell's "read-only" card: load nothing it would be refused.
  if (!canViewDashboard(user?.role)) return
  void merchants.load()
  void filtersDraft.ready.then(() => Promise.all([loadMetrics(), loadStockAnalytics()]))
})
onBeforeUnmount(() => {
  clearTimeout(snapshotTimer)
  window.removeEventListener('aiwarehouse:dashboard-snapshot', handleDashboardSnapshot)
  window.removeEventListener('aiwarehouse:realtime-status', handleRealtimeStatus)
})
</script>

<template>
  <AdminShell active="dashboard" :title="t('dashboard')" :subtitle="t('dashboardSubtitle')">
    <template #default>
      <div class="dashboard-toolbar">
        <div class="dashboard-date"><CalendarDays :size="15" /> {{ rangeLabel }}</div>
        <div class="dashboard-toolbar-actions">
<!--          <NuxtLink v-if="canManageMerchants" to="/admin/merchants" class="dashboard-merchants-link">{{ t('merchants') }} <ArrowUpRight :size="14" class="rtl-flip" /></NuxtLink>-->
<!--          <span class="dashboard-live-status" :class="{ connected: realtimeConnected }"><i />{{ realtimeConnected ? t('live') : t('reconnecting') }}</span>-->
<!--          <NuxtLink v-if="canViewUsers" to="/admin/users" class="dashboard-merchants-link"><Users :size="14" />{{ t('users') }} <ArrowUpRight :size="14" class="rtl-flip" /></NuxtLink>-->
          <button class="dashboard-refresh" :disabled="loading || refreshing || stockAnalyticsLoading" @click="refreshDashboard"><RefreshCw :size="15" :class="{ 'spin-refresh': refreshing || stockAnalyticsLoading }" />{{ t('refresh') }}</button>
        </div>
      </div>

      <section class="dashboard-filter" :aria-label="t('dashboardFilterTitle')">
        <div class="dashboard-filter-heading"><strong><CalendarDays :size="15" /> {{ t('dashboardFilterTitle') }}</strong><span>{{ t('dashboardFilterHint') }}</span></div>
      <div class="analytics-filter-panel">
        <div class="analytics-presets">
          <button type="button" @click="setLastMonthToToday">{{ t('lastMonthToToday') }}</button>
          <button type="button" @click="setAnalyticsPreset('week')">{{ t('thisWeek') }}</button>
          <button type="button" @click="setAnalyticsPreset('month')">{{ t('thisMonth') }}</button>
          <button type="button" @click="setAnalyticsPreset('year')">{{ t('thisYear') }}</button>
        </div>
        <label class="analytics-field">
          <span>{{ t('fromDate') }}</span>
          <input v-model="analyticsStartDate" type="date" lang="en-US" :max="analyticsEndDate || undefined">
        </label>
        <label class="analytics-field">
          <span>{{ t('toDate') }}</span>
          <input v-model="analyticsEndDate" type="date" lang="en-US" :min="analyticsStartDate || undefined">
        </label>
        <label class="analytics-field analytics-field-compact">
          <span>{{ t('granularity') }}</span>
          <select v-model="analyticsGroupBy">
            <option value="day">{{ t('daily') }}</option>
            <option value="week">{{ t('weekly') }}</option>
            <option value="month">{{ t('monthly') }}</option>
          </select>
        </label>
        <label class="analytics-field">
          <span>{{ t('filterMerchant') }}</span>
          <select v-model="analyticsMerchantFilter">
            <option value="">{{ t('allMerchants') }}</option>
            <option v-for="merchant in merchantFilterOptions" :key="merchant.merchant_id || 'no-merchant'" :value="merchant.merchant_id || ''">{{ merchant.merchant_name }}</option>
          </select>
        </label>
        <label class="analytics-field">
          <span>{{ t('filterProduct') }}</span>
          <select v-model="analyticsProductFilter">
            <option value="">{{ t('allProducts') }}</option>
            <option v-for="product in productFilterOptions" :key="product.product_id" :value="product.product_id">{{ product.product_name }}</option>
          </select>
        </label>
        <button class="analytics-apply" type="button" :disabled="stockAnalyticsLoading || refreshing || !analyticsStartDate || !analyticsEndDate || analyticsStartDate > analyticsEndDate" @click="loadDashboard">
          {{ stockAnalyticsLoading || refreshing ? t('analyticsLoading') : t('applyFilters') }}
        </button>
      </div>
      </section>

      <div v-if="error" class="dashboard-error" role="alert"><ShieldCheck :size="17" /><span>{{ error }}</span><button @click="loadDashboard">{{ t('retry') }}</button></div>
      <div v-else-if="loading" class="dashboard-grid skeleton-grid" aria-label="Loading dashboard">
        <div v-for="i in 4" :key="i" class="metric-skeleton" />
      </div>

      <template v-else-if="metrics">
        <div class="dashboard-section-heading"><div><h2>{{ t('variantOverview') }}</h2><p>{{ rangeLabel }}</p></div><span class="section-count"><Boxes :size="14" /> {{ metrics.variants.total.toLocaleString(intlLocale) }} {{ t('totalVariantsCount') }}</span></div>
        <section class="dashboard-grid" aria-label="Variant metrics">
          <article class="metric-card metric-new"><div class="metric-card-top"><span class="metric-icon"><Package :size="19" /></span><span class="metric-period"><ArrowUpRight :size="13" class="rtl-flip" /> {{ t('addedInPeriod') }}</span></div><p class="metric-label">{{ t('newVariants') }}</p><strong class="metric-value"><AnimatedNumber :value="metrics.variants.new_in_period" :format="formatCount" /></strong><p class="metric-footnote">{{ rangeLabel }}</p><div class="metric-accent" /></article>
          <article class="metric-card metric-stock"><div class="metric-card-top"><span class="metric-icon"><PackageCheck :size="19" /></span><span class="metric-trend good"><CircleCheck :size="13" /> {{ t('available') }}</span></div><p class="metric-label">{{ t('variantsInStock') }}</p><strong class="metric-value"><AnimatedNumber :value="metrics.variants.in_stock" :format="formatCount" /></strong><p class="metric-footnote">{{ t('quantityPositive') }} · {{ upToEnd }}</p><div class="metric-accent" /></article>
          <article class="metric-card metric-sold"><div class="metric-card-top"><span class="metric-icon"><PackageX :size="19" /></span><span class="metric-trend danger">{{ t('needRestock') }}</span></div><p class="metric-label">{{ t('variantsSoldOut') }}</p><strong class="metric-value"><AnimatedNumber :value="metrics.variants.sold_out" :format="formatCount" /></strong><p class="metric-footnote">{{ t('quantityZero') }} · {{ upToEnd }}</p><div class="metric-accent" /></article>
          <article class="metric-card metric-total"><div class="metric-card-top"><span class="metric-icon"><Boxes :size="19" /></span><span class="metric-period">{{ t('variants') }}</span></div><p class="metric-label">{{ t('totalVariants') }}</p><strong class="metric-value"><AnimatedNumber :value="metrics.variants.total" :format="formatCount" /></strong><p class="metric-footnote">{{ t('allRecords') }} · {{ upToEnd }}</p><div class="metric-accent" /></article>
        </section>

        <section class="inventory-value-overview" :aria-label="t('inventoryValueTitle')">
          <div class="inventory-value-heading"><div><h2>{{ t('inventoryValueTitle') }}</h2><p>{{ t('inventoryCurrencyNote') }}</p></div><span class="inventory-value-icon"><Boxes :size="18" /></span></div>
          <div class="inventory-value-columns">
            <div v-for="column in [{ key: 'received', title: t('receivedValueTitle'), hint: `${rangeLabel} · ${t('receivedValueHint')}`, groups: receivedValueGroups }, { key: 'avg-price', title: t('avgPrice'), hint: `${rangeLabel} · ${t('avgPriceHint')}`, groups: avgPriceGroups }, { key: 'on-hand', title: t('onHandNow'), hint: t('onHandNowHint'), groups: inventoryValueGroups }]" :key="column.key" class="inventory-value-column" :data-value="column.key">
              <p><strong>{{ column.title }}</strong><small>{{ column.hint }}</small></p>
              <div class="inventory-value-groups">
                <div v-for="group in column.groups" :key="group.currency" class="inventory-value-item"><small>{{ group.currency }}</small><strong><AnimatedNumber :value="Number(group.amount) || 0" :format="value => formatMoney(String(value), group.currency)" :duration="1100" /></strong></div>
                <span v-if="!column.groups.length" class="inventory-value-none">{{ t('noValueInPeriod') }}</span>
              </div>
            </div>
          </div>
        </section>

        <section class="stock-analytics-section" v-reveal aria-labelledby="stock-analytics-title">
          <div class="stock-analytics-heading">
            <div>
              <h2 id="stock-analytics-title">{{ t('stockAnalyticsTitle') }}</h2>
              <p>{{ t('stockAnalyticsHint') }}</p>
              <p class="analytics-data-note">{{ t('sourceMerchantNote') }}</p>
            </div>
            <button class="analytics-export" type="button" :disabled="!stockAnalytics?.product_merchants.length" @click="exportAnalyticsCsv">
              <ArrowUpRight :size="14" class="rtl-flip" /> {{ t('exportCsv') }}
            </button>
          </div>


          <div v-if="stockAnalyticsError" class="analytics-error" role="alert">
            <ShieldCheck :size="16" /> <span>{{ stockAnalyticsError }}</span>
            <button type="button" @click="loadStockAnalytics">{{ t('retry') }}</button>
          </div>

          <div v-else-if="stockAnalyticsLoading && !stockAnalytics" class="analytics-loading">{{ t('analyticsLoading') }}</div>

          <template v-else-if="stockAnalytics">
            <div class="analytics-kpis">
              <div class="analytics-kpi analytics-kpi-received"><span>{{ t('received') }}</span><strong><AnimatedNumber :value="stockAnalytics.totals.received" :format="formatAnalyticsNumber" /></strong><small>{{ analyticsStartDate }} — {{ analyticsEndDate }}</small></div>
              <div class="analytics-kpi analytics-kpi-sold"><span>{{ t('sold') }}</span><strong><AnimatedNumber :value="stockAnalytics.totals.sold" :format="formatAnalyticsNumber" /></strong><small>{{ analyticsStartDate }} — {{ analyticsEndDate }}</small></div>
              <div class="analytics-kpi analytics-kpi-products"><span>{{ t('productsCount') }}</span><strong><AnimatedNumber :value="stockAnalytics.products.length" :format="formatAnalyticsNumber" /></strong><small>{{ t('batchesCount') }}: {{ formatAnalyticsNumber(stockAnalytics.product_merchants.reduce((sum, row) => sum + row.batches.length, 0)) }}</small></div>
            </div>

            <div class="analytics-chart-grid">
              <article class="analytics-card analytics-timeline-card">
                <div class="analytics-card-heading">
                  <div><h3>{{ t('receivedVsSoldTitle') }}</h3><p>{{ t('receivedVsSoldHint') }}</p></div>
                  <span v-if="selectedPeriod" class="analytics-selected-period">{{ t('selectedPeriod') }}: {{ formatAnalyticsPeriod(selectedPeriod) }}</span>
                </div>
                <div class="analytics-legend"><span><i class="legend-received" />{{ t('received') }}</span><span><i class="legend-sold" />{{ t('sold') }}</span></div>
                <div v-if="stockAnalytics.timeline.length" class="analytics-svg-wrap">
                  <HoverBarChart
                    :rows="timelineRows" index="period" :series="receivedSoldSeries" :height="300"
                    :title="row => formatAnalyticsPeriod(row.period)"
                    :tick-label="row => (timelineRows.indexOf(row) % timelineTickEvery === 0 ? formatAnalyticsPeriod(row.period) : '')"
                    :format-value="formatAnalyticsNumber" :aria-label="t('receivedVsSoldTitle')" @pick="pickPeriod"
                  />
                </div>
                <div v-else class="analytics-empty">{{ t('noAnalyticsData') }}</div>
              </article>

<!--              <article class="analytics-card analytics-card-scroll-y">-->
<!--                <div class="analytics-card-heading"><div><h3>{{ t('productsByMerchantTitle') }}</h3><p>{{ t('productsByMerchantHint') }}</p></div></div>-->
<!--                <div class="analytics-legend"><span><i class="legend-received" />{{ t('received') }}</span><span><i class="legend-sold" />{{ t('sold') }}</span></div>-->
<!--                <div v-if="productChartRows.length" class="analytics-rank-chart">-->
<!--                  <HoverBarChart-->
<!--                    horizontal :rows="productBarRows" index="key" :series="receivedSoldSeries" :height="rankChartHeight(productBarRows.length)"-->
<!--                    :title="row => row.product_name" :format-value="formatAnalyticsNumber" :aria-label="t('productsByMerchantTitle')"-->
<!--                    @pick="row => selectProductDrilldown(row.product_id)"-->
<!--                  />-->
<!--                  <p v-if="activeProductId" class="analytics-chart-active">{{ productBarRows.find(row => row.product_id === activeProductId)?.product_name }}</p>-->
<!--                </div>-->
<!--                <div v-else class="analytics-empty">{{ t('noAnalyticsData') }}</div>-->
<!--              </article>-->

              <article class="analytics-card">
                <div class="analytics-card-heading"><div><h3>{{ t('merchantBatchesTitle') }}</h3><p>{{ t('merchantBatchesHint') }}</p></div></div>
                <div class="analytics-legend"><span><i class="legend-received" />{{ t('received') }}</span><span><i class="legend-sold" />{{ t('sold') }}</span></div>
                <div v-if="merchantChartRows.length" class="analytics-rank-chart">
                  <HoverBarChart
                    horizontal :rows="merchantBarRows" index="key" :series="receivedSoldSeries" :height="rankChartHeight(merchantBarRows.length)"
                    :title="row => (row.merchant_id ? row.merchant_name : t('noMerchant'))" :format-value="formatAnalyticsNumber" :aria-label="t('merchantBatchesTitle')"
                    @pick="row => selectMerchantDrilldown(row.merchant_id)"
                  />
                  <p v-if="activeMerchantId" class="analytics-chart-active">{{ merchantBarRows.find(row => row.key === activeMerchantId)?.merchant_name || t('noMerchant') }}</p>
                </div>
                <div v-else class="analytics-empty">{{ t('noAnalyticsData') }}</div>
              </article>
            </div>

            <article class="analytics-card analytics-detail-card  analytics-detail-table-card" v-reveal>
              <div class="analytics-card-heading">
                <div><h3>{{ t('batchDrilldown') }}</h3><p>{{ drilldownTitle }}</p></div>
                <button v-if="activeProductId || activeMerchantId" type="button" class="analytics-clear-selection" @click="clearAnalyticsDrilldown">{{ t('clearSelection') }}</button>
              </div>
              <div v-if="drilldownRows.length" class="analytics-table-wrap">
                <table class="analytics-table">
                  <thead><tr><th>{{ t('productName') }}</th><th>{{ t('merchantName') }}</th><th>{{ t('batch') }}</th><th>{{ t('received') }}</th><th>{{ t('sold') }}</th></tr></thead>
                  <tbody>
                    <template v-for="group in drilldownRows" :key="`${group.product_id}-${group.merchant_id || 'no-merchant'}`">
                      <tr v-for="batch in group.batches" :key="batch.product_prop_id">
                        <td> <span class="product-name-truncate"> {{ group.product_name }} </span></td>
                        <td>{{ group.merchant_id ? group.merchant_name : t('noMerchant') }}</td>
                        <td><span class="analytics-batch-color" :style="batch.color_hex ? { backgroundColor: batch.color_hex } : undefined" /><span>{{ batch.color_name || t('batch') }}</span><small>{{ batch.product_prop_id.slice(0, 8) }}</small></td>
                        <td class="analytics-number received-number">{{ formatAnalyticsNumber(batch.received) }}</td>
                        <td class="analytics-number sold-number">{{ formatAnalyticsNumber(batch.sold) }}</td>
                      </tr>
                    </template>
                  </tbody>
                </table>
              </div>
              <div v-else class="analytics-empty">{{ t('noAnalyticsData') }}</div>
            </article>
          </template>
        </section>

        <template v-if="canViewUsers && metrics.users">
        <div class="dashboard-section-heading users-heading" v-reveal><div><h2>{{ t('userAccounts') }}</h2><p>{{ t('accountDistribution') }}</p></div><span class="section-count"><Users :size="14" /> {{ metrics.users.total.toLocaleString(intlLocale) }} {{ t('totalUsers') }}</span></div>
        <section class="users-overview" v-reveal>
          <div class="users-total-panel"><div class="users-total-icon"><Users :size="19" /></div><p>{{ t('registeredUsers') }}</p><strong><AnimatedNumber :value="metrics.users.total" :format="formatCount" /></strong><span><UserRoundCheck :size="13" /> {{ upToEnd }}</span><span>{{ t('newUsersInPeriod').replace('{count}', formatCount(metrics.users.new_in_period)) }}</span></div>
          <div class="users-breakdown">
            <div class="users-breakdown-title"><strong>{{ t('roleDistribution') }}</strong><span>{{ t('basedOnUsers') }}</span></div>
            <div class="role-donut" role="img" :aria-label="userSegments.map(s => `${s.label}: ${s.value}`).join(', ')">
              <LazyDonutChart :data="userSegments" name-key="key" value-key="value" :categories="roleDonutCategories" :colors="userSegments.map(s => roleColors[s.tone] || 'var(--chart-1)')" :height="210" :arc-width="26" :pad-angle="0.03" :radius="6" hide-legend :aria-label="t('roleDistribution')" :tooltip-title-formatter="(row: any) => row.label">
                <div class="role-donut-center"><strong><AnimatedNumber :value="metrics.users.total" :format="formatCount" /></strong><small>{{ t('totalUsers') }}</small></div>
              </LazyDonutChart>
            </div>
            <div class="role-list"><div v-for="segment in userSegments" :key="segment.key" class="role-item"><span :class="['role-dot', `role-bar-${segment.tone}`]" :style="{ background: roleColors[segment.tone] }" /><span class="role-name">{{ segment.label }}</span><strong>{{ segment.value.toLocaleString(intlLocale) }}</strong><small>{{ segment.percent }}%</small></div></div>
          </div>
        </section>
        </template>
        <div class="dashboard-footer" v-reveal><span><Clock3 :size="13" /> {{ t('lastUpdatedLabel') }} {{ lastUpdated }}</span><NuxtLink to="/admin/products">{{ t('exploreCatalog') }} <ArrowUpRight :size="14" class="rtl-flip" /></NuxtLink></div>
      </template>
    </template>
  </AdminShell>
</template>

<style scoped>
.dashboard-toolbar{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;margin-bottom:28px;gap:14px}.dashboard-live-status{display:inline-flex;align-items:center;gap:7px;color:var(--warning);font-size:12px;font-weight:750;white-space:nowrap}.dashboard-live-status i{width:7px;height:7px;border-radius:50%;background:color-mix(in srgb, var(--warning) 60%, var(--panel))}.dashboard-live-status.connected{color:var(--success)}.dashboard-live-status.connected i{background:var(--success);box-shadow:0 0 0 3px color-mix(in srgb, color-mix(in srgb, var(--success) 100%, transparent) 13%, transparent)}.dashboard-toolbar-actions{display:flex;flex-wrap:wrap;align-items:center;gap:9px}.dashboard-merchants-link{height:36px;display:inline-flex;align-items:center;gap:7px;padding:0 12px;border:1px solid var(--accent-border);border-radius:9px;background:var(--panel);color:var(--accent-text);text-decoration:none;font-size:13px;font-weight:750;white-space:nowrap}.dashboard-merchants-link:hover{border-color:var(--accent-border);background:var(--panel-2)}.dashboard-date{display:flex;align-items:center;gap:8px;color:var(--muted);font-size:13px;white-space:nowrap}.dashboard-refresh{display:flex;align-items:center;gap:8px;border:1px solid var(--line);border-radius:9px;background:var(--panel);color:var(--muted);padding:9px 12px;font-size:13px;font-weight:700;white-space:nowrap;cursor:pointer}.dashboard-refresh:hover{border-color:var(--accent-border);color:var(--accent-text)}.dashboard-refresh:disabled{opacity:.6;cursor:wait}.spin-refresh{animation:refresh-spin .9s linear infinite}@keyframes refresh-spin{to{transform:rotate(360deg)}}.dashboard-error{display:flex;align-items:center;gap:10px;padding:13px 15px;border:1px solid color-mix(in srgb, var(--danger) 30%, var(--panel));background:var(--panel);border-radius:12px;color:var(--danger);font-size:13px}.dashboard-error button{margin-inline-start:auto;border:0;background:transparent;color:var(--accent-text);font-weight:750;cursor:pointer}.dashboard-section-heading{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;margin:0 0 15px}.dashboard-section-heading h2{font-size:16px;letter-spacing:-.25px;margin:0;color:var(--text)}.dashboard-section-heading p{margin:5px 0 0;color:var(--muted-2);font-size:13px}.section-count{display:flex;align-items:center;gap:6px;color:var(--muted);font-size:12px;font-weight:700}.dashboard-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}.metric-card{position:relative;overflow:hidden;background:var(--panel);border:1px solid var(--line);border-radius:15px;padding:17px 17px 19px;min-height:162px;box-shadow:0 5px 20px #172b4b06}.metric-card-top{display:flex;justify-content:space-between;align-items:center}.metric-icon{width:37px;height:37px;border-radius:12px;display:grid;place-items:center}.metric-new .metric-icon{background:var(--accent-soft);color:var(--accent-text)}.metric-stock .metric-icon{background:var(--panel-3);color:var(--success)}.metric-sold .metric-icon{background:var(--danger-soft);color:var(--danger)}.metric-total .metric-icon{background:var(--accent-soft);color:var(--accent-text)}.metric-period,.metric-trend{font-size:11px;font-weight:750;color:var(--muted-2);display:flex;align-items:center;gap:3px}.metric-trend.good{color:var(--success)}.metric-trend.danger{color:var(--danger)}.metric-label{margin:17px 0 3px;color:var(--muted);font-size:13px;font-weight:650}.metric-value{font-size:29px;line-height:1.1;color:var(--text);letter-spacing:-1px;font-weight:800}.metric-footnote{margin:7px 0 0;color:var(--muted-2);font-size:12px}.metric-accent{position:absolute;height:3px;inset-inline:0;bottom:0;background:color-mix(in srgb, var(--accent) 52%, var(--panel));opacity:.75}.metric-stock .metric-accent{background:var(--success)}.metric-sold .metric-accent{background:color-mix(in srgb, var(--danger) 43%, var(--panel))}.metric-total .metric-accent{background:color-mix(in srgb, var(--accent) 47%, var(--panel))}.users-heading{margin-top:34px}.users-overview{border:1px solid var(--line);border-radius:15px;background:var(--panel);display:grid;grid-template-columns:240px minmax(0,1fr);box-shadow:0 5px 20px #172b4b06;overflow:hidden}.users-total-panel{padding:22px;border-inline-end:1px solid var(--line);background:linear-gradient(150deg,var(--panel),var(--panel))}.users-total-icon{height:37px;width:37px;border-radius:12px;background:var(--accent-soft);color:var(--accent-text);display:grid;place-items:center}.users-total-panel p{font-size:13px;color:var(--muted);margin:16px 0 4px}.users-total-panel strong{font-size:32px;letter-spacing:-1px;color:var(--text)}.users-total-panel span{display:flex;align-items:center;gap:5px;color:var(--muted-2);font-size:12px;margin-top:6px}.users-breakdown{padding:22px 25px}.users-breakdown-title{display:flex;justify-content:space-between;align-items:center;gap:12px}.users-breakdown-title strong{font-size:13px;color:var(--text)}.users-breakdown-title span{font-size:12px;color:var(--muted-2)}

.role-bar span{min-width:0;border-radius:10px}

.role-list{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}  .role-item{display:grid;grid-template-columns:9px minmax(0,1fr) auto;align-items:center;column-gap:7px;row-gap:6px}  .role-dot{height:7px;width:7px;border-radius:50%}  .role-name{font-size:12px;color:var(--muted);white-space:nowrap}  .role-item strong{font-size:13px;color:var(--text)}  .role-item small{grid-column:2 / 4;color:var(--muted-2);font-size:11px}  .dashboard-footer{display:flex;justify-content:space-between;gap:15px;align-items:center;color:var(--muted-2);font-size:12px;margin-top:20px}  .dashboard-footer span,.dashboard-footer a{display:flex;align-items:center;gap:6px}  .dashboard-footer a{color:var(--accent-text);text-decoration:none;font-weight:750}  .metric-skeleton{height:162px;background:linear-gradient(90deg,var(--panel-3),var(--panel-2),var(--panel-3));background-size:200% 100%;border-radius:15px;animation:skeleton 1.4s infinite}  @keyframes skeleton{to{background-position:-200% 0}}
.inventory-value-overview{margin-top:18px;padding:17px 19px;background:var(--panel);border:1px solid var(--line);border-radius:14px;box-shadow:0 5px 20px #172b4b06}.inventory-value-heading{display:flex;align-items:center;justify-content:space-between;gap:12px}.inventory-value-heading h2{font-size:14px;color:var(--text);margin:0}.inventory-value-heading p{font-size:12px;color:var(--muted);margin:5px 0 0}.inventory-value-icon{width:34px;height:34px;border-radius:10px;background:var(--panel-3);color:var(--success);display:grid;place-items:center}.inventory-value-groups{display:flex;flex-wrap:wrap;gap:10px;margin-top:10px}.inventory-value-columns{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:18px;margin-top:13px}.inventory-value-column p{display:grid;gap:3px;margin:0;font-size:13px;color:var(--text)}.inventory-value-column p small{color:var(--muted-2);font-size:11.5px}.inventory-value-none{color:var(--muted-2);font-size:13px;padding:10px 0}.inventory-value-column[data-value="received"] .inventory-value-item strong{color:var(--accent-text)}.dashboard-filter{margin:0 0 24px;padding:14px 16px 16px;border:1px solid var(--line);border-radius:14px;background:var(--panel);box-shadow:0 5px 20px #172b4b06}.dashboard-filter-heading{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 12px;margin-bottom:12px}.dashboard-filter-heading strong{display:inline-flex;align-items:center;gap:7px;font-size:14px;color:var(--text)}.dashboard-filter-heading span{color:var(--muted-2);font-size:12.5px}@media (max-width:760px){.inventory-value-columns{grid-template-columns:1fr}}.inventory-value-item{display:grid;gap:4px;min-width:150px;padding:10px 12px;border:1px solid var(--line);background:var(--panel-2);border-radius:9px}.inventory-value-item small{font-size:11px;color:var(--muted);font-weight:750}.inventory-value-item strong{font-size:16px;color:var(--success);letter-spacing:-.3px}

.stock-analytics-section{margin-top:34px}.stock-analytics-heading{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;margin-bottom:16px}.stock-analytics-heading h2{margin:0;color:var(--text);font-size:17px;letter-spacing:-.3px}.stock-analytics-heading>div>p{margin:5px 0 0;color:var(--muted);font-size:13px}.stock-analytics-heading .analytics-data-note{max-width:900px;margin-top:8px;color:var(--muted-2);font-size:12px;line-height:1.6}.analytics-export,.analytics-apply,.analytics-clear-selection{display:inline-flex;align-items:center;justify-content:center;gap:7px;min-height:35px;padding:0 12px;border:1px solid var(--accent-border);border-radius:9px;background:var(--panel);color:var(--accent-text);font-size:12px;font-weight:750;cursor:pointer;white-space:nowrap}.analytics-export:hover,.analytics-clear-selection:hover{background:var(--panel-2);border-color:var(--accent-border)}.analytics-export:disabled{opacity:.45;cursor:not-allowed}.analytics-filter-panel{display:flex;align-items:flex-end;flex-wrap:wrap;gap:11px;padding:13px 14px;margin-bottom:14px;border:1px solid var(--line);border-radius:13px;background:var(--panel);box-shadow:0 4px 16px #172b4b05}.analytics-presets{display:flex;flex-wrap:wrap;gap:5px;padding-bottom:1px}.analytics-presets button{min-height:33px;padding:4px 9px;line-height:1.25;border:1px solid var(--line);border-radius:8px;background:var(--panel-2);color:var(--muted);font-size:12px;font-weight:700;cursor:pointer}.analytics-presets button:hover{border-color:var(--accent-border);color:var(--accent-text);background:var(--panel-2)}.analytics-field{display:grid;gap:5px;min-width:130px}.analytics-field>span{color:var(--muted);font-size:11px;font-weight:750}.analytics-field input,.analytics-field select{width:100%;height:34px;padding:0 9px;border:1px solid var(--line);border-radius:8px;background:var(--panel);color:var(--muted);font:inherit;font-size:12px;outline:none}.analytics-field input:focus,.analytics-field select:focus{border-color:var(--accent);box-shadow:0 0 0 3px color-mix(in srgb, color-mix(in srgb, var(--accent) 100%, transparent) 9%, transparent)}.analytics-field-compact{min-width:104px}.analytics-apply{height:34px;border-color:var(--accent);background:color-mix(in srgb, var(--accent) 51%, var(--panel));color:var(--accent-contrast)}.analytics-apply:hover{background:color-mix(in srgb, var(--accent) 59%, var(--panel))}.analytics-apply:disabled{opacity:.55;cursor:wait}.analytics-error,.analytics-loading{display:flex;align-items:center;gap:9px;padding:13px 15px;margin-bottom:14px;border-radius:11px;font-size:13px}.analytics-error{border:1px solid color-mix(in srgb, var(--danger) 30%, var(--panel));background:var(--panel);color:var(--danger)}.analytics-error button{margin-inline-start:auto;border:0;background:transparent;color:var(--accent-text);font-weight:750;cursor:pointer}.analytics-loading{border:1px solid var(--line);background:var(--panel);color:var(--muted)}.analytics-kpis{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:11px;margin:0 0 13px}.analytics-kpi{display:grid;gap:5px;padding:14px 16px;border:1px solid var(--line);border-radius:12px;background:var(--panel);box-shadow:0 4px 16px #172b4b05}.analytics-kpi>span{font-size:12px;color:var(--muted);font-weight:700}.analytics-kpi strong{font-size:26px;line-height:1.05;letter-spacing:-.8px;color:var(--text)}.analytics-kpi small{font-size:11px;color:var(--muted-2)}.analytics-kpi-received strong{color:var(--accent-text)}.analytics-kpi-sold strong{color:var(--success)}.analytics-kpi-products strong{color:var(--accent-text)}.analytics-chart-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:13px}.analytics-card{min-width:0;padding:17px;border:1px solid var(--line);border-radius:14px;background:var(--panel);box-shadow:0 5px 20px #172b4b06}.analytics-timeline-card{grid-column:1/-1}.analytics-card-heading{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:14px}.analytics-card-heading h3{margin:0;color:var(--text);font-size:13px;font-weight:800}.analytics-card-heading p{margin:5px 0 0;color:var(--muted-2);font-size:11px;line-height:1.5}.analytics-selected-period{padding:6px 9px;border-radius:8px;background:var(--panel-2);color:var(--accent-text);font-size:11px;font-weight:750;white-space:nowrap}.analytics-legend{display:flex;gap:15px;align-items:center;margin:0 0 4px 42px}.analytics-legend span{display:flex;align-items:center;gap:6px;color:var(--muted);font-size:11px}.analytics-legend i{width:8px;height:8px;border-radius:3px}.legend-received{background:var(--chart-1)}.legend-sold{background:var(--chart-2)}.analytics-svg-wrap{width:100%;overflow-x:auto}

.analytics-timeline-bar:hover rect{opacity:1;filter:brightness(.93)}  .analytics-timeline-bar.is-selected rect{stroke:var(--muted-2);stroke-width:1.3}

.analytics-rank-title strong{min-width:0;overflow:hidden;color:var(--text);font-size:12px;text-overflow:ellipsis;white-space:nowrap}  .analytics-rank-title small{flex-shrink:0;color:var(--muted-2);font-size:11px}

.analytics-series-line>small{color:var(--muted);font-size:11px}  .analytics-series-line>b{color:var(--muted);font-size:11px;text-align:end;font-variant-numeric:tabular-nums}

.analytics-track i{display:block;height:100%;border-radius:10px}
.analytics-detail-table-card {
  height: 500px;
  overflow-y: auto;
  margin-bottom: 15px;
}

.product-name-truncate{
  display: inline-block;
  width:300px !important;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.analytics-empty{display:grid;min-height:90px;place-items:center;color:var(--muted-2);font-size:12px;text-align:center}  .analytics-detail-card{margin-top:13px}  .analytics-table-wrap{max-width:100%;overflow:auto}  .analytics-table{width:100%;border-collapse:collapse;min-width:650px}  .analytics-table th{padding:10px 11px;background:var(--panel-2);color:var(--muted-2);font-size:11px;font-weight:800;text-align:start;white-space:nowrap}  .analytics-table td{padding:10px 11px;border-bottom:1px solid var(--line);color:var(--muted);font-size:12px;white-space:nowrap}  .analytics-table td strong{display:block;color:var(--text);font-size:12px}.analytics-table td small{display:block;margin-top:3px;color:var(--muted-2);font-size:11px}  .analytics-table td:nth-child(3){display:table-cell}  .analytics-table td:nth-child(3)>span:not(.analytics-batch-color){vertical-align:middle}  .analytics-batch-color{display:inline-block;width:9px;height:9px;margin-inline-end:6px;border:1px solid var(--line-strong);border-radius:50%;vertical-align:middle}  .analytics-number{font-variant-numeric:tabular-nums;font-weight:800}  .received-number{color:var(--accent-text)!important}  .sold-number{color:var(--success)!important}
@media(max-width:1080px){.analytics-filter-panel{align-items:flex-end}.analytics-presets{order:0}.analytics-chart-grid{grid-template-columns:1fr}.analytics-timeline-card{grid-column:auto}}
@media(max-width:680px){.stock-analytics-heading{align-items:flex-start;flex-direction:column}.analytics-filter-panel{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));align-items:end}.analytics-presets{grid-column:1/-1}.analytics-field{min-width:0}.analytics-apply{width:100%}.analytics-kpis{grid-template-columns:1fr 1fr}.analytics-kpi-products{grid-column:1/-1}.analytics-card{padding:13px}.analytics-card-heading{flex-direction:column}.analytics-selected-period{white-space:normal}

  .analytics-table{min-width:600px}}

@media(max-width:1080px){.dashboard-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.users-overview{grid-template-columns:190px minmax(0,1fr)}}@media(max-width:680px){.dashboard-toolbar{align-items:flex-start;flex-direction:column}.dashboard-toolbar-actions{width:100%;flex-wrap:wrap}.dashboard-section-heading{align-items:flex-start;flex-direction:column}.dashboard-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.metric-card{padding:13px;min-height:150px}.metric-value{font-size:25px}.metric-period,.metric-trend{font-size:11px}.users-overview{grid-template-columns:1fr}.users-total-panel{border-inline-end:0;border-bottom:1px solid var(--line);padding:17px}.users-total-panel p{margin-top:10px}.users-total-panel strong{font-size:28px}.users-breakdown{padding:17px}.role-list{grid-template-columns:repeat(2,minmax(0,1fr));row-gap:13px}.users-breakdown-title{align-items:flex-start;flex-direction:column;gap:4px}.dashboard-footer{align-items:flex-start;flex-direction:column}}

/* The filter panel sits inside the Dashboard filter card: no second card (beats the theme's card rule). */
html[data-theme] .dashboard-filter .analytics-filter-panel,.dashboard-filter .analytics-filter-panel{margin:0;padding:0;border:0;background:transparent;box-shadow:none}
</style>
