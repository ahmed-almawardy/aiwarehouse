<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Check, ChevronDown, ChevronLeft, ChevronRight, ImageOff, LoaderCircle, PackageMinus, RefreshCw, Search, X } from '@lucide/vue'
import AdminShell from '../../components/AdminShell.vue'
import AnimatedNumber from '../../components/AnimatedNumber.vue'
import MiniPager from '../../components/common/MiniPager.vue'
import SearchSuggest from '../../components/common/SearchSuggest.vue'
import StockSearchResults from '../../components/StockSearchResults.vue'
import VariantStocksModal from '../../components/VariantStocksModal.vue'
import { prefetchOnIdle } from '../../utils/prefetchOnIdle'
import type { EntityAutocompleteItem } from '~/types/catalog'
import { useAdminApi, type AdminCurrentUser, type AdminMerchant, type AdminProduct, type MerchantReceipt, type ProductPropBatch } from '../../composables/useAdminApi'
import { useActionToast } from '../../composables/useActionToast'
import { useStockRows } from '../../composables/useStockRows'
import { useStockSearch } from '../../composables/useStockSearch'
import { useMerchantsStore } from '../../stores/merchants'
import { useCurrentUser } from '../../composables/useCurrentUser'
import { useAppPreferences } from '../../composables/useAppPreferences'
import { useAutosave } from '../../composables/useAutosave'
import { useFieldErrors } from '../../composables/useFieldErrors'
import { descriptionBoth, descriptionFor } from '../../utils/descriptions'
import { variantLabel } from '../../utils/variantLabel'

useSeoMeta({ title: 'Stock Out · AI Warehouse', description: 'Open product batches and withdraw them to merchants.' })

type BatchRef = { product: AdminProduct; batch: ProductPropBatch }
/** A withdrawal comes out of one stock row (`row`); a variant with no stock rows (older stock) is withdrawn as a whole. */
type WithdrawRef = BatchRef & { row?: MerchantReceipt | null }
/** The pop-up's variant, and the stock to show first (a search result opens on its own stock). */
type StocksRef = BatchRef & { selectId?: string | null }

const api = useAdminApi()
const currentUser = useCurrentUser() // shared signed-in user (useState): one request per page load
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
const merchants = ref<AdminMerchant[]>([])
/** The variant whose stocks pop-up is open (a tab per stock that still holds units, oldest first). */
const stocksOf = ref<StocksRef | null>(null)
const stocksModal = ref<InstanceType<typeof VariantStocksModal> | null>(null)
/** The pop-up follows the freshly loaded variant (its quantities change with every withdrawal). */
const stocksView = computed<StocksRef | null>(() => {
  if (!stocksOf.value) return null
  const id = stocksOf.value.product.id
  // The product listed on this page, else the one loaded with the search results.
  const product = products.value.find(item => item.id === id) ?? hits.productById(id)
  const batch = product?.product_props.find(item => item.id === stocksOf.value!.batch.id)
  return product && batch ? { ...stocksOf.value, product, batch } : stocksOf.value
})
const target = ref<WithdrawRef | null>(null)
/** The product's variants, paged. Their stock rows, and every withdrawal, are in the variant's pop-up.
 *  Stock Out lists everything by created_at, oldest first. */
const stock = useStockRows()
/** The stock rows matching the search, shown as standalone results (found without opening a product and its variant). */
const hits = useStockSearch({ order: 'asc' })
const form = ref({ merchantName: '', merchantId: null as string | null, quantity: '' })
const saving = ref(false)
let searchTimer: ReturnType<typeof setTimeout> | undefined

const canWithdraw = computed(() => ['admin', 'dev'].includes(user.value?.role || ''))
const totalPages = computed(() => (total.value === null ? page.value + (hasMore.value ? 2 : 1) : Math.max(1, Math.ceil(total.value / pageSize))))
const merchantTypeKey: Record<AdminMerchant['merchant_type'], string> = { marketplace: 'marketplace', website: 'websiteMerchant', dealer: 'dealer', other: 'otherMerchant', legacy: 'legacyUnassigned' }
const merchantOptions = computed<EntityAutocompleteItem[]>(() => merchants.value
  .filter(merchant => merchant.is_active)
  .map(merchant => ({ id: merchant.id, label: merchant.name, description: t(merchantTypeKey[merchant.merchant_type] || 'otherMerchant') }))
  .sort((a, b) => a.label.localeCompare(b.label)))

