<script setup lang="ts">
/**
 * Merchants › Dealers › <dealer> (Admin / Dev): the dealer's products (those it is the source of, or with one of its
 * SKUs; New / Updated badges for this person) and its store imports (each opens its preview). "Add store" imports more.
 */
import { computed, onMounted, ref, watch } from 'vue'
import { Ban, Building2, ChevronLeft, ChevronRight, ImageOff, PackageSearch, Search, Store } from '@lucide/vue'
import AdminShell from '../../../../components/AdminShell.vue'
import ImportBadge from '../../../../components/ImportBadge.vue'
import ProductImportDialog from '../../../../components/ProductImportDialog.vue'
import { useAdminApi } from '../../../../composables/useAdminApi'
import { useAppPreferences } from '../../../../composables/useAppPreferences'
import { useCurrentUser } from '../../../../composables/useCurrentUser'
import { useImportBadges } from '../../../../composables/useImportBadges'
import {
  importPreviewPath, useStoreImportApi, type Dealer, type DealerProduct, type StoreImport,
} from '../../../../composables/useStoreImportApi'
import SearchSuggest from '../../../../components/common/SearchSuggest.vue'
import type { EntityAutocompleteItem } from '../../../../types/catalog'
import { canManageMerchants } from '../../../../utils/access'

useSeoMeta({ title: 'Dealer · AI Warehouse', description: "A dealer's products and store imports." })

const PAGE = 20
const route = useRoute()
const router = useRouter()
const api = useStoreImportApi()
const { apiUrl } = useAdminApi()
const { t, locale, intlLocale } = useAppPreferences()
const currentUser = useCurrentUser()
const badges = useImportBadges()

const dealerId = computed(() => String(route.params.id))
const dealer = ref<Dealer | null>(null)
const imports = ref<StoreImport[]>([])
const products = ref<DealerProduct[]>([])
const total = ref(0)
const page = ref(0)
const search = ref('')
const tab = ref<'products' | 'imports'>(route.query.tab === 'imports' ? 'imports' : 'products')
const loading = ref(true)
const listLoading = ref(false)
const error = ref('')
const allowed = ref(true)
const importing = ref(false)
let timer: ReturnType<typeof setTimeout> | undefined

const pages = computed(() => Math.max(1, Math.ceil(total.value / PAGE)))
const date = (value?: string | null) => (value ? new Intl.DateTimeFormat(intlLocale.value, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value)) : '—')
const number = (value: number) => value.toLocaleString(intlLocale.value)
const nameOf = (product: DealerProduct) => (locale.value === 'ar' && product.name_ar) || product.name
const host = (url: string) => { try { return new URL(url).hostname.replace(/^www\./, '') } catch { return url } }
/** A product opens in Product inventory (searched by its name, then opened). */
const productLink = (product: DealerProduct) => ({ path: '/admin/productInventory', query: { search: product.name, product: product.id } })

/** Under the search bar while typing; choosing one opens it, as its row does. */
const suggestions = computed<EntityAutocompleteItem[]>(() => products.value.map(product => ({
  id: product.id, label: nameOf(product), photo: product.cover_url ? apiUrl(product.cover_url) : null, description: [product.brand, product.category].filter(Boolean).join(' · '),
})))
function openSuggestion(item: EntityAutocompleteItem) {
  const product = products.value.find(row => row.id === item.id)
  if (product) void navigateTo(productLink(product))
}

async function loadDealer() {
  try {
    const answer = await api.dealer(dealerId.value)
    dealer.value = answer.dealer
    imports.value = answer.imports
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('tryAgain')
  }
}
let request = 0 // a slow answer never replaces the one asked for after it
async function loadProducts() {
  const ticket = ++request
  listLoading.value = true
  try {
    const answer = await api.dealerProducts(dealerId.value, { search: search.value.trim(), limit: PAGE, offset: page.value * PAGE })
    if (ticket !== request) return
    products.value = answer.items
    total.value = answer.total
    void badges.load(answer.items.map(item => item.id))
  } catch (cause) {
    if (ticket === request) error.value = cause instanceof Error ? cause.message : t('tryAgain')
  } finally {
    if (ticket === request) listLoading.value = false
  }
}
watch(search, () => {
  clearTimeout(timer)
  timer = setTimeout(() => { page.value = 0; void loadProducts() }, 300)
})
watch(tab, value => { void router.replace({ query: { ...route.query, tab: value === 'imports' ? 'imports' : undefined } }) })
function goTo(next: number) {
  if (next < 0 || next >= pages.value) return
  page.value = next
  void loadProducts()
}

