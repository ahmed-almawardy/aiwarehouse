<script setup lang="ts">
/** The inventory page supplies write actions. The list and variant inspector share a single product response. */
import { computed, h, onBeforeUnmount, onMounted, nextTick, ref, watch, type FunctionalComponent } from 'vue'
import { measurements, unitKey } from '~/utils/dimensions'
import { FEATURE_TEXTS } from '~/utils/features'
import ImportBadge from './ImportBadge.vue'
import { useImportBadges } from '~/composables/useImportBadges'
import { Sparkles,
  Barcode, ArrowLeft, ArrowUpNarrowWide, ChevronLeft, ChevronRight,
  Download, ExternalLink,  Image as ImageIcon, PackageOpen,  RefreshCw,
  Search, Tag, X
} from '@lucide/vue'
import {
  useAdminApi, type AdminProduct, type AdminProductsResponse, type ProductPropBatch
} from '~/composables/useAdminApi'
import MediaAlbum from './MediaAlbum.vue'
import SearchSuggest from './common/SearchSuggest.vue'
import type { EntityAutocompleteItem } from '~/types/catalog'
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
      opened.value = false
    }
    products.value = result.items
    void importBadges.load(result.items.map(item => item.id))
    total.value = result.total ?? null
    hasMore.value = result.has_more

  } catch (cause) {
    if (ticket !== requestId) return
    opened.value = false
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
/** Features & Attributes: the ones that are filled, then the product's own attributes in their order. */
const featuresOf = (product: AdminProduct) => [
  ...FEATURE_TEXTS.map(key => ({ key: key as string, label: t(`feat_${key}`), value: product[key] })),
  { key: 'assembly', label: t('feat_assembly_required'), value: product.assembly_required == null ? null : t(product.assembly_required ? 'dimYes' : 'dimNo') },
  ...(product.attributes ?? []).map(item => ({ key: item.attribute_id, label: item.name, value: item.value })),
].filter(item => item.value)
const origin = (code: string) => /^[a-z]{2}$/i.test(code) ? new Intl.DisplayNames(locale.value, { type: 'region' }).of(code) : code
const product = computed(() => products.value.find(p => p.id === selectedId.value))
/** One view at a time: the list of products or, in its place, the product opened from it. */
const opened = ref(false)
const root = ref<HTMLElement>()
/** Bring the element's top just under the top bar (its scroll-margin-top), only when the page is scrolled past it.
 *  Instant, not the page's smooth scrolling: the content has already changed under it. */
function revealTop(element = root.value) {
  if (!element) return
  if (element.getBoundingClientRect().top < (parseFloat(getComputedStyle(element).scrollMarginTop) || 0)) {
    element.scrollIntoView({ block: 'start', behavior: 'instant' })
  }
}
/** The other view has faded out and this one is in: a product starts at its top; the list comes back where it was left,
 *  on the product that was open. The keyboard follows when it was in the view that left. */
let listScroll = 0
function onViewEnter() {
  if (opened.value) revealTop()
  else window.scrollTo({ top: listScroll, behavior: 'instant' })
  if (document.activeElement !== document.body) return
  root.value?.querySelector<HTMLElement>(opened.value ? '.back' : '.item[aria-current="true"]')?.focus({ preventScroll: true })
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
/** Under the search bar while typing; choosing one opens it, as its row does. */
const suggestions = computed<EntityAutocompleteItem[]>(() => products.value.map(item => ({
  id: item.id, label: title(item), photo: productCover(item) ? api.apiUrl(productCover(item)!) : null,
  description: [item.brand, item.category, `${formatNumber(totalUnits(item))} ${t('units')}`].filter(Boolean).join(' · '),
})))
function choose(id: string) {
  if (id !== selectedId.value) resetVariants()
  show('variants')
  if (opened.value) nextTick(() => revealTop()) // in place of another product: it starts at its top
  else listScroll = window.scrollY
  selectedId.value = id
  opened.value = true
  void importBadges.seen(id)
}
function show(next: 'variants' | 'info') {
  view.value = next
  variantId.value = ''
}
/** A variant opens in place of the product's variants, at its top; going back returns to the same spot among them. */
let variantsScroll = 0
function inspect(id: string) {
  variantsScroll = window.scrollY
  variantId.value = id
  nextTick(() => {
    revealTop(detail.value)
    detail.value?.querySelector<HTMLElement>('.back-variants')?.focus({ preventScroll: true })
  })
}
function returnToVariants() {
  const id = variantId.value
  variantId.value = ''
  nextTick(() => {
    window.scrollTo({ top: variantsScroll, behavior: 'instant' })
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

/** The product on the screen; null for the list. */
const openId = computed(() => opened.value ? selectedId.value : null)
/** Reload the list, then open this product (saved in the background), unless the person went elsewhere meanwhile: `from` is
 *  what was open when it was submitted. The product already open stays as it is being read: its variants, one, or its details. */
async function reload(focusId?: string, from?: string | null) {
  await loadProducts(true)
  if (focusId && openId.value === from && from !== focusId && products.value.some(item => item.id === focusId)) choose(focusId)
}

defineExpose({ reload, replaceProduct, openId })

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
    <Transition name="view-fade" mode="out-in" @enter="onViewEnter">
    <div v-if="!opened || !product" id="products-panel">
      <div class="toolbar">
        <SearchSuggest v-slot="{ field }" class="finder-list" v-model:query="search" :items="suggestions" :loading="loading || refreshing" @pick="choose($event.id)">
          <div class="finder">
            <Search :size="18"/>
            <input v-model="search" v-bind="field" :aria-label="t('searchProducts')" :placeholder="t('inventorySearch')">
            <button v-if="search" :aria-label="t('clearFilters')" @click.prevent="search = ''"><X :size="17"/></button>
          </div>
        </SearchSuggest>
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
      <AppLoader v-else-if="loading" />
      <div v-else-if="!products.length" class="message">
        <PackageOpen :size="32"/><strong>{{ t('noProducts') }}</strong>{{ t('trySearchOrFilter') }}
        <button @click="clearFilters">{{ t('clearFilters') }}</button>
      </div>

      <section v-else class="catalog pane" :aria-label="t('productCatalog')">
        <div class="product-columns product-head" aria-hidden="true">
          <span>{{ t('invProductTab') }} <span v-if="total !== null" class="count">{{ formatNumber(total) }}</span></span><span>{{ t('variants') }}</span>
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
        <footer class="paging">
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
    <div v-else id="variants-panel" :key="product.id">
      <section ref="detail" class="record pane" :aria-label="batch ? variantTitle(batch) : title(product)" @keydown.esc="batch && returnToVariants()">
        <!-- The way back stays under the top bar: to the products and, from an opened variant, to the product's variants. -->
        <div class="record-bar">
          <button type="button" class="back" @click="opened = false"><ArrowLeft :size="16" class="rtl-flip"/>{{ t('products') }}</button>
          <template v-if="batch">
            <button type="button" class="back back-variants" @click="returnToVariants"><ArrowLeft :size="16" class="rtl-flip"/>{{ t('productBatches') }}</button>
            <span class="record-name"><bdi>{{ title(product) }}</bdi></span>
          </template>
          <div v-else class="actions"><slot name="product-actions" :product="product"/><slot name="row-actions" :product="product"/></div>
        </div>
        <template v-if="!batch">
          <div class="identity">
            <h2 dir="auto">{{ title(product) }}</h2>
            <div class="meta">
              <span v-if="product.brand || product.category"><Joined :parts="[product.brand, product.category]"/></span>
              <span><code dir="ltr">{{ product.sku || product.id.slice(0,8) }}</code></span>
              <span class="catalog-status">{{ t({ draft: 'statusDraft', in_stock: 'statusInStock', out_of_stock: 'statusOutOfStock' }[product.status] || product.status) }}</span>
              <span v-if="product.fn_sku" class="detail-fn-sku">{{ t('invFnSku') }} <bdi>{{ product.fn_sku }}</bdi></span>
            </div>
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
          <article v-if="batch" :key="batch.id" class="sheet variant-sheet">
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
          <template v-if="featuresOf(product).length">
            <h3>{{ t('featTitle') }}</h3>
            <dl class="facts feature-facts">
              <div v-for="item in featuresOf(product)" :key="item.key"><dt><bdi>{{ item.label }}</bdi></dt><dd><bdi>{{ item.value }}</bdi></dd></div>
            </dl>
            <USeparator />
          </template>
          <h3>{{ t('productDescription') }}</h3>
          <template v-if="product.description_ar || product.description_en">
            <section v-if="product.description_ar" class="bilingual-description bilingual-description-ar" lang="ar" dir="rtl">
              <strong>الوصف بالعربية</strong>
              <p>{{ product.description_ar }}</p>
              <ol v-if="product.bullets_ar?.length"><li v-for="(bullet, index) in product.bullets_ar" :key="index">{{ bullet }}</li></ol>
            </section>
            <USeparator v-if="product.description_ar && product.description_en" />
            <section v-if="product.description_en" class="bilingual-description bilingual-description-en" lang="en" dir="ltr">
              <strong>English description</strong>
              <p>{{ product.description_en }}</p>
              <ol v-if="product.bullets_en?.length"><li v-for="(bullet, index) in product.bullets_en" :key="index">{{ bullet }}</li></ol>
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
    </Transition>
  </div>
</template>

<style scoped>
/* Product inventory: the products, or the one opened from them. The page itself scrolls (no panes with scrollbars of their
   own). Spacing follows one 4/8 scale; numbers are tabular and end-aligned. */
.workspace {
  container: workspace / inline-size; display: flow-root; color: var(--text); font-size: 15px; line-height: 1.5; font-variant-numeric: tabular-nums;
  --space-1: 4px; --space-2: 8px; --space-3: 12px; --space-4: 16px; --space-5: 24px; --space-6: 32px;
  --pad: clamp(16px, 1.5vw, 24px); --control: 44px; --field-radius: 11px; --rule: 1px solid var(--line);
  --sticky-top: var(--admin-topbar-h, 72px); /* AdminShell publishes its top bar's height: sticky bars sit under it */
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

/* One view fades out, then the other fades in; a double click on a product does not reach what comes in under it. */
.view-fade-leave-active, .view-fade-enter-active { pointer-events: none; }
.view-fade-leave-active { transition: opacity var(--dur-fast) var(--ease-out); }
.view-fade-enter-active { transition: opacity var(--dur-base) var(--ease-out); }
.view-fade-enter-from, .view-fade-leave-to { opacity: 0; }
.count { min-width: 24px; padding: 1px var(--space-2); border-radius: 999px; background: var(--accent-soft); color: var(--accent-text); font-size: 13px; font-weight: 750; text-align: center; }

/* Toolbars and fields -------------------------------------------------------------------------------------------- */
.toolbar, .tools, .actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
.toolbar { margin-bottom: var(--space-3); }
.toolbar .actions { margin-inline-start: auto; }
.finder { display: flex; flex: 1 1 280px; align-items: center; gap: var(--space-2); min-width: 0; max-width: 640px; padding: 0 var(--space-2) 0 var(--space-3); color: var(--muted); }
.finder-list { flex: 1 1 280px; max-width: 640px; }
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

/* An opened product ------------------------------------------------------------------------------------------------ */
.record { container: record / inline-size; scroll-margin-top: calc(var(--sticky-top) + var(--space-2)); }
.record-bar { position: sticky; top: var(--sticky-top); z-index: 4; display: flex; align-items: center; gap: var(--space-2); padding: var(--space-2) var(--pad); border-bottom: var(--rule); background: var(--panel); }
.record-bar .actions { flex-wrap: nowrap; margin-inline-start: auto; }
.back { flex: none; display: inline-flex; align-items: center; gap: var(--space-2); min-height: 40px; padding-inline: var(--space-3) var(--space-4); border: 1px solid var(--line-strong); border-radius: var(--field-radius); background: var(--panel); font-size: 14px; font-weight: 700; }
.back:hover { border-color: var(--accent-border); background: var(--accent-soft); color: var(--accent-text); }
.back svg { flex: none; }
.back-variants { border-color: transparent; color: var(--accent-text); }
.record-name { min-width: 0; margin-inline-start: auto; overflow: hidden; color: var(--muted); font-size: 13px; font-weight: 600; text-overflow: ellipsis; white-space: nowrap; }
.identity { display: grid; gap: var(--space-1); padding: var(--space-4) var(--pad); overflow-wrap: anywhere; }
.identity h2 { font-size: 19px; font-weight: 700; }
.meta { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-1) var(--space-3); color: var(--muted); font-size: 13px; }
.meta > span + span { padding-inline-start: var(--space-3); border-inline-start: var(--rule); }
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
.sheet { padding: var(--space-4) var(--pad) var(--pad); overflow-wrap: anywhere; }
.sheet > * + * { margin-top: var(--space-4); }
.sheet p { line-height: 1.7; white-space: pre-line; max-width: 75ch; }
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
.feature-facts { grid-template-columns: repeat(auto-fill, minmax(min(100%, 220px), 1fr)); white-space: pre-line; } /* sentences: wider columns */
.product-batch-media, .product-batch-barcode, .barcode-card, .product-batch-merchants, .product-batch-total, .product-batch-skus { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-3); }
.product-batch-skus, .product-batch-merchants, .product-batch-total { padding: var(--space-3) var(--space-4); border-radius: var(--radius-md, 14px); background: var(--panel-2); }
.product-batch-total { justify-content: space-between; }
.product-batch-skus li, .detail-block-title, .sheet a { display: inline-flex; align-items: center; gap: var(--space-2); font-weight: 700; }
.sheet a { min-height: 40px; color: var(--accent-text); }
.sheet a:hover { text-decoration: underline; }
.product-batch-ai, .product-batch-descriptions, .bilingual-description { display: grid; gap: var(--space-3); }
.bilingual-description p { margin: 0; }
.bilingual-description ol { display: grid; gap: var(--space-1); max-width: 75ch; margin: 0; padding-inline-start: 1.6em; line-height: 1.7; list-style: decimal; }
.bilingual-description li::marker { color: var(--accent-text); font-weight: 700; }
.product-batch-photo { height: 120px; border-radius: 12px; }
.product-batch-barcode-copy, .barcode-copy { display: grid; gap: 2px; }
/* A fixed height (the width follows the code's length): the block keeps its size while the image loads. */
.product-batch-barcode img, .barcode-art img { width: auto; max-width: 100%; height: 100px; padding: 6px; border-radius: var(--radius-xs, 8px); background: #fff; object-fit: contain; }
.variant-download { font-size: 14px; }
.alternate-title { font-size: 16px; font-weight: 600; line-height: 1.45; }
.no-media { color: var(--muted); }

@container workspace (max-width: 740px) {
  .toolbar .finder-list { flex-basis: 100%; max-width: none; }
  .toolbar select { flex: 1; min-width: 0; }
}
@container workspace (max-width: 520px) {
  .toolbar .actions { width: 100%; }
  .toolbar .actions :deep(button) { flex: 1; padding-inline: var(--space-2); font-size: 13px; }
}
@container record (max-width: 550px) {
  .record-name { display: none; }
  .identity h2 { font-size: 17px; }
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