/* ----------------------------------------------------------------- display helpers */
/** The variant's price: the unit price of its newest stock row, 0 while it has no stock row. */
const unitPrice = (batch: ProductPropBatch) => batch.stock_price ?? '0.00'
const available = (batch: ProductPropBatch) => Math.max(0, batch.unassigned_quantity ?? batch.quantity)
const allocated = (batch: ProductPropBatch) => Math.max(0, batch.allocated_quantity ?? batch.quantity - available(batch))
/** What can be withdrawn now: from a stock row, at most what it holds (and what the variant has available). */
const withdrawable = (ref: WithdrawRef) => (ref.row ? Math.min(ref.row.remaining_quantity, available(ref.batch)) : available(ref.batch))
/** A search result opens its variant's pop-up on that stock (it is withdrawn there). */
function openHit(row: MerchantReceipt) {
  const product = hits.productOf(row)
  const batch = hits.batchOf(row)
  if (product && batch) stocksOf.value = { product, batch, selectId: row.id }
}
/** A destination merchant missing from the list is created from the withdraw form (as a "dealer"). */
async function createMerchant(name: string): Promise<EntityAutocompleteItem> {
  const merchant = await useMerchantsStore().create(name)
  merchants.value = [...merchants.value.filter(item => item.id !== merchant.id), merchant]
  return { id: merchant.id, label: merchant.name, description: t(merchantTypeKey[merchant.merchant_type] || 'otherMerchant') }
}
const sourceMerchant = (product: AdminProduct, batch?: ProductPropBatch) => batch?.merchant_from || product.merchant_from || ''
const media = (url?: string | null) => (url ? api.apiUrl(url) : '')
/** The product's photo: its first variant's first photo. */
const productImage = (product: AdminProduct) => media(product.cover_url || (product.images.find(image => image.image_type === 'original') || product.images[0])?.url || product.image)
const batchImage = (product: AdminProduct, batch: ProductPropBatch) => media(batch.photo_url) || productImage(product)
const formatNumber = (value: number) => value.toLocaleString(intlLocale.value)
/** Whole numbers while a count tweens to its new value. */
const formatCount = (value: number) => formatNumber(Math.round(value))
function shortText(text?: string | null, size = 10) {
  const letters = [...(text || '').trim()]
  return letters.length > size ? `${letters.slice(0, size).join('')}...` : letters.join('')
}
function formatMoney(value: string | number, currency = 'EGP') {
  const amount = Number(value)
  if (!Number.isFinite(amount)) return `${value} ${currency}`
  try { return new Intl.NumberFormat(intlLocale.value, { style: 'currency', currency }).format(amount) } catch { return `${amount.toFixed(2)} ${currency}` }
}
function formatDate(value?: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat(intlLocale.value, { dateStyle: 'medium', timeStyle: 'short' }).format(date)
}

/* ----------------------------------------------------------------- data */
let request = 0 // a slow answer never replaces the one asked for after it
async function loadProducts(quiet = false) {
  const ticket = ++request
  if (!quiet) loading.value = true
  error.value = ''
  try {
    const result = await api.getProducts({ search: search.value.trim() || undefined, order: 'asc', limit: pageSize, offset: page.value * pageSize })
    if (ticket !== request) return
    products.value = result.items
    total.value = result.total
    hasMore.value = result.has_more
  } catch (cause) {
    if (ticket === request) error.value = cause instanceof Error ? cause.message : t('tryAgain')
  } finally {
    if (ticket === request) loading.value = false
  }
}

async function loadMerchants() {
  try { merchants.value = (await api.getMerchants(false)).items } catch { merchants.value = [] }
}

// The search and an open withdraw form survive a page refresh (auto-save) until the withdrawal is confirmed.
let draftReady = false
let restoredForm: typeof form.value | null = null
const pageDraft = useAutosave('stockOut.page', () => ({ search: search.value, target: target.value, form: form.value }), saved => {
  search.value = typeof saved.search === 'string' ? saved.search : ''
  if (saved.target?.product?.id && saved.target.batch?.id) {
    target.value = saved.target
    restoredForm = { ...form.value, ...saved.form } // applied once merchants are loaded (the picker matches by name)
  }
})

/** After a restore: use the freshly loaded batch and re-apply the saved merchant/quantity. */
function resumeRestoredWithdraw() {
  if (!target.value) return
  const { product, batch } = target.value
  const freshProduct = products.value.find(item => item.id === product.id)
  const freshBatch = freshProduct?.product_props.find(item => item.id === batch.id)
  if (freshProduct && freshBatch) target.value = { ...target.value, product: freshProduct, batch: freshBatch }
  if (restoredForm) form.value = restoredForm
  restoredForm = null
}

