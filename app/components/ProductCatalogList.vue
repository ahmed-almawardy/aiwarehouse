<script setup lang="ts">
/**
 * Read-only product catalogue: search, stock filter, rows, details (variants, merchant SKUs,
 * merchant balances, photos, barcode) and pagination. It never writes; pages add their own
 * controls through slots:
 *   #overview-actions · #row-actions="{ product }" (icon buttons at the end of each row) · #product-actions="{ product }" · #product-notice="{ product }"
 *   #batches-actions="{ product }" · #inventory-actions="{ product }"
 * Used by /admin/productInventory (Admin/Dev management; /admin/products lists variants instead).
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import ImportBadge from './ImportBadge.vue'
import { useImportBadges } from '~/composables/useImportBadges'
import { Sparkles,
  Barcode, CalendarClock, CalendarDays, ChevronDown, ChevronLeft, ChevronRight, CircleCheck,
  Download, ExternalLink, FileImage, Image as ImageIcon, LoaderCircle, Package, PackageOpen, PackageX, RefreshCw,
  Search, ShieldCheck, Tag, X
} from '@lucide/vue'
import {
  useAdminApi, type AdminProduct, type AdminProductsResponse, type ProductPropBatch
} from '~/composables/useAdminApi'
import MediaAlbum from './MediaAlbum.vue'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useAutosave } from '~/composables/useAutosave'

const props = withDefaults(defineProps<{
  /** Draft key for the search/filter inputs (each page keeps its own). */
  draftKey: string
  /** Shown in the overview strip next to the count. */
  hint?: string
}>(), { hint: '' })
/** The product's description is folded (like its variants) until opened. */
const descriptionExpanded = ref(false)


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
const expandedId = ref<string | null>(null)
const batchesExpanded = ref(true)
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

async function loadProducts(isRefresh = false) {
  if (isRefresh) refreshing.value = true
  else loading.value = true
  error.value = ''
  try {
    const result: AdminProductsResponse = await api.getProducts({
      search: search.value, stockStatus: stockFilter.value, limit: pageSize, offset: page.value * pageSize
    })
    products.value = result.items
    void importBadges.load(result.items.map(item => item.id))
    total.value = result.total ?? null
    hasMore.value = result.has_more
    if (expandedId.value && !result.items.some(item => item.id === expandedId.value)) expandedId.value = null
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('productsLoadFailed')
  } finally {
    loading.value = false
    refreshing.value = false
  }
}

/** New / Updated badges (a store import saved the product), until this person opens it. */
const importBadges = useImportBadges()
function toggleDetails(id: string) {
  expandedId.value = expandedId.value === id ? null : id
  if (expandedId.value === id) void importBadges.seen(id)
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
  const id = focusId ?? expandedId.value
  if (id && products.value.some(item => item.id === id)) expandedId.value = id
}

defineExpose({ reload, replaceProduct })

watch(search, () => {
  if (!filtersRestored) return
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => {
    page.value = 0
    void loadProducts()
  }, 280)
})

watch(stockFilter, () => {
  if (!filtersRestored) return
  page.value = 0
  void loadProducts()
})

watch(() => route.query.product, value => {
  if (typeof value === 'string' && products.value.some(item => item.id === value)) void toggleDetails(value)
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
  filtersRestored = true
  await loadProducts()
  const requested = typeof route.query.product === 'string' ? route.query.product : null
  if (requested && products.value.some(item => item.id === requested)) await toggleDetails(requested)
})

onBeforeUnmount(() => {
  clearTimeout(searchTimer)
  window.removeEventListener('aiwarehouse:products-changed', onProductsChanged)
})
/** A product's variants, one after another as a drop-down: the first (created first) is shown; a click on it opens the
 *  others below it, another click closes them. */
const variantsOpen = reactive<Record<string, boolean>>({})
const variantGroups = (product: AdminProduct) => {
  const [first, ...rest] = product.product_props || []
  return first ? [{ key: 'first', first: true, list: [first], more: rest.length }, ...(rest.length ? [{ key: 'rest', first: false, list: rest, more: 0 }] : [])] : []
}
function toggleVariants(id: string) {
  variantsOpen[id] = !variantsOpen[id]
}
</script>

<template>
  <section class="product-overview-strip" :aria-label="t('productListSummary')">
    <div class="overview-main">
      <span class="overview-icon"><Package :size="18" /></span>
      <div v-if="total !== null">
        <strong>{{ formatNumber(total) }}</strong>
        <small>{{ t('productInThisView') }}</small>
      </div>
      <div v-else>
        <strong>{{ t('products') }}</strong>
        <small>{{ t('readOnlyAccess') }}</small>
      </div>
    </div>

    <div class="overview-actions">
