<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Check, ChevronDown, ChevronLeft, ChevronRight, ImageOff, LoaderCircle, Lock, PackageOpen, RefreshCw, Search, X } from '@lucide/vue'
import AdminShell from '../../components/AdminShell.vue'
import AnimatedNumber from '../../components/AnimatedNumber.vue'
import MiniPager from '../../components/common/MiniPager.vue'
import StockSearchResults from '../../components/StockSearchResults.vue'
import { useAdminApi, type AdminCurrentUser, type AdminProduct, type MerchantReceipt, type MerchantSku, type ProductPropBatch } from '../../composables/useAdminApi'
import { useActionToast } from '../../composables/useActionToast'
import { useStockRows } from '../../composables/useStockRows'
import { useStockSearch } from '../../composables/useStockSearch'
import { useCurrentUser } from '../../composables/useCurrentUser'
import { useAppPreferences } from '../../composables/useAppPreferences'
import { useAutosave } from '../../composables/useAutosave'
import { descriptionBoth, descriptionFor } from '../../utils/descriptions'

useSeoMeta({ title: 'Stock In · AI Warehouse', description: 'Add new stock to a product variant, received from one of its merchants.' })

type VariantRef = { product: AdminProduct; batch: ProductPropBatch }

const api = useAdminApi()
const currentUser = useCurrentUser()
const { t, intlLocale, locale } = useAppPreferences()
const pageSize = 20

const user = ref<AdminCurrentUser | null>(null)
const products = ref<AdminProduct[]>([])
const total = ref<number | null>(0)
const hasMore = ref(false)
const page = ref(0)
const search = ref('')
const loading = ref(true)
const error = ref('')
const actionToast = useActionToast()
const expandedId = ref<string | null>(null)
const activeMerchantIds = ref<Set<string> | null>(null) // null: not loaded, the server still validates
const target = ref<VariantRef | null>(null)
const form = ref({ merchantId: '', quantity: '', price: '', note: '' })
const formError = ref('')
const saving = ref(false)
let searchTimer: ReturnType<typeof setTimeout> | undefined
/** Each variant's stock rows that still hold units (opening stock, every Add stock), newest first, paged;
 *  a row withdrawn (or sold) to 0 is no longer listed. The product's variants are paged too. */
const stock = useStockRows()
/** The stock rows matching the search, shown as standalone results (found without opening a product and its variant). */
const hits = useStockSearch()
const newRowId = ref<string | null>(null)
const detail = ref<VariantRef | null>(null) // read-only variant info window
const typeLabel = { initial: 'receiptInitial', stock_in: 'receiptStockIn', adjustment: 'receiptAdjustment' } as const

const canStockIn = computed(() => ['admin', 'dev'].includes(user.value?.role || ''))
const totalPages = computed(() => (total.value === null ? page.value + (hasMore.value ? 2 : 1) : Math.max(1, Math.ceil(total.value / pageSize))))

/* ----------------------------------------------------------------- display helpers */
const media = (url?: string | null) => (url ? api.apiUrl(url) : '')
const productImage = (product: AdminProduct) => media((product.images.find(image => image.image_type === 'original') || product.images[0])?.url || product.image)
const variantImage = (product: AdminProduct, batch: ProductPropBatch) => media(batch.photo_url) || productImage(product)
const productUnits = (product: AdminProduct) => product.product_props.reduce((sum, batch) => sum + batch.quantity, 0)