onMounted(async () => {
  const user = await currentUser.load().catch(() => null)
  allowed.value = canManageMerchants(user?.role)
  if (allowed.value) await Promise.all([loadDealer(), loadProducts()])
  loading.value = false
})
</script>

<template>
  <AdminShell active="dealers" :title="dealer?.name || t('dealers')" :subtitle="t('dealerSubtitle')">
    <nav class="dd-crumbs" :aria-label="t('siBreadcrumb')">
      <NuxtLink to="/admin/merchants">{{ t('merchants') }}</NuxtLink><span aria-hidden="true">›</span>
      <NuxtLink to="/admin/merchants/dealers">{{ t('dealers') }}</NuxtLink><span aria-hidden="true">›</span>
      <span aria-current="page">{{ dealer?.name || '…' }}</span>
    </nav>
    <div v-if="!allowed" class="dd-state"><Ban :size="22" />{{ t('stockInAdminDevOnly') }}</div>
    <AppLoader v-else-if="loading" />
    <template v-else>
      <p v-if="error" class="dd-error" role="alert">{{ error }}</p>
      <section v-if="dealer" class="dd-head">
        <span class="dd-avatar"><Building2 :size="22" /></span>
        <div class="dd-copy">
          <h2>{{ dealer.name }}</h2>
          <p>
            <span>{{ t('dealerCounts').replace('{products}', number(dealer.products)).replace('{imports}', number(dealer.imports)) }}</span>
            <span v-if="dealer.contact_name || dealer.contact_phone || dealer.contact_email" dir="auto">· {{ [dealer.contact_name, dealer.contact_phone, dealer.contact_email].filter(Boolean).join(' · ') }}</span>
            <span v-if="!dealer.is_active" class="dd-off">{{ t('inactive') }}</span>
          </p>
        </div>
        <button type="button" class="dd-primary" @click="importing = true"><Store :size="16" />{{ t('importModeStore') }}</button>
      </section>

      <div class="dd-tabs" role="tablist" :aria-label="t('dealerTabs')">
        <button type="button" role="tab" :aria-selected="tab === 'products'" :class="{ active: tab === 'products' }" @click="tab = 'products'">{{ t('dealerProducts') }}<b>{{ number(total) }}</b></button>
        <button type="button" role="tab" :aria-selected="tab === 'imports'" :class="{ active: tab === 'imports' }" @click="tab = 'imports'">{{ t('dealerImports') }}<b>{{ number(imports.length) }}</b></button>
      </div>

      <section v-if="tab === 'products'" class="dd-panel" role="tabpanel" :aria-label="t('dealerProducts')">
        <SearchSuggest v-slot="{ field }" v-model:query="search" :items="suggestions" :loading="listLoading" @pick="openSuggestion">
          <label class="dd-search"><Search :size="16" /><input v-model="search" v-bind="field" type="search" :placeholder="t('siSearch')" :aria-label="t('siSearch')"></label>
        </SearchSuggest>
        <AppLoader v-if="listLoading && !products.length" compact />
        <div v-else-if="!products.length" class="dd-state"><PackageSearch :size="24" />{{ search ? t('siNoMatch') : t('dealerNoProducts') }}</div>
        <ul v-else class="dd-products" :class="{ busy: listLoading }">
          <li v-for="product in products" :key="product.id">
            <NuxtLink :to="productLink(product)" class="dd-product">
              <span class="dd-thumb"><img v-if="product.cover_url" :src="apiUrl(product.cover_url)" :alt="nameOf(product)" loading="lazy"><ImageOff v-else :size="16" /></span>
              <span class="dd-product-copy">
                <strong dir="auto">{{ nameOf(product) }} <ImportBadge :kind="badges.productBadge(product.id)" /></strong>
                <small><bdi>{{ product.brand || '—' }}</bdi> · <bdi>{{ product.category || '—' }}</bdi></small>
              </span>
              <span class="dd-num"><small>{{ t('variants') }}</small><b>{{ number(product.variants) }}</b></span>
              <span class="dd-num"><small>{{ t('quantity') }}</small><b>{{ number(product.quantity) }}</b></span>
              <span class="dd-date">{{ date(product.created_at) }}</span>
            </NuxtLink>
          </li>
        </ul>
        <footer v-if="pages > 1" class="dd-pager">
          <span>{{ t('page') }} {{ number(page + 1) }} {{ t('of') }} {{ number(pages) }}</span>
          <div>
            <button type="button" :disabled="page === 0" :aria-label="t('previousPage')" @click="goTo(page - 1)"><ChevronLeft class="flip-rtl" :size="16" /></button>
            <button type="button" :disabled="page + 1 >= pages" :aria-label="t('nextPage')" @click="goTo(page + 1)"><ChevronRight class="flip-rtl" :size="16" /></button>
          </div>
        </footer>
      </section>

      <section v-else class="dd-panel" role="tabpanel" :aria-label="t('dealerImports')">
        <div v-if="!imports.length" class="dd-state"><Store :size="24" />{{ t('dealerNoImports') }}</div>
        <ul v-else class="dd-imports">
          <li v-for="item in imports" :key="item.id">
            <NuxtLink :to="importPreviewPath(item.id)" class="dd-import">
              <span :class="['dd-status', item.status]">{{ t(`siStatus_${item.status}`) }}</span>
              <span class="dd-import-copy">
                <strong>{{ date(item.created_at) }}</strong>
                <small><bdi v-for="url in item.urls" :key="url" dir="ltr">{{ host(url) }} </bdi><template v-if="item.created_by"> · <bdi dir="ltr">{{ item.created_by }}</bdi></template></small>
              </span>
              <span class="dd-counts">
                <em v-if="item.counts.attention" class="attention">{{ t('siTab_attention') }} {{ number(item.counts.attention) }}</em>
                <em v-if="item.counts.new" class="new">{{ t('siTab_new') }} {{ number(item.counts.new) }}</em>
                <em v-if="item.counts.updated" class="updated">{{ t('siTab_updated') }} {{ number(item.counts.updated) }}</em>
                <em v-if="item.counts.skipped">{{ t('siTab_skipped') }} {{ number(item.counts.skipped) }}</em>
                <em v-if="item.counts.saved" class="saved">{{ t('siTab_saved') }} {{ number(item.counts.saved) }}</em>
              </span>
              <ChevronRight class="flip-rtl" :size="18" />
            </NuxtLink>
          </li>
        </ul>
      </section>
    </template>
    <ProductImportDialog v-if="importing" initial-mode="store" :initial-dealer="dealer?.name" @close="importing = false" @imported="importing = false" />
  </AdminShell>