<!--      <div v-if="hint" class="overview-hint"><ShieldCheck :size="15" />{{ hint }}</div>-->
      <slot name="overview-actions" />
    </div>
  </section>

  <section class="product-list-card">
    <div class="product-list-toolbar">
      <div class="product-search">
        <Search :size="16" />
        <input v-model="search" :aria-label="t('searchProducts')" :placeholder="t('searchProducts')">
        <button v-if="search" type="button" :aria-label="t('clearFilters')" :title="t('clearFilters')" @click="search = ''">
          <X :size="14" />
        </button>
      </div>

      <label class="stock-filter">
        <span>{{ t('status') }}</span>
        <select style="text-align: center;" v-model="stockFilter" :aria-label="t('filterStock')">
          <option value="">{{ t('allProducts') }}</option>
          <option value="in_stock">{{ t('inStockOption') }}</option>
          <option value="sold_out">{{ t('soldOutOption') }}</option>
        </select>
        <ChevronDown :size="13" />
      </label>

      <button
        type="button"
        class="products-refresh"
        :disabled="loading || refreshing"
        :aria-label="t('refreshProducts')"
        :title="t('refreshProducts')"
        @click="loadProducts(true)"
      >
        <RefreshCw :size="16" :class="{ 'spin-refresh': refreshing }" />
      </button>
    </div>

    <div v-if="error" class="products-error" role="alert">
      <ShieldCheck :size="17" />
      <span>{{ error }}</span>
      <button type="button" @click="loadProducts(true)">{{ t('tryAgain') }}</button>
    </div>

    <div v-else-if="loading" class="products-loading" role="status">
      <LoaderCircle :size="20" class="spin-refresh" />
      {{ t('loadingCatalog') }}
    </div>

    <div v-else-if="products.length === 0" class="products-empty">
      <span><PackageOpen :size="25" /></span>
      <strong>{{ t('noProducts') }}</strong>
      <p>{{ t('trySearchOrFilter') }}</p>
      <button type="button" @click="clearFilters">{{ t('clearFilters') }}</button>
    </div>

    <div v-else class="products-list" :aria-label="t('productCatalog')">
      <article v-for="product in products" :key="product.id" class="product-entry">
        <div class="product-row">
          <div class="product-identity">
            <button
              type="button"
              class="product-thumb"
              :aria-label="`${t('viewProductDetails')}: ${product.name}`"
              @click="toggleDetails(product.id)"
            >
              <img v-if="productCover(product)" v-lightbox="`product-${product.id}`" :src="api.apiUrl(productCover(product)!)" :alt="product.name" loading="lazy" :title="t('lightboxHint')">
              <span v-else><ImageIcon :size="20" /></span>
            </button>

            <div class="product-title-copy">
              <button type="button" class="product-name-button" dir="auto" @click="toggleDetails(product.id)">
                 {{ product.name }}
              </button>
              <small>
                <ImportBadge :kind="importBadges.productBadge(product.id)" />
              </small>
              <small v-if="product.brand" class="product-brand" dir="auto">{{ product.brand }}</small>
              <small class="product-id">{{ product.sku || product.id.slice(0, 8) }}</small>
            </div>
          </div>

          <div class="product-avg-price-cell">
            <strong><b>{{ averageBatchPrice(product) }}</b></strong>
            <span class="product-avg-price" :title="t('avgPriceHint')">{{ t('avgPrice') }}</span>
          </div>

          <div class="product-quantity-cell">
            <strong>{{ formatNumber(totalUnits(product)) }}</strong>
            <small>{{ t('inQuantity') }}</small>
          </div>

          <div class="product-value-cell">
            <strong>{{ formatInventoryValue(product) }}</strong>
            <small>{{ t('productTotalValue') }}</small>
          </div>

          <div class="product-status-cell">
            <span :class="['stock-pill', product.stock_status]">
              <CircleCheck v-if="product.stock_status === 'in_stock'" :size="12" />
              <PackageX v-else :size="12" />
              {{ product.stock_status === 'in_stock' ? t('inStock') : t('soldOut') }}
            </span>
            <small class="catalog-status" :class="product.status">{{ t({ draft: 'statusDraft', in_stock: 'statusInStock', out_of_stock: 'statusOutOfStock' }[product.status] || product.status) }}</small>
          </div>

          <div class="product-images-cell">
            <span class="image-count"><ImageIcon :size="14" />{{ photoCount(product) }}</span>
            <small>{{ t('photos') }}</small>
          </div>

          <div class="product-row-actions">
            <slot name="row-actions" :product="product" />
            <button
              type="button"
              :class="['expand-product', { expanded: expandedId === product.id }]"
              :aria-expanded="expandedId === product.id"
              :aria-label="`${expandedId === product.id ? t('hideProductDetails') : t('viewProductDetails')} ${product.name}`"
              :title="expandedId === product.id ? t('hideProductDetails') : t('viewProductDetails')"
              @click="toggleDetails(product.id)"
            >
              <ChevronDown :size="17" />
            </button>
          </div>
        </div>

        <CollapseTransition>
        <div v-if="expandedId === product.id" class="product-detail-panel">
          <div class="detail-heading">
            <div>
              <p class="detail-eyebrow">{{ t('productRecord') }}<template v-if="product.category"> · {{ product.category === 'Other' ? t('invCategoryOther') : product.category }}</template></p>
              <h4 dir="auto" class="product-name-full" >{{ product.name }}</h4>
              <p v-if="product.fn_sku" class="detail-fn-sku">{{ t('invFnSku') }}: <code dir="ltr">{{ product.fn_sku }}</code></p>
            </div>
            <div class="detail-heading-actions">
              <slot name="product-actions" :product="product" />
            </div>
          </div>

          <slot name="product-notice" :product="product" />

