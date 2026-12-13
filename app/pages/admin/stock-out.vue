<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Check, ChevronDown, ChevronLeft, ChevronRight, ImageOff, LoaderCircle, PackageMinus, RefreshCw, Search, X } from '@lucide/vue'
import AdminShell from '../../components/AdminShell.vue'
import AnimatedNumber from '../../components/AnimatedNumber.vue'
import MiniPager from '../../components/common/MiniPager.vue'
import StockSearchResults from '../../components/StockSearchResults.vue'
import { prefetchOnIdle } from '../../utils/prefetchOnIdle'
import type { EntityAutocompleteItem } from '~/types/catalog'
import { useAdminApi, type AdminCurrentUser, type AdminMerchant, type AdminProduct, type MerchantReceipt, type ProductPropBatch } from '../../composables/useAdminApi'
import { useStockRows } from '../../composables/useStockRows'
import { useStockSearch } from '../../composables/useStockSearch'
import { useMerchantsStore } from '../../stores/merchants'
import { useCurrentUser } from '../../composables/useCurrentUser'
import { useAppPreferences } from '../../composables/useAppPreferences'
import { useAutosave } from '../../composables/useAutosave'
import { descriptionBoth, descriptionFor } from '../../utils/descriptions'

useSeoMeta({ title: 'Stock Out · AI Warehouse', description: 'Open product batches and withdraw them to merchants.' })

type BatchRef = { product: AdminProduct; batch: ProductPropBatch }
/** A withdrawal comes out of one stock row (`row`); a variant with no stock rows (older stock) is withdrawn as a whole. */
type WithdrawRef = BatchRef & { row?: MerchantReceipt | null }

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
const notice = ref('')
const expandedId = ref<string | null>(null)
const merchants = ref<AdminMerchant[]>([])
const detail = ref<BatchRef | null>(null)
const target = ref<WithdrawRef | null>(null)
/** Each variant's stock rows that still hold units, paged (a row withdrawn to 0 is no longer listed); variants are paged too.
 *  Stock Out lists everything by created_at, oldest first (products, variants and stock rows). */
