<script setup lang="ts">
/** The inventory page supplies write actions. The list and variant inspector share a single product response. */
import { computed, h, onBeforeUnmount, onMounted, nextTick, ref, watch, type FunctionalComponent } from 'vue'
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

/** Short parts (a colour, a size, a brand…) joined with " · " in the page's direction, each one isolated: an Arabic
 *  colour beside English sizes keeps its place ("بيج · Foldable · S") in English and in Arabic. */
const Joined: FunctionalComponent<{ parts: Array<string | null | undefined> }> = ({ parts }) =>
  parts.filter(Boolean).flatMap((part, index) => index ? [' · ', h('bdi', part!)] : [h('bdi', part!)])
Joined.props = ['parts']

/** Each product's colours in the list: one dot per colour (the first six), hollow when that colour is sold out. */
const palettes = computed(() => new Map(products.value.map(item => {
  const colours = new Map<string, boolean>()
  for (const variant of item.product_props || []) {
    const hex = (variant.color_hex || '').toLowerCase()
    if (/^#[0-9a-f]{3,8}$/.test(hex)) colours.set(hex, colours.get(hex) || variant.quantity > 0)
  }
  const dots = [...colours].map(([hex, stocked]) => ({ hex, stocked }))
  return [item.id, { dots: dots.slice(0, 6), more: Math.max(0, dots.length - 6) }] as const
})))
const paletteOf = (id: string) => palettes.value.get(id) ?? { dots: [], more: 0 }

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
const root = ref<HTMLElement>()
/* The page itself scrolls (no panes with scrollbars of their own): each tab comes back where it was left, while a
   product opened from the list, or the tab that is already open, starts at the top of the tabs. Instant, not the
   page's smooth scrolling: the content has already changed under it. */
const scrollMemory: Partial<Record<InventoryTab, number>> = {}
/** Bring the element's top just under the sticky bars (its scroll-margin-top), only when the page is scrolled past it. */
function revealTop(element = root.value) {
  if (!element) return
  if (element.getBoundingClientRect().top < (parseFloat(getComputedStyle(element).scrollMarginTop) || 0)) {
    element.scrollIntoView({ block: 'start', behavior: 'instant' })
  }
}
function switchTab(tab: InventoryTab, focus = false) {
  if (tab === 'variants' && (!product.value || loading.value || error.value)) return
  const leaving = activeTab.value
  if (leaving !== tab) scrollMemory[leaving] = window.scrollY
  activeTab.value = tab
  if (tab === 'variants' && product.value && selectedId.value !== product.value.id) {
    selectedId.value = product.value.id
    void importBadges.seen(product.value.id)
  }
  nextTick(() => {
    if (focus) tabBar.value?.querySelector<HTMLElement>('[aria-selected="true"]')?.focus({ preventScroll: true })
    const saved = leaving === tab ? undefined : scrollMemory[tab]
    if (saved === undefined) revealTop()
    else window.scrollTo({ top: saved, behavior: 'instant' })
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
/** A variant's parts (its colour first), or "Variant" when it has none; shown with <Joined>, searched as one string. */
function variantParts(v: ProductPropBatch) {
  const parts = [v.color_name, v.style, v.size, v.label, v.shape, v.material, v.set_of ? '× ' + v.set_of : ''].filter(Boolean) as string[]
  return parts.length ? parts : [t('invVariant')]
}
const variantTitle = (v: ProductPropBatch) => variantParts(v).join(' · ')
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
  delete scrollMemory.variants // the product starts at its top
  switchTab('variants', true)
}
function show(next: 'variants' | 'info') {
  view.value = next
  variantId.value = ''
}
/** A variant opens in place of the list, at its top; going back returns to the same spot in the list. */
let listScroll = 0
function inspect(id: string) {
  listScroll = window.scrollY
  variantId.value = id
  nextTick(() => {
    revealTop(detail.value)
    detail.value?.querySelector<HTMLElement>('.back-variants')?.focus({ preventScroll: true })
  })
}
function returnToList() {
  const id = variantId.value
  variantId.value = ''
  nextTick(() => {
    window.scrollTo({ top: listScroll, behavior: 'instant' })
    detail.value?.querySelector<HTMLElement>(`[data-variant="${id}"]`)?.focus({ preventScroll: true })
  })
}

async function changePage(next: number) {
  page.value = total.value === null ? Math.max(0, next) : Math.max(0, Math.min(totalPages.value - 1, next))
  await loadProducts()
  revealTop() // the paging buttons are under the list: the new page starts at its first product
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
  <div ref="root" class="workspace">
    <div class="tabs-dock">
      <div class="inventory-tabs" ref="tabBar" role="tablist" :aria-label="t('navProductInventory')" @keydown="onTabKey">
        <button id="products-tab" type="button" role="tab" aria-controls="products-panel"
          :aria-selected="activeTab === 'products'" :tabindex="activeTab === 'products' ? 0 : -1" @click="switchTab('products')">
          <Package :size="18"/>{{ t('products') }}<span v-if="total !== null" class="count">{{ formatNumber(total) }}</span>
        </button>
        <button id="variants-tab" type="button" role="tab" aria-controls="variants-panel"
          :disabled="!product || loading || !!error" :aria-selected="activeTab === 'variants'" :tabindex="activeTab === 'variants' ? 0 : -1"
          @click="switchTab('variants')">
          <Layers :size="18"/>{{ t('variants') }}<span v-if="product" class="count">{{ formatNumber(variants.length) }}</span>
        </button>
      </div>
    </div>
    <div id="products-panel" v-show="activeTab === 'products'" role="tabpanel" aria-labelledby="products-tab">
      <div class="toolbar">
        <div class="finder">
          <Search :size="18"/>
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
        <div class="rows">
          <button v-for="item in products" :key="item.id" class="item product-columns" :aria-current="item.id === selectedId"
            :aria-label="t('viewProductDetails') + ' ' + item.name" @click="choose(item.id)">
            <span class="item-name">
              <span class="product-thumb"><img v-if="productCover(item)" :src="api.apiUrl(productCover(item)!)" alt="" loading="lazy"><ImageIcon v-else :size="20"/></span>
              <span class="copy">
                <strong :title="title(item)"><bdi>{{ title(item) }}</bdi></strong>
                <span class="item-meta">
                  <small v-if="item.brand || item.category"><Joined :parts="[item.brand, item.category]"/></small>
                  <small v-if="item.sku" dir="ltr">{{ item.sku }}</small>
                  <ImportBadge :kind="importBadges.productBadge(item.id)"/>
                </span>
              </span>
            </span>
            <span class="cell item-count">
              <small>{{ t('variants') }}</small>
              <span class="cell-value">{{ formatNumber(item.product_props?.length) }}
                <span v-if="paletteOf(item.id).dots.length" class="palette" aria-hidden="true">
                  <span v-for="dot in paletteOf(item.id).dots" :key="dot.hex" class="dot" :class="{ out: !dot.stocked }" :style="{ '--dot': dot.hex }"/>
                  <em v-if="paletteOf(item.id).more">+{{ formatNumber(paletteOf(item.id).more) }}</em>
                </span>
              </span>
            </span>
            <span class="cell balance">
              <small>{{ t('invTotalUnits') }}</small>
              <b class="cell-value" :class="{ empty: !totalUnits(item) }">{{ totalUnits(item) ? formatNumber(totalUnits(item)) + ' ' + t('units') : t('soldOut') }}</b>
            </span>
            <span class="cell item-value"><small>{{ t('inventoryValueTitle') }}</small><span class="cell-value">{{ formatInventoryValue(item) }}</span></span>
            <ChevronRight class="rtl-flip" :size="18"/>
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
      <section v-if="product" ref="detail" class="record pane" tabindex="-1" :aria-label="batch ? variantTitle(batch) : title(product)">
        <template v-if="!batch">
          <div class="identity">
            <div class="intro">
              <small v-if="product.brand || product.category"><Joined :parts="[product.brand, product.category]"/></small>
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
              <button class="icon" :aria-pressed="ascending" :aria-label="t('fewestUnits')" :title="t('fewestUnits')" @click="ascending = !ascending"><ArrowUpNarrowWide :size="18"/></button>
            </div>
            <div v-if="matches.length" class="rows">
              <div class="columns"><span>{{ t('invVariant') }}</span><span>{{ t('inventoryVariantPrice') }}</span><span>{{ t('invQuantity') }}</span></div>
              <button v-for="v in matches" :key="v.id" class="variant columns" :data-variant="v.id" @click="inspect(v.id)">
                <span class="variant-name">
                  <span class="swatch" :style="{ '--color': v.color_hex }">
                    <img v-if="v.photo_url || v.photos?.length" :src="api.apiUrl(v.photo_url || v.photos![0]!.url)" loading="lazy" alt="">
                  </span>
                  <span class="copy">
                    <strong><Joined :parts="variantParts(v)"/></strong>
                    <small><bdi>{{ v.merchant_skus?.[0]?.sku || v.fn_sku || v.sku || v.barcode }}</bdi></small>
                    <ImportBadge :kind="importBadges.variantBadge(product.id, v.id)"/>
                  </span>
                </span>
                <span class="variant-price">{{ formatMoney(v.price, v.currency) }}</span>
                <span class="variant-qty"><b :class="{ empty: !v.quantity }">{{ v.quantity ? formatNumber(v.quantity) : t('soldOut') }}</b><ChevronRight :size="16" class="rtl-flip"/></span>
              </button>
            </div>
            <div v-else class="message">
              {{ variants.length ? t('autocompleteNoMatches') : t('noProductBatches') }}
              <button v-if="variants.length" @click="resetVariants">{{ t('clearFilters') }}</button>
            </div>
          </div>
          <article v-if="batch" :key="batch.id" class="sheet variant-sheet" @keydown.esc="returnToList">
            <button class="back-variants" @click="returnToList"><ArrowLeft :size="18" class="rtl-flip"/>{{ t('productBatches') }}</button>
            <h3><Joined :parts="variantParts(batch)"/> · {{ formatNumber(batch.quantity) }} {{ t('units') }}</h3>
            <dl class="variant-prices">
              <div><dt>{{ t('inventoryVariantPrice') }}</dt><dd><bdi>{{ formatMoney(batch.price, batch.currency) }}</bdi></dd></div>
              <div><dt>{{ t('inventoryAveragePrice') }}</dt><dd><bdi>{{ batch.avg_price == null ? '—' : formatMoney(batch.avg_price, batch.currency) }}</bdi></dd></div>
            </dl>
            <!-- Each block keeps its rule; on a wide screen the blocks flow into two or three columns (top to bottom, then across). -->
            <div class="sheet-blocks">
              <div class="sheet-block">
                <USeparator />
                <div class="product-batch-meta">
                  <span class="product-batch-colour"><span class="dot" :style="{ '--dot': batch.color_hex }"/><bdi>{{ batch.color_name }}</bdi> · <span dir="ltr">{{ batch.color_hex }}</span></span>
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
              </div>

              <!-- Photos and videos -->
              <div class="sheet-block" v-if="batch.photo_url || batchPhotoItems(product, batch).length || batchVideoItems(product, batch).length">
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
              </div>
              <!-- AI photos and videos -->
              <div class="sheet-block" v-if="aiPhotoItems(product, batch).length || aiVideoItems(product, batch).length">
                <USeparator />
                <div class="product-batch-ai">
                  <span class="detail-block-title"><Sparkles :size="14" />{{ t('variantAiMedia') }}</span>
                  <div class="product-batch-media">
                    <MediaAlbum v-if="aiPhotoItems(product, batch).length" :items="aiPhotoItems(product, batch)" :label="`${batch.color_name} · ${t('generatedImages')}`" :size="80" />
                    <MediaAlbum v-if="aiVideoItems(product, batch).length" kind="video" :items="aiVideoItems(product, batch)" :label="`${batch.color_name} · ${t('generatedVideos')}`" :size="80" />
                  </div>
                </div>
              </div>

              <div class="sheet-block" v-if="batch.merchant_skus?.length">
                <USeparator />
                <ul class="product-batch-skus" :aria-label="t('invMerchantSkus')">
                  <li v-for="entry in batch.merchant_skus" :key="entry.id || entry.sku">
                    <Tag :size="12" />
                    <code dir="ltr">{{ entry.sku }}</code>
                    <bdi>{{ entry.merchant_name || entry.merchant_id }}</bdi>
                  </li>
                </ul>
              </div>

              <!-- Every variant has its own CODE-128 barcode, created with the variant (the image is drawn on first request). -->
              <div class="sheet-block" v-if="batch.barcode && batch.barcode_image">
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
              </div>

              <div class="sheet-block" v-if="batch.description_ar || batch.description_en">
                <USeparator />
                <div class="product-batch-descriptions">
                  <p v-if="batch.description_ar" class="product-batch-description" lang="ar" dir="rtl">{{ batch.description_ar }}</p>
                  <p v-if="batch.description_en" class="product-batch-description" lang="en" dir="ltr">{{ batch.description_en }}</p>
                </div>
              </div>

              <div class="sheet-block">
                <USeparator />
                <div class="product-batch-total">
                  <span>{{ t('inventoryValueTitle') }}</span>
                  <strong>{{ formatBatchTotal(batch) }}</strong>
                </div>
              </div>

              <div class="sheet-block">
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
              </div>
            </div>
          </article>
        </template>
        <section v-else class="sheet product-details">
          <USeparator />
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
/* Product inventory. The page itself scrolls (no panes with scrollbars of their own); the tabs stay under the top bar on
   screens tall enough to spare the room. Spacing follows one 4/8 scale; numbers are tabular and end-aligned. */
.workspace {
  container: workspace / inline-size; display: flow-root; color: var(--text); font-size: 15px; line-height: 1.5; font-variant-numeric: tabular-nums;
  --space-1: 4px; --space-2: 8px; --space-3: 12px; --space-4: 16px; --space-5: 24px; --space-6: 32px;
  --pad: clamp(16px, 1.5vw, 24px); --control: 44px; --field-radius: 11px; --rule: 1px solid var(--line);
  /* Sticky bars sit under AdminShell's top bar (it publishes its height), and under the tabs when they stick (66px). */
  --sticky-top: var(--admin-topbar-h, 72px); --dock-h: 66px; --dock-stuck: 0px;
  scroll-margin-top: calc(var(--sticky-top) + var(--space-2));
}
button { appearance: none; background: transparent; border: 0; color: inherit; padding: 0; font: inherit; }
.workspace :is(button, select) { cursor: pointer; font-family: inherit; }
.workspace button:disabled { opacity: .4; cursor: default; }
/* Rows are full-width buttons in a clipped pane: their focus ring is drawn inside them. */
html[data-theme] .workspace .item:focus-visible, html[data-theme] .workspace .variant:focus-visible { outline-offset: -3px !important; }
h2, h3 { margin: 0; font-size: 17px; font-weight: 750; line-height: 1.35; }
small, dt { color: var(--muted); font-size: 13px; font-weight: 500; }
dt { font-weight: 600; }
dd { margin: 2px 0 0; font-weight: 700; overflow-wrap: anywhere; }

/* Tabs: a segmented control in a dock that sticks under the top bar ---------------------------------------------- */
.tabs-dock { margin: calc(-1 * var(--space-2)) 0 var(--space-2); padding-block: var(--space-2); background: var(--bg); }
@media (min-width: 681px) and (min-height: 700px) {
  .tabs-dock { position: sticky; top: var(--sticky-top); z-index: 6; }
  .workspace { --dock-stuck: var(--dock-h); }
}
.inventory-tabs { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-1); padding: var(--space-1); border: var(--rule); border-radius: var(--radius-md, 14px); background: var(--panel-2); }
.inventory-tabs button { display: flex; align-items: center; justify-content: center; gap: var(--space-2); min-height: 40px; border: 1px solid transparent; border-radius: var(--radius-sm, 10px); color: var(--muted); font-size: 15px; font-weight: 700; }
.inventory-tabs button:enabled:hover { background: var(--panel); color: var(--text); }
.inventory-tabs button[aria-selected=true] { background: var(--panel); color: var(--accent-text); border-color: var(--accent-border); box-shadow: inset 0 -2px var(--accent), var(--shadow-sm); }
.inventory-tabs [aria-selected=true] .count { background: var(--accent); color: var(--accent-contrast); }
.count { min-width: 24px; padding: 1px var(--space-2); border-radius: 999px; background: var(--accent-soft); color: var(--accent-text); font-size: 13px; font-weight: 750; text-align: center; }

/* Toolbars and fields -------------------------------------------------------------------------------------------- */
.toolbar, .tools, .actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
.toolbar { margin-bottom: var(--space-4); }
.toolbar .actions { margin-inline-start: auto; }
.finder { display: flex; flex: 1 1 280px; align-items: center; gap: var(--space-2); min-width: 0; max-width: 640px; padding: 0 var(--space-2) 0 var(--space-3); color: var(--muted); }
.finder, .workspace select, .icon { min-height: var(--control); border: 1px solid var(--line-strong); border-radius: var(--field-radius); background: var(--input-bg); font-size: 14px; }
.workspace select { padding: 0 var(--space-3); color: var(--text); }
.finder:focus-within { outline: 3px solid color-mix(in srgb, var(--accent) 45%, transparent); outline-offset: 2px; }
/* The input is only the finder's text: the theme's input box and focus ring belong to the finder around it. */
html[data-theme] .finder input { width: 100%; min-width: 0; padding: 0; border: 0 !important; border-radius: 0; outline: none !important; background: transparent !important; box-shadow: none !important; color: var(--text) !important; font: inherit; }
.finder svg { flex: none; }
.finder button { display: grid; place-items: center; flex: none; width: 30px; height: 30px; border-radius: var(--radius-xs, 8px); color: var(--muted); }
.finder button:hover { background: var(--panel-2); color: var(--text); }
.icon { display: grid; place-items: center; flex: none; width: var(--control); background: var(--panel); color: var(--muted); }
.icon:enabled:hover, .icon[aria-pressed=true] { border-color: var(--accent-border); background: var(--accent-soft); color: var(--accent-text); }
.message { display: grid; place-items: center; align-content: center; gap: var(--space-3); padding: var(--space-6) var(--space-4); color: var(--muted); text-align: center; }
.toolbar ~ .message { min-height: 220px; border: 1px dashed var(--line-strong); border-radius: var(--radius-lg, 18px); background: var(--panel); }
.message button { min-height: 40px; padding: 0 var(--space-3); color: var(--accent-text); font-weight: 700; }
.spin { animation: spin 1s infinite linear; }
@keyframes spin { to { transform: rotate(360deg); } }

/* Products: a ledger whose numbers line up at the end of their columns ------------------------------------------- */
.pane { display: flex; flex-direction: column; width: 100%; min-width: 0; border: var(--rule); border-radius: var(--radius-lg, 18px); background: var(--panel); box-shadow: var(--shadow-sm); overflow: clip; }
.catalog { container: catalog / inline-size; }
.product-columns { display: grid; grid-template-columns: minmax(0, 1fr) minmax(136px, 15%) minmax(120px, 13%) minmax(150px, 17%) 18px; align-items: center; column-gap: var(--space-5); width: 100%; padding: var(--space-3) var(--pad); border-inline-start: 3px solid transparent; text-align: start; }
.product-head { padding-block: var(--space-2); border-bottom: var(--rule); background: var(--panel-2); color: var(--muted); font-size: 13px; font-weight: 700; }
.product-head span:nth-child(n+3) { text-align: end; }
.item { min-height: 72px; font-weight: 650; overflow-wrap: anywhere; }
.item + .item, .variant + .variant { border-top: var(--rule); }
.item:hover, .variant:hover { background: var(--panel-2); }
.item[aria-current=true] { background: var(--accent-soft); border-inline-start-color: var(--accent); }
.item > svg { justify-self: end; color: var(--muted); }
.item:hover > svg, .item[aria-current=true] > svg, .variant:hover svg { color: var(--accent-text); }
.item-name, .variant-name { display: flex; align-items: center; gap: var(--space-3); min-width: 0; }
.product-thumb, .swatch { position: relative; flex: none; display: grid; place-items: center; width: 48px; height: 48px; border: var(--rule); border-radius: 12px; background: var(--panel-2); color: var(--muted); }
.product-thumb img, .swatch img { width: 100%; height: 100%; object-fit: cover; border-radius: inherit; }
.copy { display: grid; gap: 2px; min-width: 0; overflow-wrap: anywhere; }
.copy strong { display: -webkit-box; overflow: hidden; -webkit-box-orient: vertical; -webkit-line-clamp: 2; font-size: 15px; font-weight: 650; line-height: 1.4; }
.item-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 0 var(--space-3); }
.cell { display: flex; align-items: center; gap: var(--space-2); min-width: 0; }
.cell > small { display: none; }
.balance, .item-value { justify-content: flex-end; text-align: end; }
.cell-value { display: inline-flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); font-weight: 700; }
/* The product's colours: one dot each, hollow when that colour is sold out. */
.palette { display: inline-flex; align-items: center; gap: 3px; }
.dot { flex: none; width: 12px; height: 12px; border-radius: 50%; background: var(--dot); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 22%, transparent); }
.dot.out { background: transparent; box-shadow: inset 0 0 0 2px var(--dot), 0 0 0 1px color-mix(in srgb, var(--text) 14%, transparent); }
.palette em { margin-inline-start: 2px; color: var(--muted); font-size: 12px; font-style: normal; font-weight: 650; }
.balance b, .variant b { color: var(--success); font-weight: 750; white-space: nowrap; }
.balance b::before { content: ""; flex: none; width: 7px; height: 7px; border-radius: 50%; background: currentColor; }
.workspace b.empty { color: var(--danger); }
.paging { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: var(--space-2) var(--space-4); padding: var(--space-3) var(--pad); border-top: var(--rule); color: var(--muted); font-size: 13px; }
.paging > div { display: flex; align-items: center; gap: var(--space-2); }
.paging button { display: grid; place-items: center; width: 40px; height: 40px; border: 1px solid var(--line-strong); border-radius: var(--field-radius); background: var(--panel); }
.paging button:enabled:hover { border-color: var(--accent-border); background: var(--accent-soft); color: var(--accent-text); }
/* Narrow: each product is a card, its three figures labelled under its name. */
@container catalog (max-width: 760px) {
  .product-head { display: none; }
  .item { grid-template-columns: auto auto minmax(0, 1fr) 18px; grid-template-areas: "name name name go" "count units value value"; gap: var(--space-3) var(--space-4); }
  .item-name { grid-area: name; }
  .item > svg { grid-area: go; }
  .item-count { grid-area: count; }
  .balance { grid-area: units; }
  .item-value { grid-area: value; }
  .cell { display: grid; align-content: start; justify-content: start; justify-items: start; gap: 2px; text-align: start; }
  .item-value { justify-content: end; justify-items: end; text-align: end; }
  .cell > small { display: block; font-size: 12px; }
  .palette { gap: 2px; }
  .palette .dot { width: 10px; height: 10px; }
}
@container catalog (max-width: 410px) {
  .paging > div span { display: none; }
}