<!--          <div class="detail-meta-grid">-->
<!--            <div>-->
<!--              <span>{{ t('brand') }}</span>-->
<!--              <strong dir="auto">{{ product.brand || '—' }}</strong>-->
<!--            </div>-->
<!--            <div>-->
<!--              <span>{{ t('invTotalUnits') }}</span>-->
<!--              <strong>{{ formatNumber(totalUnits(product)) }} · {{ t('unassignedQuantity') }} {{ formatNumber(product.quantity) }}</strong>-->
<!--            </div>-->
<!--            <div>-->
<!--              <span>{{ t('createdOn') }}</span>-->
<!--              <strong><CalendarDays :size="13" />{{ formatDate(product.created_at) }}</strong>-->
<!--            </div>-->
<!--            <div>-->
<!--              <span>{{ t('lastUpdated') }}</span>-->
<!--              <strong><CalendarClock :size="13" />{{ formatDate(product.updated_at) }}</strong>-->
<!--            </div>-->
<!--          </div>-->

          <section class="product-batches-panel">
            <header>
              <button
                type="button"
                class="product-batches-collapse"
                :aria-expanded="batchesExpanded"
                :aria-controls="`product-batches-${product.id}`"
                @click="batchesExpanded = !batchesExpanded"
              >
                <span>
                  <strong>{{ t('productBatches') }}</strong>
<!--                  <small>{{ t('productBatchesHint') }}</small>-->
<!--                  <small class="product-total-inline">-->
<!--                    {{ t('productTotalValue') }}: <strong>{{ formatInventoryValue(product) }}</strong>-->
<!--                  </small>-->
                </span>
                <ChevronDown :class="{ 'collapse-chevron-open': batchesExpanded }" :size="17" />
              </button>
              <slot name="batches-actions" :product="product" />
            </header>

            <CollapseTransition>
            <div v-show="batchesExpanded" :id="`product-batches-${product.id}`">
              <div v-if="product.product_props?.length" class="product-batch-list">
                <template v-for="group in variantGroups(product)" :key="group.key">
                <CollapseTransition>
                <div
                  v-if="group.first || variantsOpen[product.id]"
                  :id="group.first ? undefined : `product-variants-more-${product.id}`"
                  :class="['product-batch-group', { 'product-batch-more': !group.first }]"
                >
                <article v-for="batch in group.list" :key="batch.id" :class="['product-batch-card', { 'product-batch-first': group.first && group.more }]">
                  <component
                    :is="group.first && group.more ? 'button' : 'div'"
                    v-bind="group.first && group.more ? { type: 'button', 'aria-expanded': !!variantsOpen[product.id], 'aria-controls': `product-variants-more-${product.id}` } : {}"
                    :class="['product-batch-top', { 'product-variants-toggle': group.first && group.more }]"
                    @click="group.first && group.more ? toggleVariants(product.id) : undefined"
                  >
                    <span class="color-dot" :style="{ backgroundColor: batch.color_hex || 'var(--muted-2)' }" />
                    <ImportBadge :kind="importBadges.variantBadge(product.id, batch.id)" />
                    <strong>{{ formatMoney(batch.quantity > 0 ? (batch.stock_price ?? '0.00') : '0.00', batch.currency) }}</strong>
                    <span class="batch-quantity">{{ formatNumber(batch.quantity) }} {{ t('units') }}<UBadge v-if="batch.quantity <= 0" :label="t('soldOut')" color="error" variant="subtle" size="sm" class="sold-out-badge" /></span>
                    <span v-if="group.first && group.more" class="product-variants-more">
                      {{ (variantsOpen[product.id] ? t('variantsHideOthers') : t('variantsShowOthers')).replace('{count}', formatNumber(group.more)) }}
                      <ChevronDown :size="15" :class="{ 'collapse-chevron-open': variantsOpen[product.id] }" />
                    </span>
                  </component>

                  <div class="product-batch-meta">
                    <span><bdi>{{ batch.color_name }}</bdi> · {{ batch.color_hex }}</span>
                    <span>{{ formatDate(batch.created_at) }}</span>
                  </div>
                  <!-- Optional: style and size (beside the colour) and the FN SKU. -->
                  <dl v-if="batch.style || batch.size || batch.fn_sku || storeLink(batch)" class="product-batch-facts">
                    <div v-if="batch.style"><dt>{{ t('invStyle') }}</dt><dd><bdi>{{ batch.style }}</bdi></dd></div>
                    <div v-if="batch.size"><dt>{{ t('invSize') }}</dt><dd><bdi>{{ batch.size }}</bdi></dd></div>
                    <div v-if="batch.fn_sku"><dt>{{ t('invFnSku') }}</dt><dd><code dir="ltr">{{ batch.fn_sku }}</code></dd></div>
                    <!-- Imported with Add store: the variant's page in that store. -->
                    <div v-if="storeLink(batch)">
                      <dt>{{ t('variantStorePage') }}</dt>
                      <dd><a class="product-batch-link" :href="storeLink(batch)" target="_blank" rel="noopener noreferrer" :title="storeLink(batch)" @click.stop><ExternalLink :size="12" /><bdi dir="ltr">{{ storeHost(batch) }}</bdi></a></dd>
                    </div>
                  </dl>

                  <!--                  Photos and videos -->
                  <div v-if="batch.photo_url || batchPhotoItems(product, batch).length || batchVideoItems(product, batch).length" class="product-batch-media">
                    <MediaAlbum
                      v-if="batchPhotoItems(product, batch).length > 1" :items="batchPhotoItems(product, batch)"
                      :label="`${product.name} · ${batch.color_name}`" :size="96"
                    />
                    <img
                      v-else-if="batch.photo_url"
                      v-lightbox="`product-${product.id}`"
                      class="product-batch-photo"
                      :src="api.apiUrl(batch.photo_url)"
                      :alt="`${product.name} · ${batch.color_name}`"
                      loading="lazy"
                    >
                    <MediaAlbum
                      v-if="batchVideoItems(product, batch).length" kind="video" :items="batchVideoItems(product, batch)"
                      :label="`${product.name} · ${batch.color_name} · ${t('invVideos')}`" :size="96"
                    />
                  </div>