/* A quantity that changes (a stock-in here, or a live update) flashes once while it counts, like on Stock out. */
const ticked = ref<string[]>([])
const lastQuantities = new Map<string, number>()
let tickTimer: ReturnType<typeof setTimeout> | undefined
watch(() => products.value.flatMap(product => [
  [`product:${product.id}`, productUnits(product)] as const,
  ...product.product_props.map(batch => [`variant:${batch.id}`, batch.quantity] as const),
]), async (quantities) => {
  const changed = quantities.filter(([key, value]) => lastQuantities.has(key) && lastQuantities.get(key) !== value).map(([key]) => key)
  for (const [key, value] of quantities) lastQuantities.set(key, value)
  if (!changed.length) return
  ticked.value = []
  await nextTick() // restart the flash if the same number changes again
  ticked.value = changed
  clearTimeout(tickTimer)
  tickTimer = setTimeout(() => { ticked.value = [] }, 900)
})
const formatNumber = (value: number) => value.toLocaleString(intlLocale.value)
/** Whole numbers while a count tweens to its new value. */
const formatCount = (value: number) => formatNumber(Math.round(value))
/** The variant's merchants a stock-in can come from (active ones, one entry per merchant). */
function variantMerchants(batch: ProductPropBatch): MerchantSku[] {
  const seen = new Set<string>()
  return (batch.merchant_skus || []).filter(entry => {
    if (seen.has(entry.merchant_id) || (activeMerchantIds.value && !activeMerchantIds.value.has(entry.merchant_id))) return false
    seen.add(entry.merchant_id)
    return true
  })
}
/** The variant's price: the unit price of its newest stock row, 0 while it has no stock row. */
const unitPrice = (batch: ProductPropBatch) => batch.stock_price ?? '0.00'
const rowsOf = (batch: ProductPropBatch) => stock.rows[batch.id]
/** A standalone result can get more stock once its product has loaded. */
const canStockInHit = (row: MerchantReceipt) => Boolean(hits.productOf(row) && hits.batchOf(row))
function stockInHit(row: MerchantReceipt) {
  const product = hits.productOf(row)
  const batch = hits.batchOf(row)
  if (product && batch) openStockIn(product, batch)
}
const signed = (value: number) => (value > 0 ? '+' : '') + formatNumber(value)
function formatDate(value?: string | null) {
  return value ? new Intl.DateTimeFormat(intlLocale.value, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value)) : '—'
}
function shortText(text?: string | null, size = 14) {
  const letters = [...(text || '').trim()]
  return letters.length > size ? `${letters.slice(0, size).join('')}...` : letters.join('')
}
function formatMoney(value: string | number, currency = 'EGP') {
  const amount = Number(value)
  if (!Number.isFinite(amount)) return `${value} ${currency}`
  try { return new Intl.NumberFormat(intlLocale.value, { style: 'currency', currency }).format(amount) } catch { return `${amount.toFixed(2)} ${currency}` }
}

/* ----------------------------------------------------------------- data */
async function loadProducts(quiet = false) {
  if (!quiet) loading.value = true
  error.value = ''
  try {
    const result = await api.getProducts({ search: search.value.trim() || undefined, limit: pageSize, offset: page.value * pageSize })
    products.value = result.items
    total.value = result.total
    hasMore.value = result.has_more
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('tryAgain')
  } finally {
    loading.value = false
  }
}

async function loadMerchants() {
  try { activeMerchantIds.value = new Set((await api.getMerchants(false)).items.filter(item => item.is_active).map(item => item.id)) } catch { activeMerchantIds.value = null }
}

// The search and an open Add stock form survive a refresh (auto-save) until the stock is added.
let draftReady = false
const pageDraft = useAutosave('stockIn.page', () => ({ search: search.value, target: target.value, form: form.value }), saved => {
  search.value = typeof saved.search === 'string' ? saved.search : ''
  if (saved.target?.product?.id && saved.target.batch?.id) {
    target.value = saved.target
    form.value = { ...form.value, ...saved.form }
  }
})

/** After a restore, use the freshly loaded variant (its quantity may have changed). */
function refreshTarget() {
  if (!target.value) return
  const product = products.value.find(item => item.id === target.value?.product.id)
  const batch = product?.product_props.find(item => item.id === target.value?.batch.id)
  if (product && batch) target.value = { product, batch }
}