/* Variants tab ---------------------------------------------------------------------------------------------------- */
.record { container: record / inline-size; outline: 0; scroll-margin-top: calc(var(--sticky-top) + var(--dock-stuck) + var(--space-2)); }
.identity { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--space-4); padding: var(--pad) var(--pad) var(--space-4); overflow-wrap: anywhere; }
.intro { display: grid; gap: var(--space-1); min-width: 0; }
.intro h2 { font-size: 19px; font-weight: 700; }
.identity .actions { flex: none; flex-wrap: nowrap; }
.meta { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-1) var(--space-3); color: var(--muted); font-size: 13px; }
.meta > span { padding-inline-start: var(--space-3); border-inline-start: var(--rule); }
.stats { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); margin: 0 var(--pad); border: var(--rule); border-radius: var(--radius-md, 14px); background: var(--panel-2); }
.stats > div { min-width: 0; padding: var(--space-3) var(--space-4); }
.stats > div + div { border-inline-start: var(--rule); }
.stats dd { font-size: clamp(17px, 2.2cqi, 21px); font-weight: 750; line-height: 1.3; }
.variant-heading { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: var(--space-3); padding: var(--space-5) var(--pad) var(--space-3); }
.variant-heading h3 { display: flex; align-items: center; gap: var(--space-2); }
.info-toggle { min-height: 40px; padding: 0 var(--space-4); border: 1px solid transparent; border-radius: var(--field-radius); background: var(--accent-soft); color: var(--accent-text); font-weight: 700; }
.info-toggle:hover { border-color: var(--accent-border); }
.tools { padding: 0 var(--pad) var(--space-3); }
.tools .finder { flex: 1 1 260px; max-width: 560px; }
.tools .finder, .tools select, .tools .icon { min-height: 40px; }
.tools .icon { width: 40px; }
.columns { display: grid; grid-template-columns: minmax(0, 1fr) minmax(104px, 16%) minmax(120px, 15%); align-items: center; column-gap: var(--space-4); padding: var(--space-2) var(--pad); text-align: start; }
div.columns { border-block: var(--rule); background: var(--panel-2); color: var(--muted); font-size: 13px; font-weight: 700; }
.columns > span:not(:first-child) { display: flex; align-items: center; justify-content: flex-end; gap: var(--space-2); text-align: end; }
.variant { width: 100%; padding-block: var(--space-3); font-size: 15px; font-weight: 650; overflow-wrap: anywhere; }
.variant svg { flex: none; color: var(--muted); }
.variant b { padding: 3px 10px; border-radius: 999px; background: color-mix(in srgb, currentColor 12%, transparent); }
.swatch { width: 44px; height: 44px; border-radius: 10px; }
.swatch::after { content: ""; position: absolute; bottom: -3px; inset-inline-end: -4px; width: 18px; height: 18px; border: 2px solid var(--panel); border-radius: 50%; background: var(--color); box-shadow: 0 0 0 1px var(--line); }
.swatch:empty { background: var(--color); }
.swatch:empty::after { display: none; }