<!--                  AI Photos and videos -->
                  <div v-if="aiPhotoItems(product, batch).length || aiVideoItems(product, batch).length" class="product-batch-ai">
                    <span class="detail-block-title"><Sparkles :size="14" />{{ t('variantAiMedia') }}</span>
                    <div class="product-batch-media">
                      <MediaAlbum v-if="aiPhotoItems(product, batch).length" :items="aiPhotoItems(product, batch)" :label="`${batch.color_name} · ${t('generatedImages')}`" :size="80" />
                      <MediaAlbum v-if="aiVideoItems(product, batch).length" kind="video" :items="aiVideoItems(product, batch)" :label="`${batch.color_name} · ${t('generatedVideos')}`" :size="80" />
                    </div>
                  </div>

                  <ul v-if="batch.merchant_skus?.length" class="product-batch-skus" :aria-label="t('invMerchantSkus')">
                    <li v-for="entry in batch.merchant_skus" :key="entry.id || entry.sku">
                      <Tag :size="12" />
                      <code dir="ltr">{{ entry.sku }}</code>
                      <bdi>{{ entry.merchant_name || entry.merchant_id }}</bdi>
                    </li>
                  </ul>

                  <!-- Every variant has its own CODE-128 barcode, created with the variant (the image is drawn on first request). -->
                  <div v-if="batch.barcode && batch.barcode_image" class="product-batch-barcode">
                    <span class="product-batch-barcode-art">
                      <img :src="api.apiUrl(batch.barcode_image)" :alt="`${t('barcode')} ${batch.barcode}`" loading="lazy">
                    </span>
                    <span class="product-batch-barcode-copy">
                      <small>{{ t('barcode') }}</small>
                      <code dir="ltr">{{ batch.barcode }}</code>
                    </span>
                  </div>

                  <div v-if="batch.description_ar || batch.description_en" class="product-batch-descriptions">
                    <p v-if="batch.description_ar" class="product-batch-description" lang="ar" dir="rtl">{{ batch.description_ar }}</p>
                    <p v-if="batch.description_en" class="product-batch-description" lang="en" dir="ltr">{{ batch.description_en }}</p>
                  </div>


                  <div class="product-batch-total">
                    <span>{{ t('batchTotalValue') }}</span>
                    <strong>{{ formatBatchTotal(batch) }}</strong>
                  </div>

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
                </div>
                </CollapseTransition>
                </template>
              </div>
              <p v-else class="inventory-empty">{{ t('noProductBatches') }}</p>
            </div>
            </CollapseTransition>
          </section>



          <!-- Folded like the variants: a click on the header opens or closes it. -->
          <section class="detail-description">
            <button
              type="button" class="product-batches-collapse" :aria-expanded="descriptionExpanded" :aria-controls="`product-description-${product.id}`"
              @click="descriptionExpanded = !descriptionExpanded"
            >
              <span class="detail-block-title"><FileImage :size="15" />{{ t('productDescription') }}</span>
              <ChevronDown :class="{ 'collapse-chevron-open': descriptionExpanded }" :size="17" />
            </button>
            <CollapseTransition>
            <div v-show="descriptionExpanded" :id="`product-description-${product.id}`">
              <template v-if="product.description_ar || product.description_en">
                <section v-if="product.description_ar" class="bilingual-description bilingual-description-ar" lang="ar" dir="rtl">
                  <strong>الوصف بالعربية</strong>
                  <p>{{ product.description_ar }}</p>
                </section>
                <section v-if="product.description_en" class="bilingual-description bilingual-description-en" lang="en" dir="ltr">
                  <strong>English description</strong>
                  <p>{{ product.description_en }}</p>
                </section>
              </template>
              <p v-else dir="auto">{{ t('noDescription') }}</p>
            </div>
            </CollapseTransition>
          </section>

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
        </div>
        </CollapseTransition>
      </article>
    </div>

    <footer v-if="!loading && !error && products.length > 0" class="products-pagination">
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
</template>

<style scoped>
.product-avg-price {
  display: block;
  margin-top: 4px;
  color: var(--muted);
  font-size: 11.5px;
  white-space: nowrap;
}

.product-avg-price b {
  color: var(--text);
  font-weight: 650;
  font-variant-numeric: tabular-nums;
}

.product-overview-strip {
  /* Above the list card below it, so a menu opened from its actions is never drawn under the search. */
  position: relative;
  z-index: 20;
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: linear-gradient(105deg, var(--accent-soft), var(--panel) 55%, var(--panel-2));
  border: 1px solid var(--accent-border);
  border-radius: 14px;
  padding: 14px 17px;
  margin-bottom: 17px;
}

.product-name-full{
  max-width: 80%;
}
.overview-main {
  display: flex;
  align-items: center;
  gap: 11px;
}