const stock = useStockRows({ order: 'asc' })
/** The stock rows matching the search, shown as standalone results (found without opening a product and its variant). */
const hits = useStockSearch({ order: 'asc' })
const typeLabel = { initial: 'receiptInitial', stock_in: 'receiptStockIn', adjustment: 'receiptAdjustment' } as const
const form = ref({ merchantName: '', merchantId: null as string | null, quantity: '' })
const formError = ref('')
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
const totalValue = (batch: ProductPropBatch) => batch.batch_total_value ?? '0.00'
const available = (batch: ProductPropBatch) => Math.max(0, batch.unassigned_quantity ?? batch.quantity)
const allocated = (batch: ProductPropBatch) => Math.max(0, batch.allocated_quantity ?? batch.quantity - available(batch))
/** What can be withdrawn now: from a stock row, at most what it holds (and what the variant has available). */
const withdrawable = (ref: WithdrawRef) => (ref.row ? Math.min(ref.row.remaining_quantity, available(ref.batch)) : available(ref.batch))
const rowsOf = (batch: ProductPropBatch) => stock.rows[batch.id]
/** A standalone result can be withdrawn once its product has loaded and the stock row (and variant) still has units. */
function canWithdrawHit(row: MerchantReceipt) {
  const product = hits.productOf(row)
  const batch = hits.batchOf(row)
  return Boolean(product && batch && withdrawable({ product, batch, row }) > 0)
}
function withdrawHit(row: MerchantReceipt) {
  const product = hits.productOf(row)
  const batch = hits.batchOf(row)
  if (product && batch) openWithdraw(product, batch, row)
}
/** A destination merchant missing from the list is created from the withdraw form (as a "dealer"). */
async function createMerchant(name: string): Promise<EntityAutocompleteItem> {
  const merchant = await useMerchantsStore().create(name)
  merchants.value = [...merchants.value.filter(item => item.id !== merchant.id), merchant]
  return { id: merchant.id, label: merchant.name, description: t(merchantTypeKey[merchant.merchant_type] || 'otherMerchant') }
}
const sourceMerchant = (product: AdminProduct, batch?: ProductPropBatch) => batch?.merchant_from || product.merchant_from || ''
const media = (url?: string | null) => (url ? api.apiUrl(url) : '')
const productImage = (product: AdminProduct) => media((product.images.find(image => image.image_type === 'original') || product.images[0])?.url || product.image)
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
async function loadProducts(quiet = false) {
  if (!quiet) loading.value = true
  error.value = ''
  try {
    const result = await api.getProducts({ search: search.value.trim() || undefined, order: 'asc', limit: pageSize, offset: page.value * pageSize })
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

function goToPage(next: number) {
  if (next < 0 || next >= totalPages.value || next === page.value) return
  page.value = next
  expandedId.value = null
  void loadProducts()
}

function toggleProduct(product: AdminProduct) {
  expandedId.value = expandedId.value === product.id ? null : product.id
  if (expandedId.value) void stock.loadVisible(product)
}
const expandedProduct = () => products.value.find(item => item.id === expandedId.value)

/* ----------------------------------------------------------------- withdraw */
function openWithdraw(product: AdminProduct, batch: ProductPropBatch, row: MerchantReceipt | null = null) {
  const next = { product, batch, row }
  if (!canWithdraw.value || withdrawable(next) === 0) return
  target.value = next
  form.value = { merchantName: '', merchantId: null, quantity: String(withdrawable(next)) }
  formError.value = ''
}

async function confirmWithdraw() {
  if (!target.value || saving.value) return
  const { product, batch } = target.value
  const merchant = merchants.value.find(item => item.id === form.value.merchantId && item.is_active)
  const quantity = Number(form.value.quantity)
  if (!merchant) { formError.value = t('selectMerchantFirst'); return }
  if (!Number.isSafeInteger(quantity) || quantity < 1 || quantity > withdrawable(target.value)) { formError.value = t('withdrawQuantityInvalid'); return }
  const row = target.value.row
  saving.value = true
  formError.value = ''
  try {
    const result = await api.withdrawBatch(product.id, batch.id, { merchant_id: merchant.id, quantity, receipt_id: row?.id })
    const index = products.value.findIndex(item => item.id === product.id)
    if (index >= 0 && result.product) products.value.splice(index, 1, result.product)
    notice.value = `${t('withdrawSuccess')} ${formatNumber(quantity)} ${t('units')} · ${merchant.name}`
    target.value = null
    await Promise.all([stock.load(batch.id), hits.reload()]) // a row withdrawn to 0 leaves the lists
  } catch (cause) {
    formError.value = cause instanceof Error ? cause.message : t('withdrawFailed')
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
  else detail.value = null
}

const handleProductsChanged = () => {
  if (saving.value) return
  void loadProducts(true).then(() => { const product = expandedProduct(); if (product) void stock.loadVisible(product) })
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
      <label class="so-search">
        <Search :size="16" />
        <input v-model="search" type="search" :placeholder="t('searchProducts')" :aria-label="t('searchProducts')" maxlength="160">
      </label>
      <button type="button" class="so-icon-button" :title="t('refresh')" :aria-label="t('refresh')" @click="loadProducts(); hits.reload()">
        <RefreshCw :size="16" />
      </button>
    </section>

    <Transition name="notice-fade"><p v-if="notice" class="so-notice" role="status">{{ notice }}<button type="button" :aria-label="t('cancel')" @click="notice = ''"><X :size="14" /></button></p></Transition>
    <p v-if="error" class="so-error" role="alert">{{ error }}</p>

    <StockSearchResults
      v-if="canWithdraw && search.trim() && hits.rows.value.length"
      mode="out" :rows="hits.rows.value" :total="hits.total.value" :page="hits.page.value" :pages="hits.pages.value" :loading="hits.loading.value"
      :can-act="canWithdrawHit" @update:page="hits.load(search, $event)" @act="withdrawHit"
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

      <div v-if="loading" class="so-state"><LoaderCircle class="spin" :size="20" />{{ t('loading') }}</div>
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
              <span />
            </div>
            <Transition :name="`page-${stock.variantDirection[product.id] ?? 'next'}`" mode="out-in">
            <div :key="stock.variantPage[product.id] ?? 0">
            <template v-for="batch in stock.visibleVariants(product)" :key="batch.id">
            <div
              class="so-batch so-batch-grid"
              role="button"
              tabindex="0"
              :aria-label="`${t('batchDetails')}: ${batch.color_name}`"
              @click="detail = { product, batch }"
              @keydown.enter.self.prevent="detail = { product, batch }"
              @keydown.space.self.prevent="detail = { product, batch }"
            >
              <span class="so-thumb small" :class="{ fallback: !batch.photo_url }">
                <img v-if="batchImage(product, batch)" v-lightbox="`product-${product.id}`" :title="t('lightboxHint')" :src="batchImage(product, batch)" :alt="batch.color_name" loading="lazy">
                <ImageOff v-else :size="15" />
              </span>
              <span class="so-cell" :data-label="t('quantity')"><b><AnimatedNumber :value="batch.quantity" :format="formatCount" :from-zero="false" /></b><UBadge v-if="batch.quantity <= 0" :label="t('soldOut')" color="error" variant="subtle" size="sm" class="sold-out-badge" /><small v-if="allocated(batch)"> · {{ formatNumber(available(batch)) }} {{ t('available') }}</small></span>
              <span class="so-cell" :data-label="t('price')">{{ formatMoney(unitPrice(batch), batch.currency) }}<small class="so-avg" :title="t('avgPriceHint')"> · {{ t('avgPrice') }}: {{ batch.avg_price ? formatMoney(batch.avg_price, batch.currency) : '—' }}</small></span>
              <span class="so-cell so-color" :data-label="t('color')"><i :style="{ backgroundColor: batch.color_hex }" /><bdi>{{ batch.color_name }}</bdi></span>
              <span class="so-cell so-muted so-desc" :data-label="t('description')" :title="descriptionBoth(batch)"><bdi>{{ shortText(descriptionFor(batch, locale)) }}</bdi></span>
              <span class="so-cell" :data-label="t('merchantFrom')">{{ sourceMerchant(product, batch) }}</span>
              <span class="so-action">
                <!-- Withdrawals are made from a stock row below; a variant without stock rows (older stock) as a whole. -->
                <button v-if="rowsOf(batch) && !rowsOf(batch)!.loading && !rowsOf(batch)!.total" type="button" class="so-withdraw" :disabled="available(batch) === 0" :title="available(batch) === 0 ? t('nothingToWithdraw') : t('withdrawBatch')" @click.stop="openWithdraw(product, batch)">
                  <PackageMinus :size="15" />{{ t('withdraw') }}
                </button>
              </span>
            </div>
            <!-- This variant's stock rows that still hold units: withdraw from one; a row withdrawn to 0 is no longer listed. -->
            <div v-if="!rowsOf(batch) || rowsOf(batch)!.total || rowsOf(batch)!.loading" class="si-stocks" :class="{ folded: stock.collapsed[batch.id] }" :aria-label="`${t('stockRecords')}: ${batch.color_name}`">
              <p class="si-stocks-title">
                <button type="button" class="si-toggle" :aria-expanded="!stock.collapsed[batch.id]" :aria-controls="`stocks-${batch.id}`" :title="t('toggleStockRecords')" @click.stop="stock.toggleCollapsed(batch.id)">
                  <ChevronDown class="si-chevron" :class="{ up: !stock.collapsed[batch.id] }" :size="14" />
                  <strong>{{ t('stockRecords') }} ({{ formatNumber(rowsOf(batch)?.total ?? 0) }})</strong>
                </button>
                <span v-if="rowsOf(batch)?.total">{{ t('rowsInStock') }}: <AnimatedNumber :value="rowsOf(batch)!.remaining" :format="formatCount" :from-zero="false" /></span>
                <MiniPager v-if="!stock.collapsed[batch.id]" class="so-pager-inline" :page="rowsOf(batch)?.page ?? 0" :pages="stock.pages(batch.id)" :label="t('stockRecords')" @update:page="stock.load(batch.id, $event)" />
              </p>
              <div class="si-collapse" :class="{ closed: stock.collapsed[batch.id] }">
              <div :id="`stocks-${batch.id}`" class="si-collapse-inner" v-bind="stock.collapsed[batch.id] ? { inert: true } : {}">
              <p v-if="!rowsOf(batch) || (rowsOf(batch)!.loading && !rowsOf(batch)!.items.length)" class="so-muted si-stock-empty"><LoaderCircle class="spin" :size="13" /> {{ t('loading') }}</p>
              <Transition v-else :name="`page-${rowsOf(batch)!.direction}`" mode="out-in">
              <TransitionGroup :key="rowsOf(batch)!.page" tag="ol" name="stock-row" :class="{ busy: rowsOf(batch)!.loading }">
                <li v-for="row in rowsOf(batch)!.items" :key="row.id" class="si-stock">
                  <span class="si-stock-date"><time :datetime="row.received_at || undefined">{{ formatDate(row.received_at) }}</time><small v-if="row.received_by" dir="ltr">{{ row.received_by }}</small></span>
                  <small class="si-type" :class="row.receipt_type">{{ t(typeLabel[row.receipt_type]) }}</small>
                  <span class="si-stock-merchant"><bdi>{{ row.merchant_name || '—' }}</bdi><code v-if="row.sku" dir="ltr">{{ row.sku }}</code></span>
                  <span class="si-qty"><b :class="{ tick: rowsOf(batch)!.changed.includes(row.id) }">{{ formatNumber(row.remaining_quantity) }}</b><small v-if="row.remaining_quantity < row.quantity">{{ t('rowOfReceived').replace('{count}', formatNumber(row.quantity)) }}</small></span>
                  <span>× {{ formatMoney(row.unit_price, row.currency) }}</span>
                  <span class="so-action">
                    <button type="button" class="so-withdraw small" :disabled="withdrawable({ product, batch, row }) === 0" :title="withdrawable({ product, batch, row }) === 0 ? t('nothingToWithdraw') : t('withdrawRow')" @click.stop="openWithdraw(product, batch, row)">
                      <PackageMinus :size="14" />{{ t('withdraw') }}
                    </button>
                  </span>
                </li>
              </TransitionGroup>
              </Transition>
              </div>
              </div>
            </div>
            </template>
            </div>
            </Transition>
          </template>
        </div>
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
      <!-- Read-only batch details -->
      <div v-if="detail" class="so-backdrop" @click.self="detail = null">
        <section class="so-modal so-detail" role="dialog" aria-modal="true" aria-labelledby="so-detail-title">
          <header>
            <div><p>{{ detail.product.name }}</p><h2 id="so-detail-title">{{ t('batchDetails') }}</h2></div>
            <button type="button" class="so-icon-button" :aria-label="t('cancel')" @click="detail = null"><X :size="18" /></button>
          </header>
          <div class="so-detail-body">
            <figure class="so-detail-image">
              <img v-if="batchImage(detail.product, detail.batch)" v-lightbox :title="t('lightboxHint')" :src="batchImage(detail.product, detail.batch)" :alt="detail.batch.color_name">
              <ImageOff v-else :size="30" />
            </figure>
            <dl class="so-facts">
              <div><dt>{{ t('product') }}</dt><dd>{{ detail.product.name }}</dd></div>
              <div><dt>{{ t('color') }}</dt><dd class="so-color"><i :style="{ backgroundColor: detail.batch.color_hex }" />{{ detail.batch.color_name }} <code>{{ detail.batch.color_hex }}</code></dd></div>
              <div><dt>{{ t('quantity') }}</dt><dd>{{ formatNumber(detail.batch.quantity) }} {{ t('units') }}</dd></div>
              <div><dt>{{ t('available') }}</dt><dd>{{ formatNumber(available(detail.batch)) }}</dd></div>
              <div><dt>{{ t('heldByMerchants') }}</dt><dd>{{ formatNumber(allocated(detail.batch)) }}</dd></div>
              <div><dt>{{ t('price') }}</dt><dd>{{ formatMoney(unitPrice(detail.batch), detail.batch.currency) }}</dd></div>
              <div><dt>{{ t('avgPrice') }}</dt><dd>{{ detail.batch.avg_price ? formatMoney(detail.batch.avg_price, detail.batch.currency) : '—' }}</dd></div>
              <div><dt>{{ t('batchTotalValue') }}</dt><dd>{{ totalValue(detail.batch) ? formatMoney(totalValue(detail.batch)!, detail.batch.currency) : '—' }}</dd></div>
              <div><dt>{{ t('merchantFrom') }}</dt><dd>{{ sourceMerchant(detail.product, detail.batch) || '—' }}</dd></div>
              <div><dt>{{ t('createdAt') }}</dt><dd>{{ formatDate(detail.batch.created_at) }}</dd></div>
              <div class="wide"><dt>{{ t('description') }}</dt><dd class="so-pre" dir="auto">{{ descriptionBoth(detail.batch) || '—' }}</dd></div>
              <div v-if="detail.batch.merchant_stocks.length" class="wide">
                <dt>{{ t('merchantInventory') }}</dt>
                <dd><span v-for="stock in detail.batch.merchant_stocks" :key="stock.merchant_id" class="so-chip">{{ stock.merchant_name || '—' }} · {{ formatNumber(stock.quantity) }}</span></dd>
              </div>
            </dl>
          </div>
        </section>
      </div>

      <!-- Withdraw form -->
      <div v-if="target" class="so-backdrop" @click.self="closeWithdraw">
        <section class="so-modal so-withdraw-modal" role="dialog" aria-modal="true" aria-labelledby="so-withdraw-title">
          <header>
            <div><p>{{ target.product.name }}</p><h2 id="so-withdraw-title">{{ t('withdrawBatch') }}</h2></div>
            <button type="button" class="so-icon-button" :disabled="saving" :aria-label="t('cancel')" @click="closeWithdraw"><X :size="18" /></button>
          </header>
          <form @submit.prevent="confirmWithdraw">
            <p class="so-summary">
              <span class="so-color"><i :style="{ backgroundColor: target.batch.color_hex }" />{{ target.batch.color_name }}</span>
              <span>{{ formatMoney(unitPrice(target.batch), target.batch.currency) }}</span>
              <span>{{ formatNumber(withdrawable(target)) }} {{ t('available') }}</span>
            </p>
            <p v-if="target.row" class="so-row-summary">
              {{ t('withdrawFromRow') }}: <time :datetime="target.row.received_at || undefined">{{ formatDate(target.row.received_at) }}</time>
              · <bdi>{{ target.row.merchant_name || '—' }}</bdi> · {{ t('rowLeft').replace('{count}', formatNumber(target.row.remaining_quantity)) }}
            </p>
            <label class="so-field">
              <span>{{ t('withdrawTo') }} *</span>
              <LazyCommonEntityAutocomplete v-model="form.merchantName" v-model:selected-id="form.merchantId" :items="merchantOptions" :placeholder="t('selectMerchant')" :maxlength="160" allow-create :create-option="createMerchant" :create-label="t('invCreateMerchant')" />
            </label>
            <label class="so-field">
              <span>{{ t('withdrawQuantity') }} *</span>
              <input v-model="form.quantity" type="number" lang="en-US" min="1" :max="withdrawable(target)" step="1" required>
            </label>
            <p v-if="formError" class="so-error" role="alert">{{ formError }}</p>
            <footer>
              <button type="button" class="so-secondary" :disabled="saving" @click="closeWithdraw">{{ t('cancel') }}</button>
              <button type="submit" class="so-primary" :disabled="saving || !form.merchantId">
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
.si-stock .so-action { justify-self: end; }
</style>