watch(search, () => {
  if (!draftReady) return
  clearTimeout(searchTimer)
  if (!search.value.trim()) hits.clear()
  searchTimer = setTimeout(() => { page.value = 0; void loadProducts(); void hits.load(search.value) }, 300)
})

function toggleProduct(product: AdminProduct) {
  expandedId.value = expandedId.value === product.id ? null : product.id
  if (expandedId.value) void stock.loadVisible(product)
}
const expandedProduct = () => products.value.find(item => item.id === expandedId.value)

function goToPage(next: number) {
  if (next < 0 || next >= totalPages.value || next === page.value) return
  page.value = next
  expandedId.value = null
  void loadProducts()
}

/* ----------------------------------------------------------------- add stock */
function openStockIn(product: AdminProduct, batch: ProductPropBatch) {
  if (!canStockIn.value) return
  const merchants = variantMerchants(batch)
  target.value = { product, batch }
  // Defaults: the variant's price (its newest stock row) and quantity (both can be changed); its colour is fixed.
  form.value = { merchantId: merchants.length === 1 ? merchants[0]!.merchant_id : '', quantity: String(batch.quantity || ''), price: unitPrice(batch), note: '' }
  formError.value = merchants.length ? '' : t('stockInNoMerchants')
}

async function confirmStockIn() {
  if (!target.value || saving.value) return
  const { product, batch } = target.value
  const merchant = variantMerchants(batch).find(item => item.merchant_id === form.value.merchantId)
  const quantity = Number(form.value.quantity)
  const price = String(form.value.price).trim()
  if (!merchant) { formError.value = t('stockInSelectMerchant'); return }
  if (!Number.isSafeInteger(quantity) || quantity < 1) { formError.value = t('stockInQuantityInvalid'); return }
  if (!/^\d{1,10}(\.\d{1,2})?$/.test(price)) { formError.value = t('stockInPriceInvalid'); return }
  saving.value = true
  formError.value = ''
  try {
    const result = await api.stockInVariant(product.id, batch.id, {
      merchant_id: merchant.merchant_id, quantity, unit_price: price, note: form.value.note.trim() || undefined,
    })
    const index = products.value.findIndex(item => item.id === product.id)
    if (index >= 0 && result.product) products.value.splice(index, 1, result.product)
    actionToast.done('stockIn', { name: product.name, count: formatNumber(quantity), merchant: merchant.merchant_name || '' })
    target.value = null
    newRowId.value = result.receipt.id // the new stock row is highlighted (newest first: page 1)
    await Promise.all([stock.load(batch.id, 0), hits.reload()])
  } catch (cause) {
    formError.value = cause instanceof Error ? cause.message : t('stockInFailed')
  } finally {
    saving.value = false
  }
}

function closeStockIn() {
  if (!saving.value) target.value = null
}
const closeOnEscape = (event: KeyboardEvent) => {
  if (event.key !== 'Escape') return
  if (target.value) closeStockIn()
  else detail.value = null
}
const handleProductsChanged = () => {
  if (saving.value) return
  void loadProducts(true).then(() => { const product = expandedProduct(); if (product) void stock.loadVisible(product) })
  void hits.reload()
}
const handleMerchantsChanged = () => { void loadMerchants() }

onMounted(async () => {
  window.addEventListener('keydown', closeOnEscape)
  window.addEventListener('aiwarehouse:products-changed', handleProductsChanged)
  window.addEventListener('aiwarehouse:merchants-changed', handleMerchantsChanged)
  try { user.value = await currentUser.load() } catch { user.value = null }
  if (!canStockIn.value) { error.value = t('stockInAdminDevOnly'); loading.value = false; return }
  await pageDraft.ready
  draftReady = true
  await Promise.all([loadProducts(), loadMerchants(), hits.load(search.value)])
  refreshTarget()
})
onBeforeUnmount(() => {
  clearTimeout(searchTimer)
  clearTimeout(tickTimer)
  window.removeEventListener('keydown', closeOnEscape)
  window.removeEventListener('aiwarehouse:products-changed', handleProductsChanged)
  window.removeEventListener('aiwarehouse:merchants-changed', handleMerchantsChanged)
})
</script>

