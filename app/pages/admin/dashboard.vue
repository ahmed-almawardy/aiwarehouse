<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  ArrowUpRight, Boxes, CalendarDays, CircleCheck,
  Clock3, Package, PackageCheck, PackageX, RefreshCw, ShieldCheck,
  Users, UserRoundCheck
} from '@lucide/vue'
import AdminShell from '../../components/AdminShell.vue'
import { useAppPreferences } from '../../composables/useAppPreferences'
import { useAdminApi } from '../../composables/useAdminApi'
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
          <button class="dashboard-refresh" :disabled="loading || refreshing" @click="loadMetrics(true)"><RefreshCw :size="15" :class="{ 'spin-refresh': refreshing }" />{{ t('refresh') }}</button>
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
@media(max-width:1080px){.dashboard-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.users-overview{grid-template-columns:190px minmax(0,1fr)}}@media(max-width:680px){.dashboard-toolbar{align-items:flex-start;flex-direction:column}.dashboard-toolbar-actions{width:100%;flex-wrap:wrap}.dashboard-section-heading{align-items:flex-start;flex-direction:column}.dashboard-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.metric-card{padding:13px;min-height:150px}.metric-value{font-size:25px}.metric-period,.metric-trend{font-size:8px}.users-overview{grid-template-columns:1fr}.users-total-panel{border-right:0;border-bottom:1px solid #edf0f5;padding:17px}.users-total-panel p{margin-top:10px}.users-total-panel strong{font-size:28px}.users-breakdown{padding:17px}.role-list{grid-template-columns:repeat(2,minmax(0,1fr));row-gap:13px}.users-breakdown-title{align-items:flex-start;flex-direction:column;gap:4px}.dashboard-footer{align-items:flex-start;flex-direction:column}}
</style>