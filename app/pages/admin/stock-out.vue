<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Check, ChevronDown, ChevronLeft, ChevronRight, ImageOff, LoaderCircle, PackageMinus, RefreshCw, Search, X } from '@lucide/vue'
import AdminShell from '../../components/AdminShell.vue'
import { prefetchOnIdle } from '../../utils/prefetchOnIdle'
import type { EntityAutocompleteItem } from '~/types/catalog'
import { useAdminApi, type AdminCurrentUser, type AdminMerchant, type AdminProduct, type ProductPropBatch } from '../../composables/useAdminApi'
import { useCurrentUser } from '../../composables/useCurrentUser'
import { useAppPreferences } from '../../composables/useAppPreferences'
import { useAutosave } from '../../composables/useAutosave'

useSeoMeta({ title: 'Stock Out · CatalogAI', description: 'Open product batches and withdraw them to merchants.' })

type BatchRef = { product: AdminProduct; batch: ProductPropBatch }

const api = useAdminApi()
const currentUser = useCurrentUser() // shared signed-in user (useState): one request per page load
const { t, intlLocale } = useAppPreferences()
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
const target = ref<BatchRef | null>(null)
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
const available = (batch: ProductPropBatch) => Math.max(0, batch.unassigned_quantity ?? batch.quantity)
const allocated = (batch: ProductPropBatch) => Math.max(0, batch.allocated_quantity ?? batch.quantity - available(batch))
const sourceMerchant = (product: AdminProduct, batch?: ProductPropBatch) => batch?.merchant_from || product.merchant_from || ''
const media = (url?: string | null) => (url ? api.apiUrl(url) : '')
const productImage = (product: AdminProduct) => media((product.images.find(image => image.image_type === 'original') || product.images[0])?.url || product.image)
const batchImage = (product: AdminProduct, batch: ProductPropBatch) => media(batch.photo_url) || productImage(product)
const formatNumber = (value: number) => value.toLocaleString(intlLocale.value)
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
  if (freshProduct && freshBatch) target.value = { product: freshProduct, batch: freshBatch }
  if (restoredForm) form.value = restoredForm
  restoredForm = null
}

watch(search, () => {
  if (!draftReady) return
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => { page.value = 0; void loadProducts() }, 300)
})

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
function openWithdraw(product: AdminProduct, batch: ProductPropBatch) {
  if (!canWithdraw.value || available(batch) === 0) return
  target.value = { product, batch }
  form.value = { merchantName: '', merchantId: null, quantity: String(available(batch)) }
  formError.value = ''
}