<template>
  <AdminShell active="stock-in" :title="t('stockIn')" :subtitle="t('stockInSubtitle')">
    <section class="so-toolbar">
      <label class="so-search">
        <Search :size="16" />
        <input v-model="search" type="search" :placeholder="t('searchProducts')" :aria-label="t('searchProducts')" maxlength="160">
      </label>
      <button type="button" class="so-icon-button" :title="t('refresh')" :aria-label="t('refresh')" @click="loadProducts(); hits.reload()">
        <RefreshCw :size="16" />
      </button>
    </section>

    <p v-if="error" class="so-error" role="alert">{{ error }}</p>

    <StockSearchResults
      v-if="canStockIn && search.trim() && hits.rows.value.length"
      mode="in" :rows="hits.rows.value" :total="hits.total.value" :page="hits.page.value" :pages="hits.pages.value" :loading="hits.loading.value"
      :can-act="canStockInHit" :highlight-id="newRowId" @update:page="hits.load(search, $event)" @act="stockInHit"
    />

    <section v-if="canStockIn" class="so-card">
      <div class="so-head si-product-grid" aria-hidden="true">
        <span />
        <span>{{ t('product') }}</span>
        <span>{{ t('variants') }}</span>
        <span>{{ t('quantity') }}</span>
        <span />
      </div>

      <div v-if="loading" class="so-state"><LoaderCircle class="spin" :size="20" />{{ t('loading') }}</div>
      <div v-else-if="!products.length" class="so-state"><PackageOpen :size="26" /><strong>{{ t('noProducts') }}</strong></div>

      <template v-else>
        <article v-for="product in products" :key="product.id" class="so-product" :class="{ open: expandedId === product.id }">
          <button type="button" class="so-product-row si-product-grid" :aria-expanded="expandedId === product.id" :aria-controls="`variants-${product.id}`" @click="toggleProduct(product)">
            <span class="so-thumb">
              <img v-if="productImage(product)" v-lightbox="`product-${product.id}`" :title="t('lightboxHint')" :src="productImage(product)" :alt="product.name" loading="lazy">
              <ImageOff v-else :size="18" />
            </span>
            <span class="so-title"><strong dir="auto">{{ product.name }}</strong><small dir="auto">{{ product.brand || '—' }}</small></span>
            <span class="so-cell" :data-label="t('variants')">{{ formatNumber(product.product_props.length) }}</span>
            <span class="so-cell so-strong" :data-label="t('quantity')"><b :class="{ tick: ticked.includes(`product:${product.id}`) }"><AnimatedNumber :value="productUnits(product)" :format="formatCount" :from-zero="false" /></b></span>
            <ChevronDown class="so-chevron" :size="18" />
          </button>

          <CollapseTransition>
          <div v-if="expandedId === product.id" :id="`variants-${product.id}`" class="so-batches">
            <header class="so-batches-title">
              <strong>{{ t('variants') }} ({{ formatNumber(product.product_props.length) }})</strong>
              <MiniPager class="so-pager-inline" :page="stock.variantPage[product.id] ?? 0" :pages="stock.variantPages(product)" :label="t('variants')" @update:page="stock.showVariantPage(product, $event)" />
            </header>
            <p v-if="!product.product_props.length" class="so-state small">{{ t('noProductBatches') }}</p>
            <template v-else>
              <div class="so-head si-variant-grid" aria-hidden="true">
                <span />
                <span>{{ t('quantity') }}</span>
                <span>{{ t('price') }}</span>
                <span>{{ t('color') }}</span>
                <span>{{ t('description') }}</span>
                <span>{{ t('variantMerchants') }}</span>
                <span />
              </div>
              <Transition :name="`page-${stock.variantDirection[product.id] ?? 'next'}`" mode="out-in">
              <div :key="stock.variantPage[product.id] ?? 0">
              <template v-for="batch in stock.visibleVariants(product)" :key="batch.id">
              <div
                class="so-batch si-variant si-variant-grid"
                role="button"
                tabindex="0"
                :aria-label="`${t('variantDetails')}: ${batch.color_name}`"
                @click="detail = { product, batch }"
                @keydown.enter.self.prevent="detail = { product, batch }"
                @keydown.space.self.prevent="detail = { product, batch }"
              >
                <span class="so-thumb small" :class="{ fallback: !batch.photo_url }">
                  <img v-if="variantImage(product, batch)" v-lightbox="`product-${product.id}`" :title="t('lightboxHint')" :src="variantImage(product, batch)" :alt="batch.color_name" loading="lazy">
                  <ImageOff v-else :size="15" />
                </span>
                <span class="so-cell so-strong" :data-label="t('quantity')"><b :class="{ tick: ticked.includes(`variant:${batch.id}`) }"><AnimatedNumber :value="batch.quantity" :format="formatCount" :from-zero="false" /></b><UBadge v-if="batch.quantity <= 0" :label="t('soldOut')" color="error" variant="subtle" size="sm" class="sold-out-badge" /></span>
                <span class="so-cell" :data-label="t('price')">{{ formatMoney(unitPrice(batch), batch.currency) }}<small class="so-avg" :title="t('avgPriceHint')"> · {{ t('avgPrice') }}: {{ batch.avg_price ? formatMoney(batch.avg_price, batch.currency) : '—' }}</small></span>
                <span class="so-cell so-color" :data-label="t('color')"><i :style="{ backgroundColor: batch.color_hex }" /><bdi>{{ batch.color_name }}</bdi></span>
                <span class="so-cell so-muted so-desc" :data-label="t('description')" :title="descriptionBoth(batch)"><bdi>{{ shortText(descriptionFor(batch, locale)) }}</bdi></span>
                <span class="si-merchants" :data-label="t('variantMerchants')">
                  <span v-for="entry in batch.merchant_skus || []" :key="entry.sku" class="si-chip" :title="entry.sku"><bdi>{{ entry.merchant_name || '—' }}</bdi><code>{{ entry.sku }}</code></span>
                  <span v-if="!batch.merchant_skus?.length" class="so-muted">—</span>
                </span>
                <span class="so-action">
                  <button type="button" class="so-withdraw" :title="t('addStockTitle')" @click.stop="openStockIn(product, batch)">
                    <PackageOpen :size="15" />{{ t('addStock') }}
                  </button>
                </span>
              </div>
              <!-- This variant's stock rows that still hold units: one row per stock received -->
              <div class="si-stocks" :class="{ folded: stock.collapsed[batch.id] }" :aria-label="`${t('stockRecords')}: ${batch.color_name}`">
                <p class="si-stocks-title">
                  <button type="button" class="si-toggle" :aria-expanded="!stock.collapsed[batch.id]" :aria-controls="`stocks-${batch.id}`" :title="t('toggleStockRecords')" @click.stop="stock.toggleCollapsed(batch.id)">
                    <ChevronDown class="si-chevron" :class="{ up: !stock.collapsed[batch.id] }" :size="14" />
                    <strong>{{ t('stockRecords') }} ({{ formatNumber(rowsOf(batch)?.total ?? 0) }})</strong>
                  </button>
                  <span v-if="rowsOf(batch)?.total">{{ t('rowsInStock') }}: <AnimatedNumber :value="rowsOf(batch)!.remaining" :format="formatCount" :from-zero="false" /></span>
                  <MiniPager v-if="!stock.collapsed[batch.id]" class="so-pager-inline" :page="rowsOf(batch)?.page ?? 0" :pages="stock.pages(batch.id)" :label="t('stockRecords')" @update:page="stock.load(batch.id, $event)" />
                </p>
                <CollapseTransition>
                <div v-show="!stock.collapsed[batch.id]" :id="`stocks-${batch.id}`" class="si-collapse-inner">
                <p v-if="!rowsOf(batch) || (rowsOf(batch)!.loading && !rowsOf(batch)!.items.length)" class="so-muted si-stock-empty"><LoaderCircle class="spin" :size="13" /> {{ t('loading') }}</p>
                <p v-else-if="!rowsOf(batch)!.items.length" class="so-muted si-stock-empty">{{ t('noOpenStockRows') }}</p>
                <Transition v-else :name="`page-${rowsOf(batch)!.direction}`" mode="out-in">
                <TransitionGroup :key="rowsOf(batch)!.page" tag="ol" name="stock-row" :class="{ busy: rowsOf(batch)!.loading }">
                  <li v-for="row in rowsOf(batch)!.items" :key="row.id" class="si-stock" :class="{ fresh: row.id === newRowId }">
                    <span class="si-stock-date"><time :datetime="row.received_at || undefined">{{ formatDate(row.received_at) }}</time><small v-if="row.received_by" dir="ltr">{{ row.received_by }}</small></span>
                    <small class="si-type" :class="row.receipt_type">{{ t(typeLabel[row.receipt_type]) }}</small>
                    <span class="si-stock-merchant"><bdi>{{ row.merchant_name || '—' }}</bdi><code v-if="row.sku" dir="ltr">{{ row.sku }}</code></span>
                    <span class="si-qty"><b dir="ltr">{{ signed(row.quantity) }}</b><small v-if="row.remaining_quantity < row.quantity" :class="{ tick: rowsOf(batch)!.changed.includes(row.id) }">{{ t('rowLeft').replace('{count}', formatNumber(row.remaining_quantity)) }}</small></span>
                    <span>× {{ formatMoney(row.unit_price, row.currency) }}</span>
                    <strong>{{ formatMoney(row.total, row.currency) }}</strong>
                  </li>
                </TransitionGroup>
                </Transition>
                </div>
                </CollapseTransition>
              </div>
              </template>
              </div>
              </Transition>
            </template>
          </div>
          </CollapseTransition>
        </article>
      </template>

      <footer v-if="!loading && products.length" class="so-pager">
        <span>{{ t('page') }} {{ formatNumber(page + 1) }} {{ t('of') }} {{ formatNumber(totalPages) }}</span>
        <div>
          <button type="button" class="so-icon-button" :disabled="page === 0" :aria-label="t('previousPage')" @click="goToPage(page - 1)"><ChevronLeft class="flip-rtl" :size="16" /></button>
          <button type="button" class="so-icon-button" :disabled="page + 1 >= totalPages" :aria-label="t('nextPage')" @click="goToPage(page + 1)"><ChevronRight class="flip-rtl" :size="16" /></button>
        </div>
      </footer>
    </section>

    <Teleport to="body">
      <!-- Read-only variant details -->
      <div v-if="detail" class="so-backdrop" @click.self="detail = null">
        <section class="so-modal so-detail" role="dialog" aria-modal="true" aria-labelledby="si-detail-title">
          <header>
            <div><p dir="auto">{{ detail.product.name }}</p><h2 id="si-detail-title">{{ t('variantDetails') }}</h2></div>
            <button type="button" class="so-icon-button" :aria-label="t('cancel')" @click="detail = null"><X :size="18" /></button>
          </header>
          <div class="so-detail-body">
            <figure class="so-detail-image">
              <img v-if="variantImage(detail.product, detail.batch)" v-lightbox :title="t('lightboxHint')" :src="variantImage(detail.product, detail.batch)" :alt="detail.batch.color_name">
              <ImageOff v-else :size="30" />
            </figure>
            <dl class="so-facts">
              <div><dt>{{ t('product') }}</dt><dd dir="auto">{{ detail.product.name }}</dd></div>
              <div><dt>{{ t('color') }}</dt><dd class="so-color"><i :style="{ backgroundColor: detail.batch.color_hex }" />{{ detail.batch.color_name }} <code>{{ detail.batch.color_hex }}</code></dd></div>
              <div><dt>{{ t('currentQuantity') }}</dt><dd>{{ formatNumber(detail.batch.quantity) }} {{ t('units') }}</dd></div>
              <div><dt>{{ t('price') }}</dt><dd>{{ formatMoney(unitPrice(detail.batch), detail.batch.currency) }}</dd></div>
              <div><dt>{{ t('avgPrice') }}</dt><dd>{{ detail.batch.avg_price ? formatMoney(detail.batch.avg_price, detail.batch.currency) : '—' }}</dd></div>
              <div><dt>{{ t('stockRecords') }}</dt><dd>{{ formatNumber(rowsOf(detail.batch)?.total ?? 0) }}</dd></div>
              <div><dt>{{ t('rowsInStock') }}</dt><dd>{{ formatNumber(rowsOf(detail.batch)?.remaining ?? 0) }} {{ t('units') }}</dd></div>
              <div><dt>{{ t('lastStockIn') }}</dt><dd>{{ formatDate(rowsOf(detail.batch)?.page === 0 ? rowsOf(detail.batch)?.items[0]?.received_at : null) }}</dd></div>
              <div><dt>{{ t('createdAt') }}</dt><dd>{{ formatDate(detail.batch.created_at) }}</dd></div>
              <div class="wide"><dt>{{ t('description') }}</dt><dd class="so-pre" dir="auto">{{ descriptionBoth(detail.batch) || '—' }}</dd></div>
              <div class="wide">
                <dt>{{ t('variantMerchants') }}</dt>
                <dd><span v-for="entry in detail.batch.merchant_skus || []" :key="entry.sku" class="si-chip"><bdi>{{ entry.merchant_name || '—' }}</bdi><code>{{ entry.sku }}</code></span><span v-if="!detail.batch.merchant_skus?.length">—</span></dd>
              </div>
            </dl>
          </div>
          <footer class="si-detail-footer">
            <button type="button" class="so-primary" @click="openStockIn(detail.product, detail.batch); detail = null"><PackageOpen :size="15" />{{ t('addStock') }}</button>
          </footer>
        </section>
      </div>

      <div v-if="target" class="so-backdrop" @click.self="closeStockIn">
        <section class="so-modal" role="dialog" aria-modal="true" aria-labelledby="si-title">
          <header>
            <div><p dir="auto">{{ target.product.name }}</p><h2 id="si-title">{{ t('addStockTitle') }}</h2></div>
            <button type="button" class="so-icon-button" :disabled="saving" :aria-label="t('cancel')" @click="closeStockIn"><X :size="18" /></button>
          </header>
          <form novalidate @submit.prevent="confirmStockIn">
            <div class="si-locked">
              <span class="so-color"><i :style="{ backgroundColor: target.batch.color_hex }" /><bdi>{{ target.batch.color_name }}</bdi><code>{{ target.batch.color_hex }}</code></span>
              <small><Lock :size="12" />{{ t('stockInColorLocked') }}</small>
              <span class="so-muted">{{ t('currentQuantity') }}: <b>{{ formatNumber(target.batch.quantity) }}</b> · {{ formatMoney(unitPrice(target.batch), target.batch.currency) }}</span>
            </div>
            <label class="so-field">
              <span>{{ t('stockInFrom') }} * <small class="si-hint">{{ t('stockInMerchantHint') }}</small></span>
              <select v-model="form.merchantId" :disabled="!variantMerchants(target.batch).length" required>
                <option value="" disabled>{{ t('stockInSelectMerchant') }}</option>
                <option v-for="entry in variantMerchants(target.batch)" :key="entry.merchant_id" :value="entry.merchant_id">{{ entry.merchant_name }} · {{ entry.sku }}</option>
              </select>
            </label>
            <div class="si-row">
              <label class="so-field">
                <span>{{ t('stockInQuantity') }} *</span>
                <input v-model="form.quantity" type="number" dir="ltr" lang="en-US" min="1" step="1" inputmode="numeric" required>
              </label>
              <label class="so-field">
                <span>{{ t('stockInPrice') }} ({{ target.batch.currency }}) *</span>
                <input v-model="form.price" type="text" inputmode="decimal" dir="ltr" required>
              </label>
            </div>
            <p class="si-hint">{{ t('stockInPriceHint') }}</p>
            <label class="so-field">
              <span>{{ t('stockInNote') }}</span>
              <input v-model="form.note" type="text" maxlength="1000">
            </label>
            <p v-if="formError" class="so-error" role="alert">{{ formError }}</p>
            <footer>
              <button type="button" class="so-secondary" :disabled="saving" @click="closeStockIn">{{ t('cancel') }}</button>
              <button type="submit" class="so-primary" :disabled="saving || !form.merchantId">
                <LoaderCircle v-if="saving" class="spin" :size="15" /><Check v-else :size="15" />{{ t('addStock') }}
              </button>
            </footer>
          </form>
        </section>
      </div>
    </Teleport>
  </AdminShell>
