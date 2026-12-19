<script setup lang="ts">
/**
 * Merchants › Dealers (Admin / Dev): every dealer with how many products and store imports it has. A dealer opens its own
 * page (its products and imports); "Add store" imports a store's products for a dealer (one typed there is created).
 */
import { computed, onMounted, ref } from 'vue'
import { Ban, Building2, ChevronRight, LoaderCircle, RefreshCw, Search, Store } from '@lucide/vue'
import AdminShell from '../../../../components/AdminShell.vue'
import ProductImportDialog from '../../../../components/ProductImportDialog.vue'
import { useAppPreferences } from '../../../../composables/useAppPreferences'
import { useCurrentUser } from '../../../../composables/useCurrentUser'
import { dealerPath, useStoreImportApi, type Dealer } from '../../../../composables/useStoreImportApi'
import { canManageMerchants } from '../../../../utils/access'

useSeoMeta({ title: 'Dealers · AI Warehouse', description: 'Dealers, their products and their store imports.' })

const api = useStoreImportApi()
const { t, intlLocale } = useAppPreferences()
const currentUser = useCurrentUser()
const dealers = ref<Dealer[]>([])
const loading = ref(true)
const error = ref('')
const allowed = ref(true)
const search = ref('')
const importing = ref(false)

const shown = computed(() => {
  const text = search.value.trim().toLowerCase()
  return dealers.value.filter(dealer => !text || dealer.name.toLowerCase().includes(text))
})
const date = (value?: string | null) => (value ? new Intl.DateTimeFormat(intlLocale.value, { dateStyle: 'medium' }).format(new Date(value)) : '—')
const number = (value: number) => value.toLocaleString(intlLocale.value)

async function load() {
  loading.value = true
  error.value = ''
  try { dealers.value = (await api.dealers()).items } catch (cause) { error.value = cause instanceof Error ? cause.message : t('tryAgain') } finally { loading.value = false }
}
onMounted(async () => {
  const user = await currentUser.load().catch(() => null)
  allowed.value = canManageMerchants(user?.role)
  if (allowed.value) await load()
  else loading.value = false
})
</script>

<template>
  <AdminShell active="dealers" :title="t('dealers')" :subtitle="t('dealersSubtitle')">
    <nav class="dl-crumbs" :aria-label="t('siBreadcrumb')">
      <NuxtLink to="/admin/merchants">{{ t('merchants') }}</NuxtLink><span aria-hidden="true">›</span><span aria-current="page">{{ t('dealers') }}</span>
    </nav>
    <div v-if="!allowed" class="dl-state"><Ban :size="22" />{{ t('stockInAdminDevOnly') }}</div>
    <template v-else>
      <section class="dl-toolbar">
        <label class="dl-search"><Search :size="16" /><input v-model="search" type="search" :placeholder="t('dealersSearch')" :aria-label="t('dealersSearch')"></label>
        <button type="button" class="dl-icon" :aria-label="t('refresh')" :title="t('refresh')" @click="load"><RefreshCw :size="16" /></button>
        <button type="button" class="dl-primary" @click="importing = true"><Store :size="16" />{{ t('importModeStore') }}</button>
      </section>
      <p v-if="error" class="dl-error" role="alert">{{ error }}</p>
      <div v-if="loading" class="dl-state"><LoaderCircle :size="20" class="dl-spin" />{{ t('loading') }}</div>
      <div v-else-if="!shown.length" class="dl-state"><Building2 :size="24" /><strong>{{ dealers.length ? t('siNoMatch') : t('dealersNone') }}</strong></div>
      <ul v-else class="dl-grid">
        <li v-for="dealer in shown" :key="dealer.id">
          <NuxtLink :to="dealerPath(dealer.id)" class="dl-card">
            <span class="dl-avatar"><Building2 :size="18" /></span>
            <span class="dl-copy">
              <strong>{{ dealer.name }}</strong>
              <small>{{ t('dealerCounts').replace('{products}', number(dealer.products)).replace('{imports}', number(dealer.imports)) }}</small>
              <small>{{ t('dealerLastImport') }}: {{ date(dealer.last_import_at) }}<template v-if="!dealer.is_active"> · {{ t('inactive') }}</template></small>
            </span>
            <ChevronRight class="flip-rtl" :size="18" />
          </NuxtLink>
        </li>
      </ul>
    </template>
    <ProductImportDialog v-if="importing" initial-mode="store" @close="importing = false" @imported="importing = false" />
  </AdminShell>
</template>

<style scoped>
.dl-crumbs { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: -6px 0 14px; color: var(--muted); font-size: 13px; }
.dl-crumbs a { color: var(--accent-text); font-weight: 700; text-decoration: none; }
.dl-crumbs [aria-current] { color: var(--text); font-weight: 700; }
.dl-toolbar { display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 16px; }
.dl-search { display: flex; flex: 1 1 260px; align-items: center; gap: 8px; height: 44px; padding: 0 14px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel); color: var(--muted); }
.dl-search input { flex: 1; min-width: 0; border: 0; background: transparent; color: var(--text); font: inherit; outline: none; }
.dl-icon { display: grid; place-items: center; width: 44px; height: 44px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel); color: var(--muted); cursor: pointer; }
.dl-primary { display: inline-flex; align-items: center; gap: 8px; height: 44px; padding: 0 18px; border: 1px solid var(--accent); border-radius: var(--radius-md); background: var(--accent); color: var(--accent-contrast); font: inherit; font-weight: 800; cursor: pointer; }
.dl-error { padding: 10px 12px; border-radius: var(--radius-sm); background: var(--danger-soft); color: var(--danger); font-size: 13px; font-weight: 700; }
.dl-state { display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 50px 16px; color: var(--muted); text-align: center; }
.dl-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 12px; margin: 0; padding: 0; list-style: none; }
.dl-card { display: flex; align-items: center; gap: 12px; height: 100%; padding: 14px 16px; border: 1px solid var(--line); border-radius: var(--radius-lg); background: var(--panel); color: var(--text); text-decoration: none; box-shadow: var(--shadow-sm); transition: border-color var(--dur-fast), box-shadow var(--dur-fast), transform var(--dur-fast); }
.dl-card:hover { border-color: var(--accent-border); box-shadow: 0 10px 24px -12px color-mix(in srgb, var(--accent) 40%, transparent); transform: translateY(-1px); }
.dl-card:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.dl-avatar { display: grid; place-items: center; flex: none; width: 40px; height: 40px; border-radius: 12px; background: var(--accent-soft); color: var(--accent-text); }
.dl-copy { display: grid; gap: 3px; flex: 1; min-width: 0; }
.dl-copy strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 14.5px; }
.dl-copy small { color: var(--muted); font-size: 12.5px; }
.dl-spin { animation: dl-spin 1s linear infinite; }
@keyframes dl-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .dl-spin { animation: none; } .dl-card { transition: none; } }
</style>
