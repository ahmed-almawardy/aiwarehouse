<script setup lang="ts">
/** The inventory page supplies write actions. The list and variant inspector share a single product response. */
import { computed, onBeforeUnmount, onMounted, nextTick, ref, watch } from 'vue'
import { measurements, unitKey } from '~/utils/dimensions'
import ImportBadge from './ImportBadge.vue'
import { useImportBadges } from '~/composables/useImportBadges'
import { Layers, Sparkles,
  Barcode, ArrowLeft, ArrowUpNarrowWide, ChevronLeft, ChevronRight,
  Download, ExternalLink,  Image as ImageIcon, LoaderCircle, Package, PackageOpen,  RefreshCw,
  Search, Tag, X
} from '@lucide/vue'
import {
  useAdminApi, type AdminProduct, type AdminProductsResponse, type ProductPropBatch
} from '~/composables/useAdminApi'
import MediaAlbum from './MediaAlbum.vue'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useAutosave } from '~/composables/useAutosave'

const props = defineProps<{ draftKey: string }>()
const api = useAdminApi()
const { t, intlLocale, locale } = useAppPreferences()
const route = useRoute()
const pageSize = 20

const products = ref<AdminProduct[]>([])
/** null when the API does not reveal the total for this role (paging then follows has_more). */
const total = ref<number | null>(null)
const hasMore = ref(false)
const loading = ref(true)
const refreshing = ref(false)
const error = ref('')
const search = ref('')
const stockFilter = ref('')
const page = ref(0)
const selectedId = ref<string | null>(null)
let requestId = 0
let searchTimer: ReturnType<typeof setTimeout> | undefined
let filtersRestored = false

const totalPages = computed(() => Math.max(1, Math.ceil((total.value ?? 0) / pageSize)))
const rangeStart = computed(() => (total.value ? page.value * pageSize + 1 : 0))
const rangeEnd = computed(() => Math.min(total.value ?? 0, (page.value + 1) * pageSize))

/* Formatting ----------------------------------------------------------------------------------- */

function formatMoney(value: string | number, currency = 'EGP') {
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) return `${value} ${currency}`
  try {
    return new Intl.NumberFormat(intlLocale.value, { style: 'currency', currency, maximumFractionDigits: 2 }).format(numeric)
  } catch {
    return `${numeric.toFixed(2)} ${currency}`
  }
}
const formatNumber = (value: number | null | undefined) => new Intl.NumberFormat(intlLocale.value).format(value ?? 0)

/** Average price: the mean unit price of the units in stock of the product's variants (per currency), "—" before any stock-in. */
function averageBatchPrice(product: AdminProduct) {
  const averages = product.avg_price_by_currency || []
  if (!averages.length) return '—'
  return averages.map(item => formatMoney(Number(item.amount), item.currency)).join(' · ')
}

function formatInventoryValue(product: AdminProduct) {
  const totals = product.inventory_value_by_currency || []
  if (totals.length) return totals.map(item => formatMoney(item.amount, item.currency)).join(' + ')
  if (product.inventory_value != null && product.inventory_value_currency) {
    return formatMoney(product.inventory_value, product.inventory_value_currency)
  }
  return formatMoney(0, 'EGP')
}

const formatBatchTotal = (batch: ProductPropBatch) =>
  formatMoney(batch.batch_total_value ?? '0.00', batch.currency)