watch(search, () => {
  if (!draftReady) return
  clearTimeout(searchTimer)
  if (!search.value.trim()) hits.clear()
  searchTimer = setTimeout(() => { page.value = 0; void loadProducts(); void hits.load(search.value) }, 300)
})

/** Under the search bar while typing; choosing one searches for it and opens it. */
const suggestions = computed<EntityAutocompleteItem[]>(() => products.value.map(product => ({
  id: product.id, label: product.name, photo: productImage(product) || null,
  description: [product.brand, `${t('batchesCount')}: ${formatNumber(product.product_props.length)}`, `${t('quantity')}: ${formatNumber(product.product_props.reduce((sum, batch) => sum + batch.quantity, 0))}`].filter(Boolean).join(' · '),
})))

function goToPage(next: number) {
  if (next < 0 || next >= totalPages.value || next === page.value) return
  page.value = next
  expandedId.value = null
  void loadProducts()
}

function toggleProduct(product: AdminProduct) {
  expandedId.value = expandedId.value === product.id ? null : product.id
}

/* ----------------------------------------------------------------- withdraw */
const errors = useFieldErrors(() => {
  const { merchantName, merchantId, quantity } = form.value
  const units = Number(quantity)
  return {
    merchant_id: [merchantName, t(merchants.value.some(item => item.id === merchantId && item.is_active) ? '' : 'selectMerchantFirst')],
    quantity: [quantity, t(target.value && Number.isSafeInteger(units) && units >= 1 && units <= withdrawable(target.value) ? '' : 'withdrawQuantityInvalid')],
  }
})
function openWithdraw(product: AdminProduct, batch: ProductPropBatch, row: MerchantReceipt | null = null) {
  const next = { product, batch, row }
  if (!canWithdraw.value || withdrawable(next) === 0) return
  target.value = next
  form.value = { merchantName: '', merchantId: null, quantity: String(withdrawable(next)) }
  errors.reset()
}

async function confirmWithdraw() {
  if (!target.value || saving.value) return
  const { product, batch } = target.value
  const merchant = merchants.value.find(item => item.id === form.value.merchantId && item.is_active)
  const quantity = Number(form.value.quantity)
  if (!errors.check() || !merchant) return
  const row = target.value.row
  saving.value = true
  try {
    const result = await api.withdrawBatch(product.id, batch.id, { merchant_id: merchant.id, quantity, receipt_id: row?.id })
    const index = products.value.findIndex(item => item.id === product.id)
    if (index >= 0 && result.product) products.value.splice(index, 1, result.product)
    actionToast.done('withdrawn', { name: product.name, count: formatNumber(quantity), merchant: merchant.name })
    target.value = null
    // A stock withdrawn to 0 leaves the lists (and its tab in the variant's pop-up).
    await Promise.all([stocksOf.value?.batch.id === batch.id ? stocksModal.value?.reload() : null, hits.reload()])
  } catch (cause) {
    errors.refuse(cause, t('withdrawFailed'))
  } finally {
    saving.value = false
  }
}

function closeWithdraw() {
  if (!saving.value) target.value = null
}

function closeModals(event: KeyboardEvent) {
  if (event.key !== 'Escape') return
  if (target.value) closeWithdraw()
  else stocksOf.value = null
}

const handleProductsChanged = () => {
  if (saving.value) return
  void loadProducts(true)
  void stocksModal.value?.reload()
  void hits.reload()
}
const handleMerchantsChanged = () => { void loadMerchants() }

onMounted(async () => {
  window.addEventListener('keydown', closeModals)
  window.addEventListener('aiwarehouse:products-changed', handleProductsChanged)
  window.addEventListener('aiwarehouse:merchants-changed', handleMerchantsChanged)
  // The merchant picker (and its UI library) is only needed in the withdraw form.
  prefetchOnIdle(() => import('../../components/common/EntityAutocomplete.vue'))
  try { user.value = await currentUser.load() } catch { user.value = null }
  if (!canWithdraw.value) { error.value = t('withdrawAdminDevOnly'); loading.value = false; return }
  await pageDraft.ready
  draftReady = true
  await Promise.all([loadProducts(), loadMerchants(), hits.load(search.value)])
  resumeRestoredWithdraw()
})
onBeforeUnmount(() => {
  clearTimeout(searchTimer)
  window.removeEventListener('keydown', closeModals)
  window.removeEventListener('aiwarehouse:products-changed', handleProductsChanged)
  window.removeEventListener('aiwarehouse:merchants-changed', handleMerchantsChanged)
})
</script>