.overview-icon {
  height: 36px;
  width: 36px;
  border-radius: 11px;
  background: var(--panel);
  color: var(--accent-text);
  display: grid;
  place-items: center;
}

.overview-main div {
  display: grid;
  gap: 1px;
}

.overview-main strong {
  font-size: 19px;
  color: var(--text);
}

.overview-main small {
  font-size: 13px;
  color: var(--muted-2);
}

.overview-hint {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--accent-text);
  font-size: 13px;
}

.product-list-card {
  border: 1px solid var(--line);
  border-radius: 15px;
  background: var(--panel);
  box-shadow: var(--shadow-sm);
  overflow: hidden;
}

.product-list-toolbar {
  padding: 15px 17px;
  display: flex;
  align-items: center;
  gap: 10px;
  border-bottom: 1px solid var(--line);
}

.product-search {
  height: 38px;
  border: 1px solid var(--line);
  background: var(--panel);
  border-radius: 9px;
  padding: 0 10px;
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
  max-width: 480px;
  color: var(--muted-2);
}

.product-search:focus-within {
  border-color: var(--accent-border);
  background: var(--panel);
  box-shadow: 0 0 0 3px color-mix(in srgb, color-mix(in srgb, var(--accent) 100%, transparent) 7%, transparent);
}

.product-search input {
  min-width: 0;
  flex: 1;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--text);
  font: inherit;
  font-size: 14px;
}

.product-search input::placeholder {
  color: var(--muted-2);
}

.product-search button {
  border: 0;
  background: transparent;
  color: var(--muted-2);
  display: grid;
  place-items: center;
  cursor: pointer;
}

.stock-filter {
  height: 38px;
  display: flex;
  align-items: center;
  gap: 7px;
  border: 1px solid var(--line);
  border-radius: 9px;
  padding: 0 10px;
  position: relative;
  color: var(--muted);
}

.stock-filter span {
  font-size: 13px;
}

.stock-filter select {
  appearance: none;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--muted);
  font-size: 13px;
  font-weight: 700;
  padding-inline-end: 14px;
  cursor: pointer;
}

.stock-filter svg {
  position: absolute;
  inset-inline-end: 8px;
  pointer-events: none;
}

.products-refresh {
  height: 38px;
  width: 38px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: var(--panel);
  color: var(--muted);
  display: grid;
  place-items: center;
  cursor: pointer;
}

.products-refresh:hover {
  background: var(--panel-2);
  color: var(--accent-text);
  border-color: var(--accent-border);
}

.products-refresh:disabled {
  opacity: .6;
}

.spin-refresh {
  animation: spin .9s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.products-error {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 18px;
  color: var(--danger);
  font-size: 15px;
}

.products-error button {
  margin-inline-start: auto;
  border: 0;
  background: transparent;
  color: var(--accent-text);
  font-size: 14px;
  font-weight: 750;
  cursor: pointer;
}

.products-loading {
  height: 180px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  color: var(--muted-2);
  font-size: 15px;
}

.products-empty {
  height: 240px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  color: var(--muted-2);
}

.products-empty > span {
  height: 48px;
  width: 48px;
  border-radius: 14px;
  background: var(--panel-2);
  display: grid;
  place-items: center;
  color: var(--muted);
}

.products-empty strong {
  font-size: 15.5px;
  color: var(--text);
  margin-top: 12px;
}

.products-empty p {
  font-size: 14px;
  margin: 5px 0 14px;
}

.products-empty button {
  border: 0;
  background: var(--accent-soft);
  color: var(--accent-text);
  padding: 8px 12px;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 750;
  cursor: pointer;
}

.product-entry + .product-entry {
  border-top: 1px solid var(--line);
}

.product-row {
  min-height: 82px;
  padding: 12px 15px;
  display: grid;
  grid-template-columns:
    minmax(200px, 3.2fr)
    minmax(85px, .78fr)
    minmax(75px, .62fr)
    minmax(125px, 1.05fr)
    minmax(105px, .9fr)
    minmax(65px, .55fr)
    auto;
  align-items: center;
  gap: 12px;
}

.product-identity {
  display: flex;
  align-items: center;
  gap: 11px;
  min-width: 0;
}

.product-thumb {
  height: 52px;
  width: 52px;
  flex-shrink: 0;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--panel-2);
  overflow: hidden;
  display: grid;
  place-items: center;
  color: var(--muted-2);
  cursor: pointer;
  padding: 0;
}

.product-thumb img {
  height: 100%;
  width: 100%;
  object-fit: cover;
}

.product-title-copy {
  display: grid;
  min-width: 0;
  gap: 3px;
}

.product-name-button {
  font-size: 15px;
  font-weight: 750;
  text-align: start;
  color: var(--text);
  background: none;
  border: 0;
  padding: 0;
  cursor: pointer;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 70%;
}

.product-name-button:hover {
  color: var(--accent-text);
}

.product-id {
  font-size: 12.5px;
  color: var(--muted-2);
}

.product-quantity-cell,
.product-images-cell,
.product-value-cell {
  display: grid;
  gap: 4px;
}

.product-quantity-cell strong,
.product-avg-price-cell strong
.product-value-cell strong {
  font-size: 14px;
  color: var(--text);
}

.product-quantity-cell small,
.product-images-cell small,
.product-value-cell small {
  font-size: 12.5px;
  color: var(--muted-2);
}

.product-value-cell strong {
  color: var(--success);
  overflow-wrap: anywhere;
}