/** The store page a variant was imported from (Add store): an https address only, and its site's name. */
const storeLink = (batch: ProductPropBatch) => (batch.source_url && /^https:\/\//i.test(batch.source_url) ? batch.source_url : '')
function storeHost(batch: ProductPropBatch) {
  try { return new URL(storeLink(batch)).hostname.replace(/^www\./, '') } catch { return storeLink(batch) }
}

function formatDate(value: string | null) {
  const date = value ? new Date(value) : null
  if (!date || Number.isNaN(date.getTime())) return '?'
  return new Intl.DateTimeFormat(intlLocale.value, {
    day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit'
  }).format(date)
}

/** The product's photo: the first photo of its first variant (an older product without one keeps its own photo). */
const productCover = (product: AdminProduct) =>
  product.cover_url || (product.images.find(image => image.image_type === 'original') || product.images[0])?.url || null
const photoCount = (product: AdminProduct) => product.photo_count ?? product.images.length

/* Albums: one photo is shown as a plain image; two or more are grouped in a small album that opens like the iPhone's. */
const batchPhotoItems = (product: AdminProduct, batch: ProductPropBatch) => (batch.photos || [])
  .map((photo, index) => ({ id: photo.id, url: api.apiUrl(photo.url), alt: `${product.name} · ${batch.color_name} ${index + 1}` }))
const batchVideoItems = (product: AdminProduct, batch: ProductPropBatch) => (batch.videos || [])
  .map((video, index) => ({ id: video.id, url: api.apiUrl(video.url), alt: `${product.name} · ${batch.color_name} · ${index + 1}` }))
/* AI-generated photos and videos belong to each variant (shown apart from its own). */
const aiPhotoItems = (product: AdminProduct, batch: ProductPropBatch) => (batch.generated_photos || [])
  .map((photo, index) => ({ id: photo.id, url: api.apiUrl(photo.url), alt: `${product.name} · ${batch.color_name} · AI ${index + 1}` }))
const aiVideoItems = (product: AdminProduct, batch: ProductPropBatch) => (batch.generated_videos || [])
  .map((video, index) => ({ id: video.id, url: api.apiUrl(video.url), alt: `${product.name} · ${batch.color_name} · AI ${index + 1}` }))
const totalUnits = (product: AdminProduct) =>
  product.total_quantity ?? (product.product_props || []).reduce((sum, batch) => sum + (batch.quantity || 0), 0)

/* Loading -------------------------------------------------------------------------------------- */

async function loadProducts(isRefresh = false): Promise<void> {
  const ticket = ++requestId
  if (isRefresh) refreshing.value = true
  else loading.value = true
  error.value = ''
  try {
    const result: AdminProductsResponse = await api.getProducts({
      search: search.value, stockStatus: stockFilter.value, limit: pageSize, offset: page.value * pageSize
    })
    if (ticket !== requestId) return
    if (!result.items.length && page.value > 0) {
      page.value = Math.max(0, Math.ceil((result.total ?? 0) / pageSize) - 1)
      return await loadProducts(isRefresh)
    }
    if (selectedId.value && !result.items.some(item => item.id === selectedId.value)) {
      selectedId.value = null
      activeTab.value = 'products'
    }
    products.value = result.items
    void importBadges.load(result.items.map(item => item.id))
    total.value = result.total ?? null
    hasMore.value = result.has_more

  } catch (cause) {
    if (ticket !== requestId) return
    activeTab.value = 'products'
    error.value = cause instanceof Error ? cause.message : t('productsLoadFailed')
  } finally {
    if (ticket === requestId) {
      loading.value = false
      refreshing.value = false
    }
  }
}

/** New / Updated badges (a store import saved the product), until this person opens it. */
const importBadges = useImportBadges()
const origin = (code: string) => /^[a-z]{2}$/i.test(code) ? new Intl.DisplayNames(locale.value, { type: 'region' }).of(code) : code
const product = computed(() => products.value.find(p => p.id === selectedId.value) ?? products.value[0])
type InventoryTab = 'products' | 'variants'
const activeTab = ref<InventoryTab>('products')
const tabBar = ref<HTMLElement>()
function switchTab(tab: InventoryTab, focus = false) {
  if (tab === 'variants' && (!product.value || loading.value || error.value)) return
  activeTab.value = tab
  if (tab === 'variants' && product.value && selectedId.value !== product.value.id) {
    selectedId.value = product.value.id
    void importBadges.seen(product.value.id)
  }
  if (focus) nextTick(() => {
    tabBar.value?.querySelector<HTMLElement>('[aria-selected="true"]')?.focus({ preventScroll: true })
    tabBar.value?.scrollIntoView({ block: 'nearest' })
  })
}
function onTabKey(event: KeyboardEvent) {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  const target = event.key === 'Home' ? 'products' : event.key === 'End' ? 'variants'
    : activeTab.value === 'products' ? 'variants' : 'products'
  switchTab(target, true)
}
const view = ref<'variants' | 'info'>('variants')
const variantId = ref('')
const query = ref('')
const availability = ref('')
const ascending = ref(false)
const detail = ref<HTMLElement>()

const variants = computed(() => product.value?.product_props || [])
const batch = computed(() => variants.value.find(v => v.id === variantId.value))
const title = (item: AdminProduct) => locale.value === 'ar' && item.name_ar ? item.name_ar : item.name
const variantTitle = (v: ProductPropBatch) => [v.color_name, v.style, v.size, v.label, v.shape, v.material, v.set_of ? '× ' + v.set_of : ''].filter(Boolean).join(' · ') || t('invVariant')
const matches = computed(() => {
  const term = query.value.trim().toLowerCase()
  const result = variants.value.filter(v => {
    if (availability.value && (v.quantity > 0 ? 'in_stock' : 'sold_out') !== availability.value) return false
    return !term || [variantTitle(v), v.fn_sku, v.barcode, v.sku, v.color_hex,
      ...(v.merchant_skus || []).flatMap(m => [m.sku, m.merchant_name])].some(s => s?.toLowerCase().includes(term))
  })
  return ascending.value ? result.sort((a, b) => a.quantity - b.quantity) : result
})
function resetVariants() {
  variantId.value = query.value = availability.value = ''
  ascending.value = false
  view.value = 'variants'
}
watch(() => product.value?.id, resetVariants, { flush: 'sync' })
function choose(id: string) {
  if (id !== product.value?.id) resetVariants()
  selectedId.value = id
  view.value = 'variants'
  variantId.value = ''
  void importBadges.seen(id)
  switchTab('variants', true)
  nextTick(() => { if (detail.value) detail.value.scrollTop = 0 })
}
function show(next: 'variants' | 'info') {
  view.value = next
  variantId.value = ''
}
function inspect(id: string) {
  variantId.value = id
  nextTick(() => detail.value?.querySelector<HTMLElement>('.back-variants')?.focus())
}
function returnToList() {
  const id = variantId.value
  variantId.value = ''
  nextTick(() => detail.value?.querySelector<HTMLElement>(`[data-variant="${id}"]`)?.focus())
}

function changePage(next: number) {
  page.value = total.value === null ? Math.max(0, next) : Math.max(0, Math.min(totalPages.value - 1, next))
  void loadProducts()
}

function clearFilters() {
  search.value = ''
  stockFilter.value = ''
}

/** Replace one product in place (after a page action) without reloading the list. */
function replaceProduct(updated: AdminProduct) {
  const index = products.value.findIndex(item => item.id === updated.id)
  if (index >= 0) products.value.splice(index, 1, updated)
}

/** Reload the list and keep the open product open. */
async function reload(focusId?: string) {
  await loadProducts(true)
  if (focusId && products.value.some(item => item.id === focusId)) {
    choose(focusId)
  }
}

defineExpose({ reload, replaceProduct })

watch(search, () => {
  if (!filtersRestored) return
  clearTimeout(searchTimer)
  requestId++
  refreshing.value = true
  searchTimer = setTimeout(() => {
    page.value = 0
    void loadProducts()
  }, 280)
})

watch(stockFilter, () => {
  if (!filtersRestored) return
  clearTimeout(searchTimer)
  page.value = 0
  void loadProducts()
})

watch(() => route.query.product, value => {
  if (typeof value === 'string' && products.value.some(item => item.id === value)) choose(value)
})

// The search and filter survive a refresh (auto-save); they never reach the database.
const filtersDraft = useAutosave(props.draftKey, () => ({ search: search.value, stockFilter: stockFilter.value }), saved => {
  search.value = typeof saved.search === 'string' ? saved.search : ''
  stockFilter.value = ['in_stock', 'sold_out'].includes(saved.stockFilter) ? saved.stockFilter : ''
})

const onProductsChanged = () => void reload()

onMounted(async () => {
  window.addEventListener('aiwarehouse:products-changed', onProductsChanged)
  await filtersDraft.ready // the first request already uses the saved search/filter
  if (typeof route.query.search === 'string') search.value = route.query.search // a link to one product (a dealer's page)
  if (route.query.product) stockFilter.value = ''
  await nextTick()
  filtersRestored = true
  await loadProducts()
  const requested = typeof route.query.product === 'string' ? route.query.product : null
  if (requested && products.value.some(item => item.id === requested)) choose(requested)
})

onBeforeUnmount(() => {
  requestId++
  clearTimeout(searchTimer)
  window.removeEventListener('aiwarehouse:products-changed', onProductsChanged)
})
</script>

<template>
  <div class="workspace">
    <div class="inventory-tabs" ref="tabBar" role="tablist" :aria-label="t('navProductInventory')" @keydown="onTabKey">
      <button id="products-tab" type="button" role="tab" aria-controls="products-panel"
        :aria-selected="activeTab === 'products'" :tabindex="activeTab === 'products' ? 0 : -1" @click="switchTab('products')">
        <Package :size="21"/>{{ t('products') }}<span v-if="total !== null" class="count">{{ formatNumber(total) }}</span>
      </button>
      <button id="variants-tab" type="button" role="tab" aria-controls="variants-panel"
        :disabled="!product || loading || !!error" :aria-selected="activeTab === 'variants'" :tabindex="activeTab === 'variants' ? 0 : -1"
        @click="switchTab('variants')">
        <Layers :size="21"/>{{ t('variants') }}<span v-if="product" class="count">{{ formatNumber(variants.length) }}</span>
      </button>
    </div>
    <div id="products-panel" v-show="activeTab === 'products'" role="tabpanel" aria-labelledby="products-tab">
    <div class="toolbar">
      <div class="finder">
        <Search :size="19"/>
        <input v-model="search" :aria-label="t('searchProducts')" :placeholder="t('inventorySearch')">
        <button v-if="search" :aria-label="t('clearFilters')" @click.prevent="search = ''"><X :size="17"/></button>
      </div>
      <select v-model="stockFilter" :aria-label="t('filterStock')">
        <option value="">{{ t('allProducts') }}</option>
        <option value="in_stock">{{ t('inStockOption') }}</option>
        <option value="sold_out">{{ t('soldOutOption') }}</option>
      </select>
      <button class="icon" :disabled="loading || refreshing" :aria-label="t('refreshProducts')" :title="t('refreshProducts')" @click="loadProducts(true)">
        <RefreshCw :size="18" :class="{ spin: refreshing }"/>
      </button>
      <div class="actions"><slot name="overview-actions"/></div>
    </div>
    <div v-if="error" class="message" role="alert">{{ error }} <button @click="loadProducts(true)">{{ t('tryAgain') }}</button></div>
    <div v-else-if="loading" class="message" role="status"><LoaderCircle :size="24" class="spin"/>{{ t('loadingCatalog') }}</div>
    <div v-else-if="!product" class="message">
      <PackageOpen :size="32"/><strong>{{ t('noProducts') }}</strong>{{ t('trySearchOrFilter') }}
      <button @click="clearFilters">{{ t('clearFilters') }}</button>
    </div>

    <section v-else class="catalog pane" :aria-label="t('productCatalog')">
          <div class="product-columns product-head" aria-hidden="true">
            <span>{{ t('invProductTab') }}</span><span>{{ t('variants') }}</span>
            <span>{{ t('invTotalUnits') }}</span><span>{{ t('inventoryValueTitle') }}</span>
          </div>
          <div class="scroll">
            <button v-for="item in products" :key="item.id" class="item product-columns" :aria-current="item.id === selectedId"
              :aria-label="t('viewProductDetails') + ' ' + item.name" @click="choose(item.id)">
              <span class="item-name"><span class="product-thumb"><img v-if="productCover(item)" :src="api.apiUrl(productCover(item)!)" alt="" loading="lazy"><ImageIcon v-else :size="22"/></span>
              <span class="copy">
                <strong :title="title(item)"><bdi>{{ title(item) }}</bdi></strong>
                <small><bdi>{{ [item.brand, item.category].filter(Boolean).join(' · ') || item.sku }}</bdi></small>
                <small v-if="item.sku" dir="ltr">{{ item.sku }}</small>
                <small>
                <ImportBadge :kind="importBadges.productBadge(item.id)"/>
                </small>
              </span></span>
              <span class="item-count"><small>{{ t('variants') }}</small>{{ formatNumber(item.product_props?.length) }}</span>
              <span class="balance"><b :class="{ empty: !totalUnits(item) }">{{ totalUnits(item) ? formatNumber(totalUnits(item)) + ' ' + t('units') : t('soldOut') }}</b></span>
              <span class="item-value"><small>{{ t('inventoryValueTitle') }}</small>{{ formatInventoryValue(item) }}</span>
              <ChevronRight class="rtl-flip" :size="20"/>
            </button>
          </div>
          <footer v-if="!loading && !error && products.length > 0" class="paging">
            <span v-if="total !== null">
              {{ t('showing') }} <strong>{{ rangeStart }}–{{ rangeEnd }}</strong> {{ t('of') }} <strong>{{ total }}</strong> {{ t('productsUnit') }}
            </span>
            <span v-else>{{ t('showing') }} <strong>{{ products.length }}</strong> {{ t('productsUnit') }}</span>

            <div>
              <button type="button" :disabled="page === 0" :aria-label="t('previousPage')" :title="t('previousPage')" @click="changePage(page - 1)">
                <ChevronLeft :size="16" class="rtl-flip" />
              </button>
              <span v-if="total !== null">{{ t('page') }} {{ page + 1 }} {{ t('of') }} {{ totalPages }}</span>
              <span v-else>{{ t('page') }} {{ page + 1 }}</span>
              <button
                type="button"
                :disabled="total !== null ? page + 1 >= totalPages : !hasMore"
                :aria-label="t('nextPage')"
                :title="t('nextPage')"
                @click="changePage(page + 1)"
              >
                <ChevronRight :size="16" class="rtl-flip" />
              </button>
            </div>
          </footer>
        </section>
    </div>
    <div id="variants-panel" v-show="activeTab === 'variants'" role="tabpanel" aria-labelledby="variants-tab">
        <section v-if="product" ref="detail" class="record pane" :class="{ 'showing-details': view === 'info' }" tabindex="-1" :aria-label="batch ? variantTitle(batch) : title(product)">
          <template v-if="!batch">
            <div class="identity">
              <div class="intro">
                <small><bdi>{{ [product.brand, product.category].filter(Boolean).join(' · ') }}</bdi></small>
                <h2 dir="auto">{{ title(product) }}</h2>
                <div class="meta"><code dir="ltr">{{ product.sku || product.id.slice(0,8) }}</code>
                  <span class="catalog-status">{{ t({ draft: 'statusDraft', in_stock: 'statusInStock', out_of_stock: 'statusOutOfStock' }[product.status] || product.status) }}</span>
                  <span v-if="product.fn_sku" class="detail-fn-sku">{{ t('invFnSku') }} <bdi>{{ product.fn_sku }}</bdi></span>
                </div>
              </div>
              <div class="actions"><slot name="product-actions" :product="product"/><slot name="row-actions" :product="product"/></div>
            </div>
            <dl class="stats">
              <div><dt>{{ t('invTotalUnits') }}</dt><dd>{{ formatNumber(totalUnits(product)) }}</dd></div>
              <div><dt>{{ t('inventoryValueTitle') }}</dt><dd>{{ formatInventoryValue(product) }}</dd></div>
              <div><dt>{{ t('avgPrice') }}</dt><dd>{{ averageBatchPrice(product) }}</dd></div>
            </dl>
            <div class="variant-heading">
              <h3>{{ view === 'info' ? t('inventoryRecord') : t('productBatches') }}
                <span v-if="view === 'variants'" class="count">{{ query || availability ? formatNumber(matches.length) + ' / ' : '' }}{{ formatNumber(variants.length) }}</span>
              </h3>
              <button v-if="view === 'variants'" class="info-toggle" @click="show('info')">{{ t('inventoryRecord') }}</button>
              <button v-else class="info-toggle" @click="show('variants')">{{ t('productBatches') }}</button>
            </div>
          </template>
          <template v-if="view === 'variants'">
            <div v-show="!batch" class="comparison" :key="product.id">
              <div v-if="variants.length" class="tools">
                <div class="finder"><Search :size="17"/><input v-model="query" type="search" :aria-label="t('variantLookup')" :placeholder="t('variantLookup')"></div>
                <select v-model="availability" :aria-label="t('variantStock')">
                  <option value="">{{ t('variantStock') }}</option>
                  <option value="in_stock">{{ t('inStockOption') }}</option>
                  <option value="sold_out">{{ t('soldOutOption') }}</option>
                </select>
                <button class="icon" :aria-pressed="ascending" :aria-label="t('fewestUnits')" :title="t('fewestUnits')" @click="ascending = !ascending"><ArrowUpNarrowWide :size="19"/></button>
              </div>
              <div v-if="matches.length" class="scroll">
                <div class="columns"><span>{{ t('invVariant') }}</span><span>{{ t('inventoryVariantPrice') }}</span><span>{{ t('invQuantity') }}</span></div>
                <button v-for="v in matches" :key="v.id" class="variant columns" :data-variant="v.id" @click="inspect(v.id)">
                  <span class="variant-name">
                    <span class="swatch" :style="{ '--color': v.color_hex }">
                      <img v-if="v.photo_url || v.photos?.length" :src="api.apiUrl(v.photo_url || v.photos![0]!.url)" loading="lazy" alt="">
                    </span>
                    <span class="copy">
                      <strong><bdi>{{ variantTitle(v) }}</bdi></strong>
                      <small><bdi>{{ v.merchant_skus?.[0]?.sku || v.fn_sku || v.sku || v.barcode }}</bdi></small>
                      <ImportBadge :kind="importBadges.variantBadge(product.id, v.id)"/>
                    </span>
                  </span>
                  <span>{{ formatMoney(v.price, v.currency) }}</span>
                  <span><b :class="{ empty: !v.quantity }">{{ v.quantity ? formatNumber(v.quantity) : t('soldOut') }}</b><ChevronRight :size="16" class="rtl-flip"/></span>
                </button>
              </div>
              <div v-else class="message">
                {{ variants.length ? t('autocompleteNoMatches') : t('noProductBatches') }}
                <button v-if="variants.length" @click="resetVariants">{{ t('clearFilters') }}</button>
              </div>
            </div>
            <article v-if="batch" :key="batch.id" class="sheet variant-sheet" @keydown.esc="returnToList">
              <button class="back-variants" @click="returnToList"><ArrowLeft :size="18" class="rtl-flip"/>{{ t('productBatches') }}</button>
              <h3><bdi>{{ variantTitle(batch) }}</bdi> · {{ formatNumber(batch.quantity) }} {{ t('units') }}</h3>
              <dl class="variant-prices">
                <div><dt>{{ t('inventoryVariantPrice') }}</dt><dd><bdi>{{ formatMoney(batch.price, batch.currency) }}</bdi></dd></div>
                <div><dt>{{ t('inventoryAveragePrice') }}</dt><dd><bdi>{{ batch.avg_price == null ? '—' : formatMoney(batch.avg_price, batch.currency) }}</bdi></dd></div>
              </dl>
              <USeparator />
              <div class="product-batch-meta">
                <span><bdi>{{ batch.color_name }}</bdi> · {{ batch.color_hex }}</span>
                <span>{{ formatDate(batch.created_at) }}</span>
              </div>
              <!-- Optional: style and size (beside the colour) and the FN SKU. -->
              <dl v-if="batch.shape || batch.material || batch.style || batch.size || batch.fn_sku || storeLink(batch)" class="product-batch-facts">
                <div v-if="batch.shape"><dt>{{ t('invShape') }}</dt><dd>{{ batch.shape }}</dd></div>
                <div v-if="batch.material"><dt>{{ t('invMaterial') }}</dt><dd>{{ batch.material }}</dd></div>
                <div v-if="batch.style"><dt>{{ t('invStyle') }}</dt><dd><bdi>{{ batch.style }}</bdi></dd></div>
                <div v-if="batch.size"><dt>{{ t('invSize') }}</dt><dd><bdi>{{ batch.size }}</bdi></dd></div>
                <div v-if="batch.fn_sku"><dt>{{ t('invFnSku') }}</dt><dd><code dir="ltr">{{ batch.fn_sku }}</code></dd></div>
                <!-- Imported with Add store: the variant's page in that store. -->
                <div v-if="storeLink(batch)">
                  <dt>{{ t('variantStorePage') }}</dt>
                  <dd><a class="product-batch-link" :href="storeLink(batch)" target="_blank" rel="noopener noreferrer" :title="storeLink(batch)" @click.stop><ExternalLink :size="12" /><bdi dir="ltr">{{ storeHost(batch) }}</bdi></a></dd>
                </div>
              </dl>

              <!-- Photos and videos -->
              <template v-if="batch.photo_url || batchPhotoItems(product, batch).length || batchVideoItems(product, batch).length">
                <USeparator />
                <div class="product-batch-media">
                  <MediaAlbum
                    v-if="batchPhotoItems(product, batch).length > 1" :items="batchPhotoItems(product, batch)"
                    :label="`${product.name} · ${batch.color_name}`" :size="96"
                  />
                  <img
                    v-else-if="batch.photo_url || batch.photos?.length"
                    v-lightbox="`product-${product.id}`"
                    class="product-batch-photo"
                    :src="api.apiUrl(batch.photo_url || batch.photos![0]!.url)"
                    :alt="`${product.name} · ${batch.color_name}`"
                    loading="lazy"
                  >
                  <MediaAlbum
                    v-if="batchVideoItems(product, batch).length" kind="video" :items="batchVideoItems(product, batch)"
                    :label="`${product.name} · ${batch.color_name} · ${t('invVideos')}`" :size="96"
                  />
                </div>
              </template>
              <!-- AI photos and videos -->
              <template v-if="aiPhotoItems(product, batch).length || aiVideoItems(product, batch).length">
                <USeparator />
                <div class="product-batch-ai">
                  <span class="detail-block-title"><Sparkles :size="14" />{{ t('variantAiMedia') }}</span>
                  <div class="product-batch-media">
                    <MediaAlbum v-if="aiPhotoItems(product, batch).length" :items="aiPhotoItems(product, batch)" :label="`${batch.color_name} · ${t('generatedImages')}`" :size="80" />
                    <MediaAlbum v-if="aiVideoItems(product, batch).length" kind="video" :items="aiVideoItems(product, batch)" :label="`${batch.color_name} · ${t('generatedVideos')}`" :size="80" />
                  </div>
                </div>
              </template>

              <template v-if="batch.merchant_skus?.length">
                <USeparator />
                <ul class="product-batch-skus" :aria-label="t('invMerchantSkus')">
                  <li v-for="entry in batch.merchant_skus" :key="entry.id || entry.sku">
                    <Tag :size="12" />
                    <code dir="ltr">{{ entry.sku }}</code>
                    <bdi>{{ entry.merchant_name || entry.merchant_id }}</bdi>
                  </li>
                </ul>
              </template>

              <!-- Every variant has its own CODE-128 barcode, created with the variant (the image is drawn on first request). -->
              <template v-if="batch.barcode && batch.barcode_image">
                <USeparator />
                <div class="product-batch-barcode">
                  <span class="product-batch-barcode-art">
                    <img :src="api.apiUrl(batch.barcode_image)" :alt="`${t('barcode')} ${batch.barcode}`" loading="lazy">
                  </span>
                  <span class="product-batch-barcode-copy">
                    <small>{{ t('barcode') }}</small>
                    <code dir="ltr">{{ batch.barcode }}</code>
                    <a class="variant-download" :href="api.apiUrl(batch.barcode_image + '?download=true')" :download="batch.barcode + '.svg'">
                      <Download :size="16" />{{ t('downloadBarcode') }}
                    </a>
                  </span>
                </div>
              </template>

              <template v-if="batch.description_ar || batch.description_en">
                <USeparator />
                <div class="product-batch-descriptions">
                  <p v-if="batch.description_ar" class="product-batch-description" lang="ar" dir="rtl">{{ batch.description_ar }}</p>
                  <p v-if="batch.description_en" class="product-batch-description" lang="en" dir="ltr">{{ batch.description_en }}</p>
                </div>
              </template>

              <USeparator />
              <div class="product-batch-total">
                <span>{{ t('inventoryValueTitle') }}</span>
                <strong>{{ formatBatchTotal(batch) }}</strong>
              </div>

              <USeparator />
              <div class="product-batch-merchants">
                <span v-for="allocation in batch.merchant_stocks || []" :key="allocation.merchant_id">
                  <bdi>{{ allocation.merchant_name || allocation.merchant_id }}</bdi>: {{ formatNumber(allocation.quantity) }}
                </span>
                <span v-if="(batch.unassigned_quantity ?? 0) > 0">
                  {{ t('unassignedQuantity') }}: {{ formatNumber(batch.unassigned_quantity) }}
                </span>
                <span v-if="!batch.merchant_stocks?.length && !(batch.unassigned_quantity ?? batch.quantity)">
                  {{ t('noMerchantStock') }}
                </span>
              </div>
            </article>
          </template>
          <section v-else class="sheet product-details">
            <USeparator />
            <p class="extra-average">{{ t('avgPrice') }} · {{ averageBatchPrice(product) }}</p>
            <template v-if="product.name_ar && product.name_ar !== product.name">
              <h3 class="alternate-title" dir="auto">{{ locale === 'ar' ? product.name : product.name_ar }}</h3>
              <USeparator />
            </template>
            <dl class="facts">
              <div v-if="product.manufacturer_name"><dt>{{ t('invManufacturer') }}</dt><dd>{{ product.manufacturer_name }}</dd></div>
              <div v-if="product.subcategory_name"><dt>{{ t('invSubcategory') }}</dt><dd>{{ product.subcategory_name }}</dd></div>
              <template v-for="field in measurements" :key="field">
                <div v-if="product[field]">
                  <dt>{{ t(field.startsWith('product') ? 'dimProduct' : 'dimPackaging') }} · {{ t('dim_' + field.split('_')[1]) }}</dt>
                  <dd><bdi>{{ product[field] }} {{ product[unitKey(field)] }}</bdi></dd>
                </div>
              </template>
              <div v-if="product.units_per_carton"><dt>{{ t('dimCarton') }}</dt><dd>{{ product.units_per_carton }}</dd></div>
              <div v-if="product.packaging_type"><dt>{{ t('dimType') }}</dt><dd>{{ t('dim_' + product.packaging_type) }}</dd></div>
              <div v-if="product.fragile != null"><dt>{{ t('dimFragile') }}</dt><dd>{{ t(product.fragile ? 'dimYes' : 'dimNo') }}</dd></div>
              <div v-if="product.finish_type"><dt>{{ t('invFinish') }}</dt><dd>{{ product.finish_type }}</dd></div>
              <div v-if="product.country_of_origin"><dt>{{ t('invOrigin') }}</dt><dd>{{ origin(product.country_of_origin) }}</dd></div>
              <div><dt>{{ t('photos') }}</dt><dd>{{ photoCount(product) }}</dd></div>
            </dl>
            <USeparator />
            <h3>{{ t('productDescription') }}</h3>
            <template v-if="product.description_ar || product.description_en">
              <section v-if="product.description_ar" class="bilingual-description bilingual-description-ar" lang="ar" dir="rtl">
                <strong>الوصف بالعربية</strong>
                <p>{{ product.description_ar }}</p>
              </section>
              <USeparator v-if="product.description_ar && product.description_en" />
              <section v-if="product.description_en" class="bilingual-description bilingual-description-en" lang="en" dir="ltr">
                <strong>English description</strong>
                <p>{{ product.description_en }}</p>
              </section>
            </template>
            <p v-else dir="auto">{{ t('noDescription') }}</p>
            <USeparator />
            <section class="barcode-section">
              <div class="detail-block-title"><Barcode :size="15" />{{ t('barcode') }}</div>
              <div v-if="product.barcode" class="barcode-card">
                <div class="barcode-art"><img :src="api.barcodePreviewUrl(product.id)" :alt="`Barcode ${product.barcode}`"></div>
                <div class="barcode-copy">
                  <strong>{{ product.barcode }}</strong>
                  <small>{{ product.barcode_format || 'Barcode' }}</small>
                </div>
                <a :href="api.barcodeDownloadUrl(product.id)" :download="`barcode-${product.barcode}.svg`">
                  <Download :size="14" />{{ t('downloadBarcode') }}
                </a>
              </div>
              <div v-else class="no-media">{{ t('barcodeMissing') }}</div>
            </section>
          </section>
        </section>
    </div>
  </div>
</template>

<style scoped>
.workspace {
  container: workspace / inline-size;
  color:var(--text);
  font-size:15px;
  line-height:1.5;
  font-variant-numeric:tabular-nums;
  --rule:1px solid var(--line);
}
button{appearance:none;background:transparent;border:0;color:inherit;padding:0;font:inherit}
.workspace :is(button,select){cursor:pointer;font-family:inherit}
.workspace button:disabled{opacity:.4;cursor:default}
.workspace :is(button,select):focus-visible,.finder:focus-within{outline:2px solid var(--accent);outline-offset:-2px}
.toolbar,.tools,.actions,.finder,.icon,.balance,.meta,.paging,.paging>div,.variant-name,.back-variants {
  display:flex;align-items:center;gap:10px;
}
.toolbar{margin-bottom:20px;flex-wrap:wrap}
.finder,select,.icon,.paging button{
  background:var(--panel);border:var(--rule);border-radius:11px;min-height:46px;padding:0 14px;color:var(--text);font-size:14px;
}
.finder{flex:1;min-width:0;color:var(--muted)}
.finder input{color:var(--text);background:transparent!important;min-width:0;width:100%;border:0!important;outline:none!important;box-shadow:none!important;padding:0;font:inherit}
.finder svg,.actions,.variant svg{flex:none}
.finder input::placeholder{color:var(--muted)}
.icon,.paging button{justify-content:center;width:46px;padding:0}
.toolbar .actions{margin-inline-start:8px}
.icon:hover,.icon[aria-pressed=true],.paging button:enabled:hover{color:var(--accent-text);background:var(--accent-soft)}
/* Each tab owns the full content width and keeps its scroll position while hidden. */
.inventory-tabs{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;padding:6px;border:var(--rule);border-radius:17px;background:var(--panel-2);margin-bottom:22px}
.inventory-tabs button{display:flex;align-items:center;justify-content:center;gap:12px;min-height:62px;border:1px solid transparent;border-radius:12px;font-size:18px;font-weight:750;color:var(--muted)}
.inventory-tabs button:enabled:hover{background:var(--panel)}
.inventory-tabs button[aria-selected=true]{background:var(--panel);color:var(--accent-text);border-color:var(--accent-border);box-shadow:inset 0 -3px var(--accent),var(--shadow-sm)}
.inventory-tabs [aria-selected=true] .count{background:var(--accent);color:var(--accent-contrast)}
.catalog .scroll{max-height:max(72dvh,calc(100dvh - 245px));flex:auto}
.product-columns{display:grid;grid-template-columns:minmax(0,1fr) 12% 17% 21% 22px;align-items:center;gap:14px;width:100%;text-align:start;padding:19px 24px;border-inline-start:4px solid transparent}
.product-head{background:var(--panel-2);font-weight:700;color:var(--muted);font-size:14px;border-bottom:var(--rule)}
.item{border-bottom:var(--rule);font-weight:650;overflow-wrap:anywhere}
.item-name{display:flex;gap:18px;align-items:center;min-width:0}
.item-count small,.item-value small{display:none}
.item .copy small{font-weight:500}
.item>svg{color:var(--accent-text)}
.variant-heading{display:flex;align-items:center;justify-content:space-between;gap:14px;padding:18px var(--pad) 0;flex-wrap:wrap}
.variant-heading h3{display:flex;align-items:center;gap:10px}
.info-toggle{font-weight:700;color:var(--accent-text);min-height:40px;background:var(--accent-soft);border-radius:10px;padding:8px 15px}
@container catalog (max-width:760px){
  .product-head{display:none}
  .item{grid-template-columns:auto 1fr 22px;gap:12px 20px;padding:18px}
  .item-name{grid-column:1/3;gap:12px}
  .item>svg{grid-area:1/3}
  .item-count small,.item-value small{display:inline;margin-inline-end:8px}
  .item-value{grid-column:1/-1}
}
@container workspace (max-width:520px){
  .inventory-tabs{padding:4px;gap:4px}
  .inventory-tabs button{font-size:15px;gap:6px;min-height:54px}
  .inventory-tabs svg{display:none}
  .inventory-tabs .count{padding:2px 6px}
}
.pane{background:var(--panel);border:var(--rule);border-radius:18px;display:flex;flex-direction:column;width:100%;min-width:0;overflow:hidden;box-shadow:var(--shadow-sm)}
.catalog{container:catalog / inline-size}
.back-variants,.message button,.sheet a{color:var(--accent-text)}
h2,h3{font-size:18px;font-weight:800;margin:0;line-height:1.35}
.count{background:var(--accent-soft);color:var(--accent-text);padding:3px 10px;border-radius:9px;font-size:14px;font-weight:750}
.scroll,.sheet{overflow:auto;min-height:0;flex:1;scrollbar-width:thin}
.item:hover,.variant:hover{background:var(--panel-2)}
.item[aria-current=true]{background:var(--accent-soft);border-inline-start-color:var(--accent)}
.product-thumb,.swatch{position:relative;flex:none;display:grid;place-items:center;width:60px;height:60px;background:var(--panel-2);border:var(--rule);border-radius:13px;color:var(--muted)}
.product-thumb img,.swatch img{width:100%;height:100%;min-height:0;object-fit:cover;border-radius:inherit}
.copy{display:grid;gap:4px;min-width:0;overflow-wrap:anywhere}
.copy strong{font-weight:750;font-size:16px;line-height:1.42;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
small,.balance,.paging,.meta,dt,.product-batch-meta{color:var(--muted);font-size:13.5px}
.balance,.meta,.paging{flex-wrap:wrap}
.balance{gap:6px 13px;margin-top:3px}
.balance b,.variant b{color:var(--success);font-weight:800}
.balance b:before{content:"";display:inline-block;background:currentColor;border-radius:50%;width:7px;height:7px;margin-inline-end:6px}
.workspace b.empty{color:var(--danger)}
.paging{padding:12px 16px;border-top:var(--rule);justify-content:space-between}
.paging button{min-height:36px;width:36px;display:grid;place-items:center}
@container catalog (max-width:410px){
  .paging>div span{display:none}
  .item{padding:16px 13px;gap:12px}
  .product-thumb{width:49px;height:49px}
}
.record{height:max(680px,calc(100dvh - 315px));container:record / inline-size;--pad:clamp(18px,2vw,32px);outline:0;overflow-y:auto}
.identity{display:flex;align-items:flex-start;justify-content:space-between;gap:16px;padding:var(--pad);overflow-wrap:anywhere}
.intro{min-width:0}
.item-name .copy strong{font-size:15px;font-weight:550}
.intro h2,.alternate-title{font-size:17px;font-weight:550;line-height:1.45}
.intro h2{margin:5px 0 10px;max-height:4.1em;overflow:auto}
.intro small{font-size:14px;font-weight:700;color:var(--accent-text)}
.catalog-status{border-inline-start:var(--rule);padding-inline-start:12px}
.stats{display:grid;grid-template-columns:auto 1fr 1fr;gap:16px;margin:0 var(--pad);background:var(--panel-2);border:var(--rule);border-radius:14px;padding:16px 20px}
.stats div+div{border-inline-start:var(--rule);padding-inline-start:16px}
dt{font-weight:600}
dd{margin:4px 0 0;font-weight:750;overflow-wrap:anywhere}
.stats dd{font-size:clamp(16px,3cqw,21px)}
.comparison{display:flex;flex-direction:column;min-height:215px;flex:1}
.tools{padding:17px var(--pad);flex-wrap:wrap}
.tools :is(.icon,select,.finder){min-height:42px}
.tools .icon{width:42px}
.columns{display:grid;grid-template-columns:minmax(0,1fr) 24% 20%;gap:12px;align-items:center;padding:10px var(--pad);text-align:start;font-size:13px;font-weight:700}
div.columns{background:var(--panel-2);position:sticky;top:0;z-index:1;color:var(--muted)}
.columns>span:not(:first-child){display:flex;align-items:center;justify-content:flex-end;text-align:end;gap:8px}
.variant{width:100%;padding-block:17px;border-bottom:var(--rule);font-size:15px;font-weight:650;overflow-wrap:anywhere}
.variant-name{min-width:0;gap:13px}
.variant strong{display:block;font-size:15px}
.variant b{padding:4px 11px;background:color-mix(in srgb,currentColor 10%, transparent);border-radius:9px}
.swatch{width:44px;height:44px;border-radius:10px}
.swatch:after{content:"";position:absolute;bottom:-3px;inset-inline-end:-4px;background:var(--color);border:2px solid var(--panel);border-radius:100%;width:18px;height:18px;box-shadow:0 0 0 1px var(--line)}
.swatch:empty{background:var(--color)}
.swatch:empty:after{display:none}
.sheet{padding:var(--pad);min-height:250px;overflow-wrap:anywhere}
.record .variant-sheet{flex:1 1 0;width:100%;min-height:0;box-sizing:border-box;padding-top:0}
.variant-sheet .back-variants{position:sticky;top:0;z-index:2;display:flex;width:100%;min-height:56px;background:var(--panel);border-bottom:var(--rule)}
.variant-prices{display:flex;flex-wrap:wrap;gap:14px 40px}
.variant-prices dt,.product-batch-barcode-copy small{color:var(--muted);font-size:14px}
.variant-prices dd{margin:4px 0 0;font-weight:600;font-variant-numeric:tabular-nums}
.variant-sheet .variant-download{width:fit-content;color:var(--accent);font-size:14px;min-height:42px}
.variant-download:hover{text-decoration:underline}
.record.showing-details{height:auto;overflow:visible}
.showing-details .product-details{flex:none;min-height:0;overflow:visible;padding-top:16px}
.product-details .bilingual-description p{margin-top:10px}
.product-details .barcode-card{margin-top:10px}
.sheet :deep([data-slot="border"]){border-color:var(--line)}
.variant-sheet h3{font-size:17px;font-weight:600;line-height:1.45}
.sheet>*+*{margin-top:18px}
.sheet p{line-height:1.75;white-space:pre-line}
.sheet a,.detail-block-title,.product-batch-skus li,.back,.back-variants{display:inline-flex;align-items:center;gap:8px;font-weight:700;min-height:36px}
.facts,.product-batch-facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:16px}
.product-batch-media,.product-batch-barcode,.barcode-card,.product-batch-merchants,.product-batch-meta,.product-batch-total,.product-batch-skus{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
.product-batch-skus,.product-batch-merchants,.product-batch-total{background:var(--panel-2);padding:15px;border-radius:12px}
.product-batch-barcode-copy,.barcode-copy{display:grid}
.product-batch-barcode img,.barcode-art img{width:190px;background:white;padding:6px;border-radius:7px}
.product-batch-photo{height:125px;border-radius:12px}
.message{display:grid;place-items:center;align-content:center;gap:14px;padding:35px 18px;text-align:center}
.spin{animation:spin 1s infinite linear}
@keyframes spin{to{transform:rotate(360deg)}}
.extra-average{display:none}
@container workspace (max-width:740px){
  .toolbar .finder{flex-basis:100%}
  .toolbar .actions{margin-inline-start:auto;flex-wrap:wrap}
  .toolbar select{flex:1}
}
@container workspace (max-width:520px){
  .toolbar .actions{width:100%}
  .toolbar .actions :deep(button){flex:1;padding:0 5px;font-size:13px}
}
@container record (max-width:550px){
  .identity{flex-direction:column;gap:12px;padding:15px}
  .intro h2,.alternate-title{font-size:16px}
  .intro h2{margin:3px 0 5px}
  .stats{padding:12px;gap:10px;margin:0 14px;grid-template-columns:auto 1fr}
  .stats div+div{padding-inline-start:10px}
  .stats div:last-child{display:none}
  .extra-average{display:block}
  .tools,.columns{padding-inline:14px}
  .tools{padding-block:12px;gap:8px}
  .tools .finder{flex-basis:100%}
  .tools select{flex:1;min-width:0}
  .columns{grid-template-columns:1fr auto;gap:6px}
  div.columns{display:none}
  .variant-name{grid-column:1;grid-row:1/3}
  .variant>span:nth-child(2){font-size:13px}
  .variant>span:not(:first-child){max-width:33cqw}
  .record .comparison{min-height:330px}
  .sheet{min-height:300px}
}
@media (max-height:820px){
  .identity{padding-block:16px}
  .stats{padding-block:10px}
  .tools{padding-block:12px}
}
</style>