</template>

<style scoped>
.dd-crumbs { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: -6px 0 14px; color: var(--muted); font-size: 13px; }
.dd-crumbs a { color: var(--accent-text); font-weight: 700; text-decoration: none; }
.dd-crumbs [aria-current] { color: var(--text); font-weight: 700; }
.dd-state { display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 46px 16px; color: var(--muted); text-align: center; }
.dd-error { padding: 10px 12px; border-radius: var(--radius-sm); background: var(--danger-soft); color: var(--danger); font-size: 13px; font-weight: 700; }
.dd-head { display: flex; flex-wrap: wrap; align-items: center; gap: 14px; margin-bottom: 16px; padding: 18px; border: 1px solid var(--line); border-radius: var(--radius-lg); background: linear-gradient(110deg, var(--accent-soft), var(--panel) 60%); }
.dd-avatar { display: grid; place-items: center; flex: none; width: 48px; height: 48px; border-radius: 14px; background: var(--panel); color: var(--accent-text); box-shadow: var(--shadow-sm); }
.dd-copy { flex: 1; min-width: 200px; }
.dd-copy h2 { margin: 0; font-size: 19px; }
.dd-copy p { display: flex; flex-wrap: wrap; gap: 4px 8px; margin: 4px 0 0; color: var(--muted); font-size: 13px; }
.dd-off { padding: 0 8px; border-radius: 99px; background: var(--panel-2); font-weight: 700; }
.dd-primary { display: inline-flex; align-items: center; gap: 8px; height: 42px; padding: 0 18px; border: 1px solid var(--accent); border-radius: var(--radius-md); background: var(--accent); color: var(--accent-contrast); font: inherit; font-weight: 800; cursor: pointer; }
.dd-tabs { display: flex; gap: 6px; margin-bottom: 14px; padding: 4px; width: fit-content; max-width: 100%; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); }
.dd-tabs button { display: inline-flex; align-items: center; gap: 8px; height: 38px; padding: 0 16px; border: 1px solid transparent; border-radius: calc(var(--radius-md) - 3px); background: transparent; color: var(--muted); font: inherit; font-size: 13.5px; font-weight: 750; cursor: pointer; }
.dd-tabs button b { display: inline-grid; place-items: center; min-width: 24px; height: 20px; padding: 0 6px; border-radius: 99px; background: var(--panel); color: var(--text); font-size: 11.5px; }
.dd-tabs button.active { border-color: var(--accent-border); background: var(--panel); color: var(--accent-text); box-shadow: 0 2px 8px rgb(0 0 0 / .1); }
.dd-panel { display: grid; gap: 12px; }
.dd-search { display: flex; align-items: center; gap: 8px; height: 42px; padding: 0 14px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel); color: var(--muted); }
.dd-search input { flex: 1; min-width: 0; border: 0; background: transparent; color: var(--text); font: inherit; outline: none; }
.dd-search:focus-within { border-color: var(--accent); box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 16%, transparent); }
html[data-theme] .dd-search input:focus { outline: none !important; box-shadow: none !important; } /* the box around it has the focus ring */
.dd-products, .dd-imports { display: grid; gap: 8px; margin: 0; padding: 0; list-style: none; transition: opacity var(--dur-fast); }
.dd-products.busy { opacity: .6; }
.dd-product, .dd-import { display: grid; align-items: center; gap: 14px; padding: 10px 14px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel); color: var(--text); text-decoration: none; transition: border-color var(--dur-fast), box-shadow var(--dur-fast); }
.dd-product { grid-template-columns: 52px minmax(0, 1fr) 80px 80px 150px; }
.dd-import { grid-template-columns: auto minmax(0, 1fr) auto 18px; }
.dd-product:hover, .dd-import:hover { border-color: var(--accent-border); box-shadow: 0 8px 20px -12px color-mix(in srgb, var(--accent) 45%, transparent); }
.dd-product:focus-visible, .dd-import:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.dd-thumb { display: grid; place-items: center; width: 52px; height: 52px; overflow: hidden; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel-3); color: var(--muted-2); }
.dd-thumb img { width: 100%; height: 100%; object-fit: cover; }
.dd-product-copy, .dd-import-copy { display: grid; gap: 3px; min-width: 0; }
.dd-product-copy strong, .dd-import-copy strong { display: flex; align-items: center; gap: 8px; min-width: 0; font-size: 14px; overflow-wrap: anywhere; }
.dd-product-copy small, .dd-import-copy small { overflow: hidden; color: var(--muted); font-size: 12.5px; text-overflow: ellipsis; white-space: nowrap; }
.dd-num { display: grid; gap: 1px; text-align: center; }
.dd-num small { color: var(--muted-2); font-size: 11px; font-weight: 700; }
.dd-num b { font-size: 14px; font-variant-numeric: tabular-nums; }
.dd-date { color: var(--muted); font-size: 12.5px; text-align: end; }
.dd-status { padding: 3px 10px; border-radius: 99px; background: var(--panel-2); color: var(--muted); font-size: 12px; font-weight: 750; white-space: nowrap; }
.dd-status.running, .dd-status.saving { background: var(--accent-soft); color: var(--accent-text); }
.dd-status.needs_browser { background: color-mix(in srgb, var(--warning) 16%, var(--panel)); color: var(--text); }
.dd-status.ready { background: color-mix(in srgb, var(--info, #3b82f6) 12%, var(--panel)); color: var(--text); }
.dd-status.saved { background: var(--success-soft); color: var(--success); }
.dd-counts { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 6px; }
.dd-counts em { padding: 1px 8px; border-radius: 99px; background: var(--panel-2); color: var(--muted); font-size: 11.5px; font-style: normal; font-weight: 750; }
.dd-counts em.attention { background: color-mix(in srgb, var(--warning) 18%, var(--panel)); color: var(--text); }
.dd-counts em.new { background: var(--success-soft); color: var(--success); }
.dd-counts em.updated { background: color-mix(in srgb, var(--info, #3b82f6) 14%, var(--panel)); color: var(--text); }
.dd-counts em.saved { background: var(--accent-soft); color: var(--accent-text); }
.dd-pager { display: flex; align-items: center; justify-content: space-between; color: var(--muted); font-size: 13px; }
.dd-pager div { display: flex; gap: 6px; }
.dd-pager button { display: grid; place-items: center; width: 36px; height: 36px; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel); color: var(--text); cursor: pointer; }
.dd-pager button:disabled { opacity: .45; cursor: not-allowed; }
.dd-spin { animation: dd-spin 1s linear infinite; }
@keyframes dd-spin { to { transform: rotate(360deg); } }
/* Tablets (the menu beside the page): the date goes first, so the name keeps room. */
@media (max-width: 1024px) {
  .dd-product { grid-template-columns: 52px minmax(0, 1fr) 80px 80px; }
  .dd-date { display: none; }
}
@media (max-width: 760px) {
  /* Phones: the quantity stays; the variants count (the row's 3rd cell) goes. */
  .dd-product { grid-template-columns: 52px minmax(0, 1fr) auto; }
  .dd-product > .dd-num:nth-child(3) { display: none; }
  .dd-import { grid-template-columns: minmax(0, 1fr) 18px; }
  .dd-import .dd-status, .dd-import .dd-counts { grid-column: 1; justify-content: flex-start; width: fit-content; }
  .dd-primary { width: 100%; justify-content: center; }
}
@media (prefers-reduced-motion: reduce) { .dd-spin { animation: none; } }
</style>