.product-total-inline {
  display: block;
  margin-top: 5px;
  color: var(--muted) !important;
}

.product-total-inline strong {
  color: var(--success);
  font-size: 14px;
}

.product-batch-total {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin: 7px 0 9px;
  padding: 7px 9px;
  border-radius: 7px;
  background: var(--panel-3);
}

.product-batch-total span {
  font-size: 12.5px;
  color: var(--muted);
  font-weight: 700;
}

.product-batch-total strong {
  font-size: 14px;
  color: var(--success);
}

.product-status-cell {
  display: grid;
  gap: 5px;
  justify-items: start;
}

.stock-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border-radius: 999px;
  padding: 5px 8px;
  font-size: 12.5px;
  font-weight: 750;
  white-space: nowrap;
}

.stock-pill.in_stock {
  background: var(--panel-3);
  color: var(--success);
}

.stock-pill.sold_out {
  background: var(--danger-soft);
  color: var(--danger);
}

.catalog-status {
  font-size: 12.5px;
  color: var(--muted-2);
  text-transform: capitalize;
  padding-inline-start: 3px;
}

.image-count {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--muted);
  font-size: 14px;
  font-weight: 750;
}

.product-row-actions {
  display: flex;
  align-items: center;
  justify-self: start;
  gap: 6px;
}

.expand-product {
  height: 31px;
  width: 31px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--panel);
  color: var(--muted-2);
  display: grid;
  place-items: center;
  cursor: pointer;
}

.expand-product svg {
  transition: transform .2s;
}

.expand-product.expanded {
  background: var(--panel-2);
  color: var(--accent-text);
  border-color: var(--accent-border);
}

.expand-product.expanded svg {
  transform: rotate(180deg);
}

.product-detail-panel {
  border-top: 1px solid var(--line);
  background: var(--panel);
  padding: 20px 22px 23px;
}

.detail-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 15px;
}

.detail-eyebrow {
  font-size: 12.5px;
  letter-spacing: 1.3px;
  color: var(--muted-2);
  font-weight: 800;
  margin: 0 0 4px;
}

.detail-heading h3 {
  font-size: 17px;
  color: var(--text);
  letter-spacing: -.2px;
  margin: 0;
}

.detail-meta-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--panel);
  margin-bottom: 16px;
  overflow: hidden;
}

.detail-meta-grid > div {
  padding: 12px 13px;
  display: grid;
  gap: 6px;
  min-width: 0;
}

.detail-meta-grid > div + div {
  border-inline-start: 1px solid var(--line);
}

.detail-meta-grid span {
  font-size: 12.5px;
  color: var(--muted-2);
}

.detail-meta-grid strong {
  font-size: 13px;
  color: var(--muted);
  display: flex;
  align-items: center;
  gap: 5px;
  min-width: 0;
}

.detail-meta-grid strong svg {
  color: var(--muted-2);
  flex-shrink: 0;
}

.detail-description {
  padding: 14px;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 10px;
  margin-bottom: 16px;
}

.detail-block-title {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--muted);
  font-size: 13px;
  font-weight: 800;
}

.detail-block-title svg {
  color: var(--accent-text);
}

.detail-description p {
  font-size: 14px;
  font-weight: 500;
  letter-spacing: 0;
  color: var(--text);
  line-height: 1.8;
  margin: 8px 0 0;
  white-space: pre-wrap;
}

.bilingual-description {
  padding: 11px 12px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: var(--panel);
  margin-top: 10px;
}

.bilingual-description strong {
  font-size: 13px;
  color: var(--text);
}

.bilingual-description p {
  color: var(--text);
  font-size: 14px;
  font-weight: 500;
  letter-spacing: 0;
  line-height: 1.75;
}

/* Arabic glyphs read small at the same size: a little larger than the English text. */
.bilingual-description-ar p,
.product-batch-description[lang="ar"] {
  font-size: 15px;
  line-height: 1.9;
}

.bilingual-description-en {
  background: var(--panel);
}

.media-section {
  min-width: 0;
  padding: 14px;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 10px;
}

.original-image-card {
  margin-top: 11px;
  display: flex;
  align-items: flex-start;
  flex-direction: column;
  gap: 9px;
}

.original-image-card img {
  width: 100%;
  height: 180px;
  object-fit: contain;
  background: var(--panel-2);
  border-radius: 8px;
  border: 1px solid var(--line);
}

.original-image-card a,
.barcode-card > a {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  text-decoration: none;
  color: var(--accent-text);
  background: var(--panel-2);
  padding: 8px 11px;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 750;
}

.generated-gallery {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 9px;
  margin-top: 11px;
}

.generated-image-card {
  min-width: 0;
  border: 1px solid var(--line);
  border-radius: 9px;
  overflow: hidden;
  background: var(--panel);
}

.generated-image-card img {
  width: 100%;
  height: 130px;
  object-fit: contain;
  background: var(--panel-2);
  display: block;
}

.generated-image-card > div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 7px 8px;
}