<template>
  <AdminShell active="stock-out" :title="t('stockOut')" :subtitle="t('stockOutSubtitle')">
    <section class="so-toolbar">
      <SearchSuggest v-slot="{ field }" class="so-search-list" v-model:query="search" :items="suggestions" :loading="loading" fill @pick="expandedId = $event.id">
        <label class="so-search">
          <Search :size="16" />
          <input v-model="search" v-bind="field" type="search" :placeholder="t('searchProducts')" :aria-label="t('searchProducts')" maxlength="160">
        </label>
      </SearchSuggest>
      <button type="button" class="so-icon-button" :title="t('refresh')" :aria-label="t('refresh')" @click="loadProducts(); hits.reload()">
        <RefreshCw :size="16" />
      </button>
    </section>

    <p v-if="error" class="so-error" role="alert">{{ error }}</p>

    <StockSearchResults
      v-if="canWithdraw && search.trim() && hits.rows.value.length"
      mode="out" :rows="hits.rows.value" :total="hits.total.value" :page="hits.page.value" :pages="hits.pages.value" :loading="hits.loading.value"
      @update:page="hits.load(search, $event)" @open="openHit"
    />

    <section v-if="canWithdraw" class="so-card">
      <div class="so-head so-product-grid" aria-hidden="true">
        <span />
        <span>{{ t('product') }}</span>
        <span>{{ t('merchantFrom') }}</span>
        <span>{{ t('batchesCount') }}</span>
        <span>{{ t('quantity') }}</span>
        <span />
      </div>

      <AppLoader v-if="loading" />
      <div v-else-if="!products.length" class="so-state"><PackageMinus :size="26" /><strong>{{ t('noProducts') }}</strong></div>

      <template v-else>
      <article v-for="product in products" :key="product.id" class="so-product" :class="{ open: expandedId === product.id }">
        <button type="button" class="so-product-row so-product-grid" :aria-expanded="expandedId === product.id" :aria-controls="`batches-${product.id}`" @click="toggleProduct(product)">
          <span class="so-thumb">
            <img v-if="productImage(product)" v-lightbox="`product-${product.id}`" :title="t('lightboxHint')" :src="productImage(product)" :alt="product.name" loading="lazy">
            <ImageOff v-else :size="18" />
          </span>
          <span class="so-title"><strong dir="auto">{{ product.name }}</strong><small>{{ [ product.brand].filter(Boolean).join(' · ') || '—' }}</small></span>
          <span class="so-cell" :data-label="t('merchantFrom')">{{ product.merchant_from || '' }}</span>
          <span class="so-cell" :data-label="t('batchesCount')">{{ formatNumber(product.product_props.length) }}</span>
          <ChevronDown class="so-chevron" :size="18" />
        </button>

        <CollapseTransition>
        <div v-if="expandedId === product.id" :id="`batches-${product.id}`" class="so-batches">
          <header class="so-batches-title">
            <strong>{{ t('variants') }} ({{ formatNumber(product.product_props.length) }})</strong><small>{{ t('stockOutRowsHint') }}</small>
            <MiniPager class="so-pager-inline" :page="stock.variantPage[product.id] ?? 0" :pages="stock.variantPages(product)" :label="t('variants')" @update:page="stock.showVariantPage(product, $event)" />
          </header>
          <p v-if="!product.product_props.length" class="so-state small">{{ t('noProductBatches') }}</p>
          <template v-else>
            <div class="so-head so-batch-grid" aria-hidden="true">
              <span />
              <span>{{ t('quantity') }}</span>
              <span>{{ t('price') }}</span>
              <span>{{ t('color') }}</span>
              <span>{{ t('description') }}</span>
              <span>{{ t('merchantFrom') }}</span>
            </div>
            <Transition :name="`page-${stock.variantDirection[product.id] ?? 'next'}`" mode="out-in">
            <div :key="stock.variantPage[product.id] ?? 0">
            <template v-for="batch in stock.visibleVariants(product)" :key="batch.id">
            <div
              class="so-batch so-batch-grid"
              role="button"
              tabindex="0"
              :aria-label="`${t('showVariantStocks')}: ${variantLabel(batch)}`"
              :aria-haspopup="'dialog'"
              @click="stocksOf = { product, batch }"
              @keydown.enter.self.prevent="stocksOf = { product, batch }"
              @keydown.space.self.prevent="stocksOf = { product, batch }"
            >
              <span class="so-thumb small" :class="{ fallback: !batch.photo_url }">
                <img v-if="batchImage(product, batch)" v-lightbox="`product-${product.id}`" :title="t('lightboxHint')" :src="batchImage(product, batch)" :alt="batch.color_name" loading="lazy">
                <ImageOff v-else :size="15" />
              </span>
              <span class="so-cell" :data-label="t('quantity')"><b><AnimatedNumber :value="batch.quantity" :format="formatCount" :from-zero="false" /></b><UBadge v-if="batch.quantity <= 0" :label="t('soldOut')" color="error" variant="subtle" size="sm" class="sold-out-badge" /><small v-if="allocated(batch)"> · {{ formatNumber(available(batch)) }} {{ t('available') }}</small></span>
              <span class="so-cell" :data-label="t('price')">{{ formatMoney(unitPrice(batch), batch.currency) }}<small class="so-avg" :title="t('avgPriceHint')"> · {{ t('avgPrice') }}: {{ batch.avg_price ? formatMoney(batch.avg_price, batch.currency) : '—' }}</small></span>
              <span class="so-cell so-color" :data-label="t('color')"><i :style="{ backgroundColor: batch.color_hex }" /><bdi>{{ variantLabel(batch) }}</bdi></span>
              <span class="so-cell so-muted so-desc" :data-label="t('description')" :title="descriptionBoth(batch)"><bdi>{{ shortText(descriptionFor(batch, locale)) }}</bdi></span>
              <span class="so-cell" :data-label="t('merchantFrom')">{{ sourceMerchant(product, batch) }}</span>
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
      <!-- The variant's stocks: a tab per stock, oldest first; "Withdraw from this stock" opens the form below on top of it -->
      <VariantStocksModal
        v-if="stocksView" ref="stocksModal" mode="out" :product="stocksView.product" :batch="stocksView.batch" :select-id="stocksView.selectId"
        @close="stocksOf = null" @act="openWithdraw(stocksView!.product, stocksView!.batch, $event)"
      />

      <!-- Withdraw form -->
      <div v-if="target" class="so-backdrop" @click.self="closeWithdraw">
        <section class="so-modal so-withdraw-modal" role="dialog" aria-modal="true" aria-labelledby="so-withdraw-title">
          <header>
            <div><p>{{ target.product.name }}</p><h2 id="so-withdraw-title">{{ t('withdrawBatch') }}</h2></div>
            <button type="button" class="so-icon-button" :disabled="saving" :aria-label="t('cancel')" @click="closeWithdraw"><X :size="18" /></button>
          </header>
          <form novalidate @submit.prevent="confirmWithdraw" @focusout="errors.leave">
            <p class="so-summary">
              <span class="so-color"><i :style="{ backgroundColor: target.batch.color_hex }" /><bdi>{{ variantLabel(target.batch) }}</bdi></span>
              <span>{{ formatMoney(unitPrice(target.batch), target.batch.currency) }}</span>
              <span>{{ formatNumber(withdrawable(target)) }} {{ t('available') }}</span>
            </p>
            <p v-if="target.row" class="so-row-summary">
              {{ t('withdrawFromRow') }}: <time :datetime="target.row.received_at || undefined">{{ formatDate(target.row.received_at) }}</time>
              · <bdi>{{ target.row.merchant_name || '—' }}</bdi> · {{ t('rowLeft').replace('{count}', formatNumber(target.row.remaining_quantity)) }}
            </p>
            <div class="so-item"><label class="so-field">
              <span>{{ t('withdrawTo') }} *</span>
              <LazyCommonEntityAutocomplete v-bind="errors.field('merchant_id')" v-model="form.merchantName" v-model:selected-id="form.merchantId" :items="merchantOptions" :placeholder="t('selectMerchant')" :maxlength="160" allow-create :create-option="createMerchant" :create-label="t('invCreateMerchant')" />
            </label><FieldError :errors="errors" name="merchant_id" /></div>
            <div class="so-item"><label class="so-field">
              <span>{{ t('withdrawQuantity') }} *</span>
              <input v-model="form.quantity" v-bind="errors.field('quantity')" type="number" dir="ltr" lang="en-US" min="1" :max="withdrawable(target)" step="1" required>
            </label><FieldError :errors="errors" name="quantity" /></div>
            <p v-if="errors.rest()" class="so-error" role="alert">{{ errors.rest() }}</p>
            <footer>
              <button type="button" class="so-secondary" :disabled="saving" @click="closeWithdraw">{{ t('cancel') }}</button>
              <button type="submit" class="so-primary" :disabled="saving">
                <LoaderCircle v-if="saving" class="spin" :size="15" /><Check v-else :size="15" />{{ t('confirmWithdraw') }}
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
.so-row-summary { margin: -4px 0 0; padding: 8px 10px; border-radius: var(--radius-sm); background: var(--panel-2); color: var(--muted); font-size: 12.5px; }
</style>