/* A variant, and the product's details ---------------------------------------------------------------------------- */
.sheet { padding: var(--space-2) var(--pad) var(--pad); overflow-wrap: anywhere; }
.sheet > * + * { margin-top: var(--space-4); }
.sheet p { line-height: 1.7; white-space: pre-line; max-width: 75ch; }
.variant-sheet { padding-top: 0; }
.back-variants { position: sticky; top: calc(var(--sticky-top) + var(--dock-stuck)); z-index: 4; display: flex; align-items: center; gap: var(--space-2); width: calc(100% + 2 * var(--pad)); min-height: 52px; margin-inline: calc(-1 * var(--pad)); padding-inline: var(--pad); border-bottom: var(--rule); background: var(--panel); color: var(--accent-text); font-weight: 700; }
.variant-sheet h3 { font-size: 18px; font-weight: 700; line-height: 1.4; }
.variant-prices { display: flex; flex-wrap: wrap; gap: var(--space-3) var(--space-6); }
.variant-prices dd { font-size: 17px; }
/* The blocks flow into up to three columns (top to bottom, then across); each keeps its rule and stays whole. */
.sheet-blocks { columns: 3 300px; column-gap: var(--space-6); margin-bottom: calc(-1 * var(--space-4)); }
.sheet-block { break-inside: avoid; padding-bottom: var(--space-4); }
.sheet-block > * + * { margin-top: var(--space-4); }
.product-batch-meta { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-1) var(--space-4); color: var(--muted); font-size: 13px; }
.product-batch-colour { display: inline-flex; align-items: center; gap: var(--space-2); }
.product-batch-colour .dot { width: 14px; height: 14px; }
.facts, .product-batch-facts { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: var(--space-3) var(--space-4); }
.product-batch-media, .product-batch-barcode, .barcode-card, .product-batch-merchants, .product-batch-total, .product-batch-skus { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-3); }
.product-batch-skus, .product-batch-merchants, .product-batch-total { padding: var(--space-3) var(--space-4); border-radius: var(--radius-md, 14px); background: var(--panel-2); }
.product-batch-total { justify-content: space-between; }
.product-batch-skus li, .detail-block-title, .sheet a { display: inline-flex; align-items: center; gap: var(--space-2); font-weight: 700; }
.sheet a { min-height: 40px; color: var(--accent-text); }
.sheet a:hover { text-decoration: underline; }
.product-batch-ai, .product-batch-descriptions, .bilingual-description { display: grid; gap: var(--space-3); }
.product-batch-photo { height: 120px; border-radius: 12px; }
.product-batch-barcode-copy, .barcode-copy { display: grid; gap: 2px; }
/* A fixed height (the width follows the code's length): the block keeps its size while the image loads. */
.product-batch-barcode img, .barcode-art img { width: auto; max-width: 100%; height: 100px; padding: 6px; border-radius: var(--radius-xs, 8px); background: #fff; object-fit: contain; }
.variant-download { font-size: 14px; }
.alternate-title { font-size: 16px; font-weight: 600; line-height: 1.45; }
.no-media { color: var(--muted); }

@container workspace (max-width: 740px) {
  .toolbar .finder { flex-basis: 100%; max-width: none; }
  .toolbar select { flex: 1; min-width: 0; }
}
@container workspace (max-width: 520px) {
  .toolbar .actions { width: 100%; }
  .toolbar .actions :deep(button) { flex: 1; padding-inline: var(--space-2); font-size: 13px; }
}
@container record (max-width: 550px) {
  .identity { flex-direction: column; gap: var(--space-3); }
  .intro h2 { font-size: 17px; }
  .stats { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .stats > div { padding: var(--space-2) var(--space-3); }
  .stats > div:nth-child(3) { grid-column: 1 / -1; border-inline-start: 0; border-top: var(--rule); }
  .stats dd { font-size: 17px; }
  .variant-heading { padding-top: var(--space-4); }
  .tools .finder { flex-basis: 100%; max-width: none; }
  .tools select { flex: 1; min-width: 0; }
  div.columns { display: none; }
  .rows { border-top: var(--rule); }
  .variant.columns { grid-template-columns: minmax(0, 1fr) auto; grid-template-areas: "name price" "name qty"; gap: var(--space-1) var(--space-3); }
  .variant-name { grid-area: name; }
  .variant-price { grid-area: price; font-size: 14px; }
  .variant-qty { grid-area: qty; }
  .variant > span:not(:first-child) { max-width: 42cqi; }
  .swatch { width: 40px; height: 40px; }
}
</style>