.generated-image-card span {
  font-size: 12.5px;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.generated-image-card a {
  width: 25px;
  height: 25px;
  display: grid;
  place-items: center;
  flex-shrink: 0;
  border-radius: 7px;
  background: var(--panel-2);
  color: var(--accent-text);
}

.media-count {
  margin-inline-start: auto;
  border-radius: 99px;
  background: var(--panel-2);
  padding: 3px 6px;
  font-size: 12.5px;
  color: var(--muted);
}

.no-media {
  padding: 22px 10px;
  margin-top: 10px;
  background: var(--panel-2);
  border: 1px dashed var(--line);
  border-radius: 8px;
  color: var(--muted-2);
  text-align: center;
  font-size: 13px;
}

.barcode-section {
  margin-top: 15px;
  padding: 14px;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 10px;
}

.barcode-card {
  margin-top: 10px;
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}

.barcode-art {
  width: 175px;
  height: 70px;
  padding: 7px 10px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--panel);
  display: grid;
  place-items: center;
}

.barcode-art img {
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.barcode-copy {
  display: grid;
  gap: 4px;
}

.barcode-copy strong {
  font-size: 15px;
  color: var(--text);
  font-family: ui-monospace, monospace;
  letter-spacing: .3px;
}

.barcode-copy small {
  font-size: 12.5px;
  color: var(--muted-2);
}

.barcode-card > a {
  margin-inline-start: auto;
}

.products-pagination {
  min-height: 59px;
  border-top: 1px solid var(--line);
  padding: 10px 17px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  color: var(--muted-2);
  font-size: 13px;
}

.products-pagination strong {
  color: var(--muted);
}

.products-pagination > div {
  display: flex;
  align-items: center;
  gap: 10px;
}

.products-pagination button {
  height: 29px;
  width: 29px;
  display: grid;
  place-items: center;
  border: 1px solid var(--line);
  background: var(--panel);
  border-radius: 8px;
  color: var(--muted);
  cursor: pointer;
}

.products-pagination button:disabled {
  opacity: .35;
  cursor: not-allowed;
}

.products-pagination > div span {
  color: var(--muted);
}

.overview-actions {
  display: flex;
  align-items: center;
  gap: 13px;
}

.detail-heading-actions {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}

.product-batches-panel {
  padding: 14px;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 11px;
  margin: 0 0 15px;
}

.product-batches-panel > header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.product-batches-panel > header strong {
  font-size: 14px;
  color: var(--text);
}

.product-batches-panel > header small {
  font-size: 12.5px;
  color: var(--muted);
}

/* Variants as a drop-down: the first one opens the others, stacked below it like a sub-menu. */
.product-batch-group { display: grid; gap: 9px; }
.product-batch-more { position: relative; margin-inline-start: 14px; padding-inline-start: 12px; border-inline-start: 2px solid var(--accent-border); }
.product-batch-first { border-color: var(--accent-border); }
.product-variants-toggle { width: 100%; padding: 4px; margin: -4px; border: 0; border-radius: 7px; background: none; color: inherit; font: inherit; text-align: start; cursor: pointer; transition: background var(--dur-fast); }
.product-variants-toggle:hover { background: var(--panel-2); }
.product-variants-toggle:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.product-variants-toggle .batch-quantity { margin-inline-start: 0; }
.product-variants-more { display: inline-flex; align-items: center; gap: 4px; margin-inline-start: auto; padding: 3px 9px; border-radius: 99px; background: var(--accent-soft); color: var(--accent-text); font-size: 12px; font-weight: 750; white-space: nowrap; }
.product-variants-more svg { transition: transform var(--dur-fast); }
.product-batch-ai { display: grid; gap: 6px; margin-top: 8px; padding-top: 8px; border-top: 1px dashed var(--line); }
.product-batch-list {
  display: grid;
  gap: 9px;
  margin-top: 12px;
}

.product-batch-card {
  border: 1px solid var(--line);
  background: var(--panel);
  border-radius: 9px;
  padding: 11px;
  transition: border-color var(--dur-fast), box-shadow var(--dur-fast);
}
.product-batch-facts { display: flex; flex-wrap: wrap; gap: 6px; margin: 0 0 8px; }
.product-batch-facts > div { display: inline-flex; align-items: baseline; gap: 5px; padding: 3px 9px; border: 1px solid var(--line); border-radius: 99px; background: var(--panel-2); font-size: 12.5px; }
.product-batch-facts dt { color: var(--muted); font-weight: 650; }
.product-batch-link { display: inline-flex; align-items: center; gap: 4px; color: var(--accent-text); font-weight: 700; text-decoration: none; }
.product-batch-link:hover { text-decoration: underline; }
.product-batch-link:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
.product-batch-facts dd { margin: 0; color: var(--text); font-weight: 750; }
.detail-fn-sku { margin: 4px 0 0; color: var(--muted); font-size: 12.5px; font-weight: 650; }
.detail-fn-sku code { color: var(--text); font-weight: 800; }
.detail-description > .product-batches-collapse + div { margin-top: 2px; }

.product-batch-top {
  display: flex;
  align-items: center;
  gap: 9px;
}

.product-batch-top strong {
  font-size: 15px;
  color: var(--text);
}

.batch-quantity {
  margin-inline-start: auto;
  color: var(--muted);
  font-size: 13px;
  font-weight: 800;
}

.product-batch-meta {
  display: flex;
  justify-content: space-between;
  gap: 9px;
  margin: 7px 0;
  color: var(--muted);
  font-size: 12.5px;
}

.product-batch-merchants {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.product-batch-merchants span {
  padding: 4px 7px;
  border: 1px solid var(--line);
  border-radius: 6px;
  color: var(--muted);
  background: var(--panel);
  font-size: 12.5px;
}

.product-batch-descriptions { display: grid; gap: 4px; }
.product-batch-description {
  margin: 8px 0;
  padding: 8px 10px;
  border-radius: 7px;
  background: var(--panel-2);
  color: var(--text);
  font-size: 14px;
  font-weight: 500;
  letter-spacing: 0;
  line-height: 1.75;
  white-space: pre-wrap;
}

.product-batch-media { display: flex; flex-wrap: wrap; align-items: flex-start; gap: 10px; }
.original-album-card { display: grid; justify-items: start; gap: 8px; }
.original-album-card a { display: inline-flex; align-items: center; gap: 6px; color: var(--accent-text); font-size: 13px; font-weight: 700; text-decoration: none; }
.product-batch-photo {
  display: block;
  max-width: 180px;
  max-height: 150px;
  object-fit: contain;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--panel);
  margin: 9px 0;
}










.inventory-empty,

.product-color-line {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 10px;
  margin-bottom: 14px;
  color: var(--muted);
  font-size: 13px;
}

.color-dot {
  width: 18px;
  height: 18px;
  display: inline-block;
  border-radius: 50%;
  border: 1px solid color-mix(in srgb, var(--muted-2) 13%, transparent);
  flex-shrink: 0;
}

.product-color-line code {
  color: var(--muted-2);
  font-size: 12.5px;
}

/* Collapsible section headers */

.product-batches-collapse {
  display: flex;
  flex: 1;
  min-width: 0;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 0;
  border: 0;
  background: transparent;
  text-align: start;
  cursor: pointer;
}

.product-batches-collapse > span {
  display: grid;
  gap: 4px;
}

.product-batches-collapse > svg {
  flex-shrink: 0;
  color: var(--muted);
  transition: transform .2s ease;
}

.collapse-chevron-open {
  transform: rotate(180deg);
}

.product-batches-panel > header > .product-batches-collapse {
  align-items: center;
}

@media (max-width: 1050px) {
  .product-row {
      grid-template-columns:
        minmax(190px, 3fr)
        minmax(85px, .8fr)
        minmax(75px, .7fr)
        minmax(115px, 1fr)
        minmax(98px, .9fr)
        auto;
  }
  .product-images-cell {
      display: none;
  }
}

@media (max-width: 760px) {
  .product-overview-strip {
      align-items: flex-start;
      flex-direction: column;
      gap: 9px;
  }
  .overview-actions {
      width: 100%;
      justify-content: space-between;
      flex-wrap: wrap;
  }
  .product-list-toolbar {
      flex-wrap: wrap;
      padding: 12px;
  }
  .product-search {
      max-width: none;
      flex-basis: 100%;
  }
  .stock-filter {
      flex: 1;
  }
  .product-row {
      grid-template-columns: minmax(0, 1fr) auto 30px;
      gap: 8px;
      padding: 11px;
  }
  .product-quantity-cell,
  .product-value-cell {
      display: none;
  }
  .product-status-cell {
      justify-items: end;
  }
  .detail-meta-grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .detail-meta-grid > div:nth-child(3) {
      border-inline-start: 0;
      border-top: 1px solid var(--line);
  }
  .detail-meta-grid > div:nth-child(4) {
      border-top: 1px solid var(--line);
  }
  .generated-gallery {
      grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .generated-image-card img {
      height: 100px;
  }
  .products-pagination {
      align-items: flex-start;
      flex-direction: column;
  }
  .barcode-card > a {
      margin-inline-start: 0;
  }
  .product-batches-panel > header {
      align-items: flex-start;
  }
  .product-batches-collapse {
      align-items: flex-start;
  }
}

@media (max-width: 600px) {
  .detail-heading {
      align-items: flex-start;
      flex-direction: column;
  }
  .detail-heading-actions {
      width: 100%;
  }
}

@media (max-width: 420px) {
  .product-title-copy {
      max-width: 160px;
  }
  .product-thumb {
      height: 45px;
      width: 45px;
  }
  .stock-pill {
      font-size: 11.5px;
      padding: 5px 6px;
  }
  .detail-meta-grid > div {
      padding: 10px;
  }
  .generated-gallery {
      grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .generated-image-card img {
      height: 115px;
  }
  .barcode-art {
      width: 145px;
  }
}

.product-brand {
  color: var(--muted);
  font-size: 12px;
}


.product-batch-skus {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.product-batch-skus li {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border: 1px solid var(--line);
  border-radius: 99px;
  background: var(--panel-3);
  color: var(--muted);
  font-size: 12px;
}

.product-batch-skus code {
  color: var(--text);
  font-weight: 700;
}

/* The variant's barcode: the bars always sit on white so they scan in every theme. */
.product-batch-barcode {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px 12px;
  margin-top: 8px;
}

.product-batch-barcode-art {
  display: grid;
  place-items: center;
  width: 160px;
  height: 56px;
  padding: 4px 8px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: #fff;
}

.product-batch-barcode-art img {
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.product-batch-barcode-copy {
  display: grid;
  gap: 2px;
  min-width: 0;
}

.product-batch-barcode-copy small {
  color: var(--muted-2);
  font-size: 11.5px;
}

.product-batch-barcode-copy code {
  color: var(--text);
  font-size: 13px;
  font-weight: 700;
  letter-spacing: .06em;
  overflow-wrap: anywhere;
}
</style>