</template>

<style scoped src="../../assets/css/stock-browser.css"></style>
<style scoped>
.si-product-grid { display: grid; grid-template-columns: 52px minmax(0, 2.6fr) 100px 110px 24px; gap: 14px; align-items: center; }
.si-variant-grid { display: grid; grid-template-columns: 44px 70px minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1.6fr) auto; gap: 12px; align-items: center; }
.si-variant { cursor: pointer; }
/* Quantities flash green: stock went up (premium.css motion-tick). */
.so-strong b { --tick: var(--success); font-weight: inherit; }
.si-variant:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
.si-detail-footer { display: flex; justify-content: flex-end; padding: 0 22px 20px; }
.si-merchants { display: flex; flex-wrap: wrap; gap: 4px; min-width: 0; }
.si-chip { display: inline-flex; align-items: center; gap: 6px; max-width: 100%; padding: 2px 8px; border-radius: 99px; border: 1px solid var(--line); background: var(--panel-2); font-size: 12px; }
.si-chip code { color: var(--muted); font-size: 11px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.si-locked { display: grid; gap: 6px; padding: 10px 12px; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--panel-2); font-size: 13px; }
.si-locked small { display: inline-flex; align-items: center; gap: 5px; color: var(--muted); }
.si-row { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.si-hint { margin: -6px 0 0; color: var(--muted); font-size: 12px; font-weight: 500; }
.so-field .si-hint { margin: 0; }
.so-field select { height: 42px; padding-inline: 10px; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--input-bg); color: var(--text); font: inherit; }
@media (max-width: 900px) {
  .so-head.si-product-grid, .so-head.si-variant-grid { display: none; }
  .si-product-grid { grid-template-columns: 52px minmax(0, 1fr) 24px; }
  .si-product-grid .so-thumb { grid-row: span 3; align-self: start; }
  .si-product-grid .so-cell { grid-column: 2; }
  .si-product-grid .so-chevron { grid-column: 3; grid-row: 1; }
  .si-variant.si-variant-grid { grid-template-columns: 44px minmax(0, 1fr); gap: 6px 12px; border-top: 1px solid var(--line); border-radius: var(--radius-md); margin-bottom: 8px; }
  .si-variant-grid .so-thumb { grid-row: span 5; align-self: start; }
  .si-row { grid-template-columns: 1fr; }
}
</style>