async function confirmWithdraw() {
  if (!target.value || saving.value) return
  const { product, batch } = target.value
  const merchant = merchants.value.find(item => item.id === form.value.merchantId && item.is_active)
  const quantity = Number(form.value.quantity)
  if (!merchant) { formError.value = t('selectMerchantFirst'); return }
  if (!Number.isSafeInteger(quantity) || quantity < 1 || quantity > available(batch)) { formError.value = t('withdrawQuantityInvalid'); return }
  saving.value = true
  formError.value = ''
  try {
    const result = await api.withdrawBatch(product.id, batch.id, { merchant_id: merchant.id, quantity })
    const index = products.value.findIndex(item => item.id === product.id)
    if (index >= 0 && result.product) products.value.splice(index, 1, result.product)
    notice.value = `${t('withdrawSuccess')} ${formatNumber(quantity)} ${t('units')} · ${merchant.name}`
    target.value = null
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

const handleProductsChanged = () => { if (!saving.value) void loadProducts(true) }
const handleMerchantsChanged = () => { void loadMerchants() }

onMounted(async () => {
  window.addEventListener('keydown', closeModals)
  window.addEventListener('catalogai:products-changed', handleProductsChanged)
  window.addEventListener('catalogai:merchants-changed', handleMerchantsChanged)
  // The merchant picker (and its UI library) is only needed in the withdraw form.
  prefetchOnIdle(() => import('../../components/common/EntityAutocomplete.vue'))
  try { user.value = await currentUser.load() } catch { user.value = null }
  if (!canWithdraw.value) { error.value = t('withdrawAdminDevOnly'); loading.value = false; return }
  await pageDraft.ready
  draftReady = true
  await Promise.all([loadProducts(), loadMerchants()])
  resumeRestoredWithdraw()
})
onBeforeUnmount(() => {
  clearTimeout(searchTimer)
  window.removeEventListener('keydown', closeModals)
  window.removeEventListener('catalogai:products-changed', handleProductsChanged)
  window.removeEventListener('catalogai:merchants-changed', handleMerchantsChanged)
})
</script>

<template>
  <AdminShell active="stock-out" :title="t('stockOut')" :subtitle="t('stockOutSubtitle')">
    <section class="so-toolbar">
      <label class="so-search">
        <Search :size="16" />
        <input v-model="search" type="search" :placeholder="t('searchProducts')" :aria-label="t('searchProducts')" maxlength="160">
      </label>
      <button type="button" class="so-icon-button" :title="t('refresh')" :aria-label="t('refresh')" @click="loadProducts()">
        <RefreshCw :size="16" />
      </button>
    </section>

    <p v-if="notice" class="so-notice" role="status">{{ notice }}<button type="button" :aria-label="t('cancel')" @click="notice = ''"><X :size="14" /></button></p>
    <p v-if="error" class="so-error" role="alert">{{ error }}</p>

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
            <img v-if="productImage(product)" :src="productImage(product)" :alt="product.name" loading="lazy">
            <ImageOff v-else :size="18" />
          </span>
          <span class="so-title"><strong dir="auto">{{ product.name }}</strong><small>{{ [ product.brand].filter(Boolean).join(' · ') || '—' }}</small></span>
          <span class="so-cell" :data-label="t('merchantFrom')">{{ product.merchant_from || '' }}</span>
          <span class="so-cell" :data-label="t('batchesCount')">{{ formatNumber(product.product_props.length) }}</span>
          <ChevronDown class="so-chevron" :size="18" />
        </button>

        <div v-if="expandedId === product.id" :id="`batches-${product.id}`" class="so-batches">
          <header class="so-batches-title"><strong>{{ t('variants') }}</strong><small>{{ t('variantsHint') }}</small></header>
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
            <div
              v-for="batch in product.product_props"
              :key="batch.id"
              class="so-batch so-batch-grid"
              role="button"
              tabindex="0"
              :aria-label="`${t('batchDetails')}: ${batch.color_name}`"
              @click="detail = { product, batch }"
              @keydown.enter.self.prevent="detail = { product, batch }"
              @keydown.space.self.prevent="detail = { product, batch }"
            >
              <span class="so-thumb small" :class="{ fallback: !batch.photo_url }">
                <img v-if="batchImage(product, batch)" :src="batchImage(product, batch)" :alt="batch.color_name" loading="lazy">
                <ImageOff v-else :size="15" />
              </span>
              <span class="so-cell" :data-label="t('quantity')"><b>{{ formatNumber(batch.quantity) }}</b><small v-if="allocated(batch)"> · {{ formatNumber(available(batch)) }} {{ t('available') }}</small></span>
              <span class="so-cell" :data-label="t('price')">{{ formatMoney(batch.price, batch.currency) }}</span>
              <span class="so-cell so-color" :data-label="t('color')"><i :style="{ backgroundColor: batch.color_hex }" /><bdi>{{ batch.color_name }}</bdi></span>
              <span class="so-cell so-muted" :data-label="t('description')" :title="batch.description || ''"><bdi>{{ shortText(batch.description) }}</bdi></span>
              <span class="so-cell" :data-label="t('merchantFrom')">{{ sourceMerchant(product, batch) }}</span>
              <span class="so-action">
                <button type="button" class="so-withdraw" :disabled="available(batch) === 0" :title="available(batch) === 0 ? t('nothingToWithdraw') : t('withdrawBatch')" @click.stop="openWithdraw(product, batch)">
                  <PackageMinus :size="15" />{{ t('withdraw') }}
                </button>
              </span>
            </div>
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
              <img v-if="batchImage(detail.product, detail.batch)" :src="batchImage(detail.product, detail.batch)" :alt="detail.batch.color_name">
              <ImageOff v-else :size="30" />
            </figure>
            <dl class="so-facts">
              <div><dt>{{ t('product') }}</dt><dd>{{ detail.product.name }}</dd></div>
              <div><dt>{{ t('color') }}</dt><dd class="so-color"><i :style="{ backgroundColor: detail.batch.color_hex }" />{{ detail.batch.color_name }} <code>{{ detail.batch.color_hex }}</code></dd></div>
              <div><dt>{{ t('quantity') }}</dt><dd>{{ formatNumber(detail.batch.quantity) }} {{ t('units') }}</dd></div>
              <div><dt>{{ t('available') }}</dt><dd>{{ formatNumber(available(detail.batch)) }}</dd></div>
              <div><dt>{{ t('heldByMerchants') }}</dt><dd>{{ formatNumber(allocated(detail.batch)) }}</dd></div>
              <div><dt>{{ t('price') }}</dt><dd>{{ formatMoney(detail.batch.price, detail.batch.currency) }}</dd></div>
              <div><dt>{{ t('batchTotalValue') }}</dt><dd>{{ detail.batch.batch_total_value ? formatMoney(detail.batch.batch_total_value, detail.batch.currency) : '—' }}</dd></div>
              <div><dt>{{ t('merchantFrom') }}</dt><dd>{{ sourceMerchant(detail.product, detail.batch) || '—' }}</dd></div>
              <div><dt>{{ t('createdAt') }}</dt><dd>{{ formatDate(detail.batch.created_at) }}</dd></div>
              <div class="wide"><dt>{{ t('description') }}</dt><dd class="so-pre" dir="auto">{{ detail.batch.description || '—' }}</dd></div>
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
              <span>{{ formatMoney(target.batch.price, target.batch.currency) }}</span>
              <span>{{ formatNumber(available(target.batch)) }} {{ t('available') }}</span>
            </p>
            <label class="so-field">
              <span>{{ t('withdrawTo') }} *</span>
              <LazyCommonEntityAutocomplete v-model="form.merchantName" v-model:selected-id="form.merchantId" :items="merchantOptions" :placeholder="t('selectMerchant')" :maxlength="160" />
            </label>
            <label class="so-field">
              <span>{{ t('withdrawQuantity') }} *</span>
              <input v-model="form.quantity" type="number" min="1" :max="available(target.batch)" step="1" required>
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
