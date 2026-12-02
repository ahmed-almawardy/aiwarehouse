<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  ArrowUpRight, Boxes, CalendarDays, CircleCheck,
  Clock3, Package, PackageCheck, PackageX, RefreshCw, ShieldCheck,
  Users, UserRoundCheck
} from '@lucide/vue'
import AdminShell from '../../components/AdminShell.vue'
import { useAppPreferences } from '../../composables/useAppPreferences'
import { useAdminApi, type AdminDashboardStockAnalytics } from '../../composables/useAdminApi'
import { useAdminNotifications } from '../../composables/useAdminNotifications'

useSeoMeta({ title: 'Dashboard — CatalogAI', description: 'Catalog and user metrics for CatalogAI administrators.' })
const api = useAdminApi()
const realtime = useAdminNotifications()
type DashboardSnapshot = Awaited<ReturnType<typeof realtime.getDashboardSnapshot>>
const { t, intlLocale } = useAppPreferences()
const metrics = ref<DashboardSnapshot | null>(null)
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
function shiftIsoDate(value: string, days: number): string {
  const date = new Date(`${value}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + days)
  return date.toISOString().slice(0, 10)
}
const initialAnalyticsEnd = cairoDateString()
analyticsEndDate.value = initialAnalyticsEnd
analyticsStartDate.value = shiftIsoDate(initialAnalyticsEnd, -29)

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
const lastUpdated = computed(() => metrics.value?.generated_at ? new Date(metrics.value.generated_at).toLocaleString(intlLocale.value) : '?')
const inventoryValueGroups = computed(() => metrics.value?.inventory_value_by_currency || [])
function formatMoney(value: string, currency: string) {
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) return `${value} ${currency}`
  return new Intl.NumberFormat(intlLocale.value, { style: 'currency', currency, maximumFractionDigits: 2 }).format(numeric)
}

const productChartRows = computed(() => stockAnalytics.value?.products || [])
const merchantChartRows = computed(() => stockAnalytics.value?.merchants || [])
const productChartMax = computed(() => Math.max(1, ...productChartRows.value.map(row => Math.max(row.received, row.sold))))
const merchantChartMax = computed(() => Math.max(1, ...merchantChartRows.value.map(row => Math.max(row.received, row.sold))))
const merchantFilterOptions = computed(() => (stockAnalytics.value?.merchants || []).filter(row => row.merchant_id !== null))
const productFilterOptions = computed(() => stockAnalytics.value?.products || [])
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
const timelineChart = computed(() => {
  const rows = stockAnalytics.value?.timeline || []
  const width = 900
  const height = 258
  const left = 42
  const top = 14
  const plotWidth = 836
  const plotHeight = 184
  const maxValue = Math.max(1, ...rows.map(row => Math.max(row.received, row.sold)))
  const step = plotWidth / Math.max(rows.length, 1)
  const barWidth = Math.max(2, Math.min(18, (step - 5) / 2))
  const labelEvery = Math.max(1, Math.ceil(rows.length / 8))
  return {
    viewBox: `0 0 ${width} ${height}`,
    gridlines: [0, 1, 2, 3, 4].map(index => ({
      y: top + (plotHeight / 4) * index,
      value: Math.round(maxValue * (4 - index) / 4)
    })),
    bars: rows.map((row, index) => {
      const receivedHeight = row.received / maxValue * plotHeight
      const soldHeight = row.sold / maxValue * plotHeight
      const x = left + index * step + (step - barWidth * 2 - 3) / 2
      return {
        ...row,
        xReceived: x,
        xSold: x + barWidth + 3,
        barWidth,
        receivedY: top + plotHeight - receivedHeight,
        soldY: top + plotHeight - soldHeight,
        receivedHeight,
        soldHeight,
        labelX: left + index * step + step / 2,
        showLabel: index === 0 || index === rows.length - 1 || index % labelEvery === 0
      }
    })
  }
})

function chartBarWidth(value: number, max: number): string {
  if (!value || !max) return '0%'
  return `${Math.max(1.5, value / max * 100)}%`
}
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
  void loadStockAnalytics()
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
  const csvRows = [['Product', 'SKU', 'Merchant', 'Batch ID', 'Color', 'Batch created at', 'Received', 'Sold']]
  for (const group of rows) {
    for (const batch of group.batches) {
      csvRows.push([
        group.product_name,
        group.sku || '',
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
  anchor.download = `catalogai-stock-analytics-${analyticsStartDate.value}-${analyticsEndDate.value}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}
async function refreshDashboard() {
  await Promise.all([loadMetrics(true), loadStockAnalytics()])
}

async function loadMetrics(isRefresh = false) {
  if (isRefresh) refreshing.value = true
  else loading.value = true
  error.value = ''
  try { await realtime.start(); metrics.value = await realtime.getDashboardSnapshot() }
  catch (cause) { error.value = cause instanceof Error ? cause.message : 'Could not load dashboard metrics.' }
  finally { loading.value = false; refreshing.value = false }
}

function handleDashboardSnapshot(event: Event) {
  const detail = (event as CustomEvent<DashboardSnapshot>).detail
  if (detail && typeof detail === 'object') {
    metrics.value = detail
    error.value = ''
    loading.value = false
    refreshing.value = false
  }
}
function handleRealtimeStatus(event: Event) {
  const detail = (event as CustomEvent<{ connected?: boolean }>).detail
  realtimeConnected.value = Boolean(detail?.connected)
}

onMounted(async () => {
  void loadMetrics()
  void loadStockAnalytics()
  window.addEventListener('catalogai:dashboard-snapshot', handleDashboardSnapshot)
  window.addEventListener('catalogai:realtime-status', handleRealtimeStatus)
  try {
    const user = await api.getMe()
    canManageMerchants.value = user.role === 'admin' || user.role === 'dev'
    canViewUsers.value = canManageMerchants.value
  } catch {
    canManageMerchants.value = false
    canViewUsers.value = false
  }
})
onBeforeUnmount(() => {
  window.removeEventListener('catalogai:dashboard-snapshot', handleDashboardSnapshot)
  window.removeEventListener('catalogai:realtime-status', handleRealtimeStatus)
})
</script>

<template>
  <AdminShell active="dashboard" :title="t('dashboard')" :subtitle="t('dashboardSubtitle')">
    <template #default>
      <div class="dashboard-toolbar">
        <div class="dashboard-date"><CalendarDays :size="15" /> {{ t('dashboardDate') }}</div>
        <div class="dashboard-toolbar-actions">
          <NuxtLink v-if="canManageMerchants" to="/admin/merchants" class="dashboard-merchants-link">{{ t('merchants') }} <ArrowUpRight :size="14" /></NuxtLink>
          <span class="dashboard-live-status" :class="{ connected: realtimeConnected }"><i />{{ realtimeConnected ? t('live') : t('reconnecting') }}</span>
          <NuxtLink v-if="canViewUsers" to="/admin/users" class="dashboard-merchants-link"><Users :size="14" />{{ t('users') }} <ArrowUpRight :size="14" /></NuxtLink>
          <button class="dashboard-refresh" :disabled="loading || refreshing || stockAnalyticsLoading" @click="refreshDashboard"><RefreshCw :size="15" :class="{ 'spin-refresh': refreshing || stockAnalyticsLoading }" />{{ t('refresh') }}</button>
        </div>
      </div>

      <div v-if="error" class="dashboard-error" role="alert"><ShieldCheck :size="17" /><span>{{ error }}</span><button @click="loadMetrics(true)">{{ t('retry') }}</button></div>
      <div v-else-if="loading" class="dashboard-grid skeleton-grid" aria-label="Loading dashboard">
        <div v-for="i in 4" :key="i" class="metric-skeleton" />
      </div>

      <template v-else-if="metrics">
        <div class="dashboard-section-heading"><div><h2>{{ t('productOverview') }}</h2><p>{{ t('liveCounts') }}</p></div><span class="section-count"><Boxes :size="14" /> {{ metrics.products.total.toLocaleString(intlLocale) }} {{ t('totalProductsCount') }}</span></div>
        <section class="dashboard-grid" aria-label="Product metrics">
          <article class="metric-card metric-new"><div class="metric-card-top"><span class="metric-icon"><Package :size="19" /></span><span class="metric-period"><ArrowUpRight :size="13" /> {{ t('addedLast30') }}</span></div><p class="metric-label">{{ t('newProducts') }}</p><strong class="metric-value">{{ metrics.products.new_last_30_days.toLocaleString(intlLocale) }}</strong><p class="metric-footnote">{{ t('addedLast30') }}</p><div class="metric-accent" /></article>
          <article class="metric-card metric-stock"><div class="metric-card-top"><span class="metric-icon"><PackageCheck :size="19" /></span><span class="metric-trend good"><CircleCheck :size="13" /> {{ t('available') }}</span></div><p class="metric-label">{{ t('inStock') }}</p><strong class="metric-value">{{ metrics.products.in_stock.toLocaleString(intlLocale) }}</strong><p class="metric-footnote">{{ t('quantityPositive') }}</p><div class="metric-accent" /></article>
          <article class="metric-card metric-sold"><div class="metric-card-top"><span class="metric-icon"><PackageX :size="19" /></span><span class="metric-trend danger">{{ t('needRestock') }}</span></div><p class="metric-label">{{ t('soldOut') }}</p><strong class="metric-value">{{ metrics.products.sold_out.toLocaleString(intlLocale) }}</strong><p class="metric-footnote">{{ t('quantityZero') }}</p><div class="metric-accent" /></article>
          <article class="metric-card metric-total"><div class="metric-card-top"><span class="metric-icon"><Boxes :size="19" /></span><span class="metric-period">{{ t('products') }}</span></div><p class="metric-label">{{ t('totalProducts') }}</p><strong class="metric-value">{{ metrics.products.total.toLocaleString(intlLocale) }}</strong><p class="metric-footnote">{{ t('allRecords') }}</p><div class="metric-accent" /></article>
        </section>

        <section v-if="inventoryValueGroups.length" class="inventory-value-overview" :aria-label="t('inventoryValueTitle')">
          <div class="inventory-value-heading"><div><h2>{{ t('inventoryValueTitle') }}</h2><p>{{ t('inventoryCurrencyNote') }}</p></div><span class="inventory-value-icon"><Boxes :size="18" /></span></div>
          <div class="inventory-value-groups"><div v-for="group in inventoryValueGroups" :key="group.currency" class="inventory-value-item"><small>{{ group.currency }}</small><strong>{{ formatMoney(group.amount, group.currency) }}</strong></div></div>
        </section>

        <section class="stock-analytics-section" aria-labelledby="stock-analytics-title">
          <div class="stock-analytics-heading">
            <div>
              <h2 id="stock-analytics-title">{{ t('stockAnalyticsTitle') }}</h2>
              <p>{{ t('stockAnalyticsHint') }}</p>
              <p class="analytics-data-note">{{ t('sourceMerchantNote') }}</p>
            </div>
            <button class="analytics-export" type="button" :disabled="!stockAnalytics?.product_merchants.length" @click="exportAnalyticsCsv">
              <ArrowUpRight :size="14" /> {{ t('exportCsv') }}
            </button>
          </div>

          <div class="analytics-filter-panel">
            <div class="analytics-presets">
              <button type="button" @click="setAnalyticsPreset('week')">{{ t('thisWeek') }}</button>
              <button type="button" @click="setAnalyticsPreset('month')">{{ t('thisMonth') }}</button>
              <button type="button" @click="setAnalyticsPreset('year')">{{ t('thisYear') }}</button>
            </div>
            <label class="analytics-field">
              <span>{{ t('fromDate') }}</span>
              <input v-model="analyticsStartDate" type="date" :max="analyticsEndDate || undefined">
            </label>
            <label class="analytics-field">
              <span>{{ t('toDate') }}</span>
              <input v-model="analyticsEndDate" type="date" :min="analyticsStartDate || undefined">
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
            <button class="analytics-apply" type="button" :disabled="stockAnalyticsLoading || !analyticsStartDate || !analyticsEndDate || analyticsStartDate > analyticsEndDate" @click="loadStockAnalytics">
              {{ stockAnalyticsLoading ? t('analyticsLoading') : t('applyFilters') }}
            </button>
          </div>

          <div v-if="stockAnalyticsError" class="analytics-error" role="alert">
            <ShieldCheck :size="16" /> <span>{{ stockAnalyticsError }}</span>
            <button type="button" @click="loadStockAnalytics">{{ t('retry') }}</button>
          </div>

          <div v-else-if="stockAnalyticsLoading && !stockAnalytics" class="analytics-loading">{{ t('analyticsLoading') }}</div>

          <template v-else-if="stockAnalytics">
            <div class="analytics-kpis">
              <div class="analytics-kpi analytics-kpi-received"><span>{{ t('received') }}</span><strong>{{ formatAnalyticsNumber(stockAnalytics.totals.received) }}</strong><small>{{ analyticsStartDate }} — {{ analyticsEndDate }}</small></div>
              <div class="analytics-kpi analytics-kpi-sold"><span>{{ t('sold') }}</span><strong>{{ formatAnalyticsNumber(stockAnalytics.totals.sold) }}</strong><small>{{ analyticsStartDate }} — {{ analyticsEndDate }}</small></div>
              <div class="analytics-kpi analytics-kpi-products"><span>{{ t('productsCount') }}</span><strong>{{ formatAnalyticsNumber(stockAnalytics.products.length) }}</strong><small>{{ t('batchesCount') }}: {{ formatAnalyticsNumber(stockAnalytics.product_merchants.reduce((sum, row) => sum + row.batches.length, 0)) }}</small></div>
            </div>

            <div class="analytics-chart-grid">
              <article class="analytics-card analytics-timeline-card">
                <div class="analytics-card-heading">
                  <div><h3>{{ t('receivedVsSoldTitle') }}</h3><p>{{ t('receivedVsSoldHint') }}</p></div>
                  <span v-if="selectedPeriod" class="analytics-selected-period">{{ t('selectedPeriod') }}: {{ formatAnalyticsPeriod(selectedPeriod) }}</span>
                </div>
                <div class="analytics-legend"><span><i class="legend-received" />{{ t('received') }}</span><span><i class="legend-sold" />{{ t('sold') }}</span></div>
                <div v-if="stockAnalytics.timeline.length" class="analytics-svg-wrap">
                  <svg :viewBox="timelineChart.viewBox" class="analytics-timeline-svg" role="img" :aria-label="t('receivedVsSoldTitle')">
                    <g v-for="line in timelineChart.gridlines" :key="line.y">
                      <line x1="40" :y1="line.y" x2="882" :y2="line.y" class="analytics-gridline" />
                      <text x="33" :y="line.y + 4" text-anchor="end" class="analytics-axis-label">{{ formatAnalyticsNumber(line.value) }}</text>
                    </g>
                    <g v-for="bar in timelineChart.bars" :key="bar.period" class="analytics-timeline-bar" :class="{ 'is-selected': selectedPeriod === bar.period }" @click="selectedPeriod = selectedPeriod === bar.period ? '' : bar.period">
                      <title>{{ formatAnalyticsPeriod(bar.period) }} · {{ t('received') }}: {{ bar.received }} · {{ t('sold') }}: {{ bar.sold }}</title>
                      <rect :x="bar.xReceived" :y="bar.receivedY" :width="bar.barWidth" :height="Math.max(0, bar.receivedHeight)" rx="2" class="timeline-received" />
                      <rect :x="bar.xSold" :y="bar.soldY" :width="bar.barWidth" :height="Math.max(0, bar.soldHeight)" rx="2" class="timeline-sold" />
                      <text v-if="bar.showLabel" :x="bar.labelX" y="225" text-anchor="middle" class="analytics-axis-label">{{ formatAnalyticsPeriod(bar.period) }}</text>
                    </g>
                  </svg>
                </div>
                <div v-else class="analytics-empty">{{ t('noAnalyticsData') }}</div>
              </article>

              <article class="analytics-card">
                <div class="analytics-card-heading"><div><h3>{{ t('productsByMerchantTitle') }}</h3><p>{{ t('productsByMerchantHint') }}</p></div></div>
                <div v-if="productChartRows.length" class="analytics-rank-list">
                  <button v-for="product in productChartRows" :key="product.product_id" type="button" class="analytics-rank-row" :class="{ 'is-active': activeProductId === product.product_id }" @click="selectProductDrilldown(product.product_id)">
                    <span class="analytics-rank-title"><strong>{{ product.product_name }}</strong><small>{{ product.sku || '—' }} · {{ product.batch_count }} {{ t('batchesCount') }}</small></span>
                    <span class="analytics-series-line"><small>{{ t('received') }}</small><span class="analytics-track"><i class="analytics-track-received" :style="{ width: chartBarWidth(product.received, productChartMax) }" /></span><b>{{ formatAnalyticsNumber(product.received) }}</b></span>
                    <span class="analytics-series-line"><small>{{ t('sold') }}</small><span class="analytics-track"><i class="analytics-track-sold" :style="{ width: chartBarWidth(product.sold, productChartMax) }" /></span><b>{{ formatAnalyticsNumber(product.sold) }}</b></span>
                  </button>
                </div>
                <div v-else class="analytics-empty">{{ t('noAnalyticsData') }}</div>
              </article>

              <article class="analytics-card">
                <div class="analytics-card-heading"><div><h3>{{ t('merchantBatchesTitle') }}</h3><p>{{ t('merchantBatchesHint') }}</p></div></div>
                <div v-if="merchantChartRows.length" class="analytics-rank-list">
                  <button v-for="merchant in merchantChartRows" :key="merchant.merchant_id || 'no-merchant'" type="button" class="analytics-rank-row" :class="{ 'is-active': activeMerchantId === (merchant.merchant_id || 'no-merchant') }" @click="selectMerchantDrilldown(merchant.merchant_id)">
                    <span class="analytics-rank-title"><strong>{{ merchant.merchant_id ? merchant.merchant_name : t('noMerchant') }}</strong><small>{{ merchant.product_count }} {{ t('productsCount') }} · {{ merchant.batch_count }} {{ t('batchesCount') }}</small></span>
                    <span class="analytics-series-line"><small>{{ t('received') }}</small><span class="analytics-track"><i class="analytics-track-received" :style="{ width: chartBarWidth(merchant.received, merchantChartMax) }" /></span><b>{{ formatAnalyticsNumber(merchant.received) }}</b></span>
                    <span class="analytics-series-line"><small>{{ t('sold') }}</small><span class="analytics-track"><i class="analytics-track-sold" :style="{ width: chartBarWidth(merchant.sold, merchantChartMax) }" /></span><b>{{ formatAnalyticsNumber(merchant.sold) }}</b></span>
                  </button>
                </div>
                <div v-else class="analytics-empty">{{ t('noAnalyticsData') }}</div>
              </article>
            </div>

            <article class="analytics-card analytics-detail-card">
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
                        <td><strong>{{ group.product_name }}</strong><small>{{ group.sku || '—' }}</small></td>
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
        <div class="dashboard-section-heading users-heading"><div><h2>{{ t('userAccounts') }}</h2><p>{{ t('accountDistribution') }}</p></div><span class="section-count"><Users :size="14" /> {{ metrics.users.total.toLocaleString(intlLocale) }} {{ t('totalUsers') }}</span></div>
        <section class="users-overview">
          <div class="users-total-panel"><div class="users-total-icon"><Users :size="19" /></div><p>{{ t('registeredUsers') }}</p><strong>{{ metrics.users.total.toLocaleString(intlLocale) }}</strong><span><UserRoundCheck :size="13" /> {{ t('acrossRoles') }}</span></div>
          <div class="users-breakdown">
            <div class="users-breakdown-title"><strong>{{ t('roleDistribution') }}</strong><span>{{ t('basedOnUsers') }}</span></div>
            <div class="role-bar" role="img" :aria-label="userSegments.map(s => `${s.label}: ${s.value}`).join(', ')"><span v-for="segment in userSegments" :key="segment.key" :class="`role-bar-${segment.tone}`" :style="{ width: `${segment.percent}%` }" /></div>
            <div class="role-list"><div v-for="segment in userSegments" :key="segment.key" class="role-item"><span :class="['role-dot', `role-bar-${segment.tone}`]" /><span class="role-name">{{ segment.label }}</span><strong>{{ segment.value.toLocaleString() }}</strong><small>{{ segment.percent }}%</small></div></div>
          </div>
        </section>
        </template>
        <div class="dashboard-footer"><span><Clock3 :size="13" /> {{ t('lastUpdatedLabel') }} {{ lastUpdated }}</span><NuxtLink to="/admin/products">{{ t('exploreCatalog') }} <ArrowUpRight :size="14" /></NuxtLink></div>
      </template>
    </template>
  </AdminShell>
</template>

<style scoped>
.dashboard-toolbar{display:flex;justify-content:space-between;align-items:center;margin-bottom:28px;gap:14px}.dashboard-live-status{display:inline-flex;align-items:center;gap:7px;color:#a07b43;font-size:10px;font-weight:750;white-space:nowrap}.dashboard-live-status i{width:7px;height:7px;border-radius:50%;background:#c59a54}.dashboard-live-status.connected{color:#3f936b}.dashboard-live-status.connected i{background:#3dad78;box-shadow:0 0 0 3px #3dad7820}.dashboard-toolbar-actions{display:flex;align-items:center;gap:9px}.dashboard-merchants-link{height:36px;display:inline-flex;align-items:center;gap:7px;padding:0 12px;border:1px solid #dfe6f2;border-radius:9px;background:#fff;color:#5169d8;text-decoration:none;font-size:11px;font-weight:750}.dashboard-merchants-link:hover{border-color:#bfcdf7;background:#f7f9ff}.dashboard-date{display:flex;align-items:center;gap:8px;color:#8490a2;font-size:11px}.dashboard-refresh{display:flex;align-items:center;gap:8px;border:1px solid #e2e8f1;border-radius:9px;background:white;color:#53627a;padding:9px 12px;font-size:11px;font-weight:700;cursor:pointer}.dashboard-refresh:hover{border-color:#bdcafa;color:#4568e9}.dashboard-refresh:disabled{opacity:.6;cursor:wait}.spin-refresh{animation:refresh-spin .9s linear infinite}@keyframes refresh-spin{to{transform:rotate(360deg)}}.dashboard-error{display:flex;align-items:center;gap:10px;padding:13px 15px;border:1px solid #f1d9dc;background:#fff8f8;border-radius:12px;color:#9e4f5a;font-size:12px}.dashboard-error button{margin-left:auto;border:0;background:transparent;color:#4c68d8;font-weight:750;cursor:pointer}.dashboard-section-heading{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;margin:0 0 15px}.dashboard-section-heading h2{font-size:15px;letter-spacing:-.25px;margin:0;color:#26344b}.dashboard-section-heading p{margin:5px 0 0;color:#8b97a9;font-size:11px}.section-count{display:flex;align-items:center;gap:6px;color:#77859a;font-size:10px;font-weight:700}.dashboard-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}.metric-card{position:relative;overflow:hidden;background:white;border:1px solid #e8edf4;border-radius:15px;padding:17px 17px 19px;min-height:162px;box-shadow:0 5px 20px #172b4b06}.metric-card-top{display:flex;justify-content:space-between;align-items:center}.metric-icon{width:37px;height:37px;border-radius:12px;display:grid;place-items:center}.metric-new .metric-icon{background:#eef1ff;color:#5875e8}.metric-stock .metric-icon{background:#eaf8f1;color:#3aab7c}.metric-sold .metric-icon{background:#fff0ed;color:#e17869}.metric-total .metric-icon{background:#f2edff;color:#8969cc}.metric-period,.metric-trend{font-size:9px;font-weight:750;color:#9aa5b5;display:flex;align-items:center;gap:3px}.metric-trend.good{color:#48a77d}.metric-trend.danger{color:#d58070}.metric-label{margin:17px 0 3px;color:#748198;font-size:11px;font-weight:650}.metric-value{font-size:29px;line-height:1.1;color:#1b2940;letter-spacing:-1px;font-weight:800}.metric-footnote{margin:7px 0 0;color:#a0aabb;font-size:10px}.metric-accent{position:absolute;height:3px;left:0;right:0;bottom:0;background:#5875e8;opacity:.75}.metric-stock .metric-accent{background:#53b98a}.metric-sold .metric-accent{background:#e78c7b}.metric-total .metric-accent{background:#9679d9}.users-heading{margin-top:34px}.users-overview{border:1px solid #e8edf4;border-radius:15px;background:white;display:grid;grid-template-columns:240px minmax(0,1fr);box-shadow:0 5px 20px #172b4b06;overflow:hidden}.users-total-panel{padding:22px;border-right:1px solid #edf0f5;background:linear-gradient(150deg,#fff,#f9faff)}.users-total-icon{height:37px;width:37px;border-radius:12px;background:#edf1ff;color:#5a75e5;display:grid;place-items:center}.users-total-panel p{font-size:11px;color:#8290a4;margin:16px 0 4px}.users-total-panel strong{font-size:32px;letter-spacing:-1px;color:#1b2940}.users-total-panel span{display:flex;align-items:center;gap:5px;color:#8c9aaf;font-size:10px;margin-top:6px}.users-breakdown{padding:22px 25px}.users-breakdown-title{display:flex;justify-content:space-between;align-items:center;gap:12px}.users-breakdown-title strong{font-size:12px;color:#34435a}.users-breakdown-title span{font-size:10px;color:#9aa5b4}.role-bar{height:10px;display:flex;overflow:hidden;border-radius:20px;background:#eff2f6;gap:3px;margin:19px 0}.role-bar span{min-width:0;border-radius:10px}.role-bar-violet{background:#9274d9}.role-bar-blue{background:#5e83ea}.role-bar-amber{background:#e7b25e}.role-bar-green{background:#5dbb90}.role-list{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}.role-item{display:grid;grid-template-columns:9px minmax(0,1fr) auto;align-items:center;column-gap:7px;row-gap:6px}.role-dot{height:7px;width:7px;border-radius:50%}.role-name{font-size:10px;color:#8995a7;white-space:nowrap}.role-item strong{font-size:12px;color:#39465b}.role-item small{grid-column:2 / 4;color:#a5afbd;font-size:9px}.dashboard-footer{display:flex;justify-content:space-between;gap:15px;align-items:center;color:#9aa5b4;font-size:10px;margin-top:20px}.dashboard-footer span,.dashboard-footer a{display:flex;align-items:center;gap:6px}.dashboard-footer a{color:#5571e5;text-decoration:none;font-weight:750}.metric-skeleton{height:162px;background:linear-gradient(90deg,#edf1f6,#f8f9fb,#edf1f6);background-size:200% 100%;border-radius:15px;animation:skeleton 1.4s infinite}@keyframes skeleton{to{background-position:-200% 0}}
.inventory-value-overview{margin-top:18px;padding:17px 19px;background:#fff;border:1px solid #e5ecf3;border-radius:14px;box-shadow:0 5px 20px #172b4b06}.inventory-value-heading{display:flex;align-items:center;justify-content:space-between;gap:12px}.inventory-value-heading h2{font-size:13px;color:#263b52;margin:0}.inventory-value-heading p{font-size:10px;color:#8593a6;margin:5px 0 0}.inventory-value-icon{width:34px;height:34px;border-radius:10px;background:#eaf7ef;color:#2d9666;display:grid;place-items:center}.inventory-value-groups{display:flex;flex-wrap:wrap;gap:10px;margin-top:13px}.inventory-value-item{display:grid;gap:4px;min-width:150px;padding:10px 12px;border:1px solid #e3eee7;background:#f6fbf7;border-radius:9px}.inventory-value-item small{font-size:9px;color:#6e8b78;font-weight:750}.inventory-value-item strong{font-size:16px;color:#216b49;letter-spacing:-.3px}

.stock-analytics-section{margin-top:34px}.stock-analytics-heading{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;margin-bottom:16px}.stock-analytics-heading h2{margin:0;color:#26344b;font-size:17px;letter-spacing:-.3px}.stock-analytics-heading>div>p{margin:5px 0 0;color:#8794a8;font-size:11px}.stock-analytics-heading .analytics-data-note{max-width:900px;margin-top:8px;color:#9aa5b4;font-size:10px;line-height:1.6}.analytics-export,.analytics-apply,.analytics-clear-selection{display:inline-flex;align-items:center;justify-content:center;gap:7px;min-height:35px;padding:0 12px;border:1px solid #dfe6f2;border-radius:9px;background:#fff;color:#5169d8;font-size:10px;font-weight:750;cursor:pointer;white-space:nowrap}.analytics-export:hover,.analytics-clear-selection:hover{background:#f7f9ff;border-color:#becafa}.analytics-export:disabled{opacity:.45;cursor:not-allowed}.analytics-filter-panel{display:flex;align-items:flex-end;flex-wrap:wrap;gap:11px;padding:13px 14px;margin-bottom:14px;border:1px solid #e7ecf3;border-radius:13px;background:#fff;box-shadow:0 4px 16px #172b4b05}.analytics-presets{display:flex;gap:5px;padding-bottom:1px}.analytics-presets button{height:33px;padding:0 9px;border:1px solid #e6ebf2;border-radius:8px;background:#f9fafc;color:#708098;font-size:10px;font-weight:700;cursor:pointer}.analytics-presets button:hover{border-color:#c5d0f5;color:#536fdc;background:#f5f7ff}.analytics-field{display:grid;gap:5px;min-width:130px}.analytics-field>span{color:#8793a5;font-size:9px;font-weight:750}.analytics-field input,.analytics-field select{width:100%;height:34px;padding:0 9px;border:1px solid #e3e9f1;border-radius:8px;background:#fff;color:#46556d;font:inherit;font-size:10px;outline:none}.analytics-field input:focus,.analytics-field select:focus{border-color:#8ea2ed;box-shadow:0 0 0 3px #607ce818}.analytics-field-compact{min-width:104px}.analytics-apply{height:34px;border-color:#5e78e7;background:#5e78e7;color:#fff}.analytics-apply:hover{background:#4e68d8}.analytics-apply:disabled{opacity:.55;cursor:wait}.analytics-error,.analytics-loading{display:flex;align-items:center;gap:9px;padding:13px 15px;margin-bottom:14px;border-radius:11px;font-size:11px}.analytics-error{border:1px solid #f0d6da;background:#fff8f8;color:#a0525b}.analytics-error button{margin-left:auto;border:0;background:transparent;color:#536fdc;font-weight:750;cursor:pointer}.analytics-loading{border:1px solid #e7ecf3;background:#fff;color:#8290a4}.analytics-kpis{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:11px;margin:0 0 13px}.analytics-kpi{display:grid;gap:5px;padding:14px 16px;border:1px solid #e7ecf3;border-radius:12px;background:#fff;box-shadow:0 4px 16px #172b4b05}.analytics-kpi>span{font-size:10px;color:#8592a6;font-weight:700}.analytics-kpi strong{font-size:26px;line-height:1.05;letter-spacing:-.8px;color:#26344b}.analytics-kpi small{font-size:9px;color:#a0aabb}.analytics-kpi-received strong{color:#5475df}.analytics-kpi-sold strong{color:#31986e}.analytics-kpi-products strong{color:#8068c5}.analytics-chart-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:13px}.analytics-card{min-width:0;padding:17px;border:1px solid #e7ecf3;border-radius:14px;background:#fff;box-shadow:0 5px 20px #172b4b06}.analytics-timeline-card{grid-column:1/-1}.analytics-card-heading{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:14px}.analytics-card-heading h3{margin:0;color:#34435a;font-size:12px;font-weight:800}.analytics-card-heading p{margin:5px 0 0;color:#9aa5b4;font-size:9px;line-height:1.5}.analytics-selected-period{padding:6px 9px;border-radius:8px;background:#f1f4ff;color:#5c74d5;font-size:9px;font-weight:750;white-space:nowrap}.analytics-legend{display:flex;gap:15px;align-items:center;margin:0 0 4px 42px}.analytics-legend span{display:flex;align-items:center;gap:6px;color:#8491a4;font-size:9px}.analytics-legend i{width:8px;height:8px;border-radius:3px}.legend-received{background:#6380e8}.legend-sold{background:#4bb58a}.analytics-svg-wrap{width:100%;overflow-x:auto}.analytics-timeline-svg{display:block;width:100%;min-width:560px;height:auto;overflow:visible}.analytics-gridline{stroke:#edf0f5;stroke-width:1;stroke-dasharray:3 4}.analytics-axis-label{fill:#9aa5b4;font-size:10px}.timeline-received{fill:#6380e8;opacity:.9}.timeline-sold{fill:#4bb58a;opacity:.9}.analytics-timeline-bar{cursor:pointer}.analytics-timeline-bar:hover rect{opacity:1;filter:brightness(.93)}.analytics-timeline-bar.is-selected rect{stroke:#26344b;stroke-width:1.3}.analytics-rank-list{display:grid;gap:8px;max-height:520px;overflow-y:auto;padding-right:3px}.analytics-rank-row{display:grid;gap:7px;width:100%;padding:10px 11px;border:1px solid #edf0f5;border-radius:10px;background:#fff;text-align:left;cursor:pointer;transition:border-color .15s,background .15s}.analytics-rank-row:hover,.analytics-rank-row.is-active{border-color:#bfcdf7;background:#f8faff}.analytics-rank-title{display:flex;justify-content:space-between;align-items:center;gap:10px}.analytics-rank-title strong{min-width:0;overflow:hidden;color:#3b4a60;font-size:10px;text-overflow:ellipsis;white-space:nowrap}.analytics-rank-title small{flex-shrink:0;color:#9aa5b4;font-size:8px}.analytics-series-line{display:grid;grid-template-columns:62px minmax(0,1fr) 40px;align-items:center;gap:7px}.analytics-series-line>small{color:#8996a8;font-size:8px}.analytics-series-line>b{color:#65738a;font-size:9px;text-align:right;font-variant-numeric:tabular-nums}.analytics-track{height:6px;display:block;overflow:hidden;border-radius:10px;background:#f0f2f6}.analytics-track i{display:block;height:100%;border-radius:10px}.analytics-track-received{background:#6380e8}.analytics-track-sold{background:#4bb58a}.analytics-empty{display:grid;min-height:90px;place-items:center;color:#9aa5b4;font-size:10px;text-align:center}.analytics-detail-card{margin-top:13px}.analytics-table-wrap{max-width:100%;overflow:auto}.analytics-table{width:100%;border-collapse:collapse;min-width:650px}.analytics-table th{padding:10px 11px;background:#f8f9fc;color:#8b97a9;font-size:9px;font-weight:800;text-align:left;white-space:nowrap}.analytics-table td{padding:10px 11px;border-bottom:1px solid #f0f2f6;color:#5c6b81;font-size:10px;white-space:nowrap}.analytics-table td strong{display:block;color:#38485f;font-size:10px}.analytics-table td small{display:block;margin-top:3px;color:#a0aabb;font-size:8px}.analytics-table td:nth-child(3){display:table-cell}.analytics-table td:nth-child(3)>span:not(.analytics-batch-color){vertical-align:middle}.analytics-batch-color{display:inline-block;width:9px;height:9px;margin-right:6px;border:1px solid #dfe4eb;border-radius:50%;vertical-align:middle}.analytics-number{font-variant-numeric:tabular-nums;font-weight:800}.received-number{color:#5876df!important}.sold-number{color:#32966e!important}
@media(max-width:1080px){.analytics-filter-panel{align-items:flex-end}.analytics-presets{order:0}.analytics-chart-grid{grid-template-columns:1fr}.analytics-timeline-card{grid-column:auto}}
@media(max-width:680px){.stock-analytics-heading{align-items:flex-start;flex-direction:column}.analytics-filter-panel{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));align-items:end}.analytics-presets{grid-column:1/-1}.analytics-field{min-width:0}.analytics-apply{width:100%}.analytics-kpis{grid-template-columns:1fr 1fr}.analytics-kpi-products{grid-column:1/-1}.analytics-card{padding:13px}.analytics-card-heading{flex-direction:column}.analytics-selected-period{white-space:normal}.analytics-rank-title{align-items:flex-start;flex-direction:column;gap:3px}.analytics-series-line{grid-template-columns:54px minmax(0,1fr) 35px}.analytics-table{min-width:600px}}

@media(max-width:1080px){.dashboard-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.users-overview{grid-template-columns:190px minmax(0,1fr)}}@media(max-width:680px){.dashboard-toolbar{align-items:flex-start;flex-direction:column}.dashboard-toolbar-actions{width:100%;flex-wrap:wrap}.dashboard-section-heading{align-items:flex-start;flex-direction:column}.dashboard-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.metric-card{padding:13px;min-height:150px}.metric-value{font-size:25px}.metric-period,.metric-trend{font-size:8px}.users-overview{grid-template-columns:1fr}.users-total-panel{border-right:0;border-bottom:1px solid #edf0f5;padding:17px}.users-total-panel p{margin-top:10px}.users-total-panel strong{font-size:28px}.users-breakdown{padding:17px}.role-list{grid-template-columns:repeat(2,minmax(0,1fr));row-gap:13px}.users-breakdown-title{align-items:flex-start;flex-direction:column;gap:4px}.dashboard-footer{align-items:flex-start;flex-direction:column}}
</style>
