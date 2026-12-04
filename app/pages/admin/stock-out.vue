<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Check, ChevronDown, ChevronLeft, ChevronRight, ImageOff, LoaderCircle, PackageMinus, RefreshCw, Search, X } from '@lucide/vue'
import AdminShell from '../../components/AdminShell.vue'
import { prefetchOnIdle } from '../../utils/prefetchOnIdle'
import type { EntityAutocompleteItem } from '~/types/catalog'
import { useAdminApi, type AdminCurrentUser, type AdminMerchant, type AdminProduct, type ProductPropBatch } from '../../composables/useAdminApi'
import { useAppPreferences } from '../../composables/useAppPreferences'

useSeoMeta({ title: 'Stock Out · CatalogAI', description: 'Open product batches and withdraw them to merchants.' })

type BatchRef = { product: AdminProduct; batch: ProductPropBatch }

const api = useAdminApi()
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

watch(search, () => {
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
  try { user.value = await api.getMe() } catch { user.value = null }
  if (!canWithdraw.value) { error.value = t('withdrawAdminDevOnly'); loading.value = false; return }
  await Promise.all([loadProducts(), loadMerchants()])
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
          <span class="so-title"><strong dir="auto">{{ product.name }}</strong><small>{{ [product.sku, product.brand].filter(Boolean).join(' · ') || '—' }}</small></span>
          <span class="so-cell" :data-label="t('merchantFrom')">{{ product.merchant_from || '' }}</span>
          <span class="so-cell" :data-label="t('batchesCount')">{{ formatNumber(product.product_props.length) }}</span>
          <span class="so-cell so-strong" :data-label="t('quantity')">{{ formatNumber(product.quantity) }}</span>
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
              <div><dt>{{ t('sku') }}</dt><dd>{{ detail.product.sku || '—' }}</dd></div>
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

<style scoped>
.so-toolbar { display: flex; gap: 10px; align-items: center; margin-bottom: 16px; }
.so-search { flex: 1; display: flex; align-items: center; gap: 9px; height: 42px; padding-inline: 14px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--input-bg); color: var(--muted); }
.so-search input { flex: 1; min-width: 0; height: 100%; border: 0; outline: 0; background: transparent; color: var(--text); font: inherit; box-shadow: none !important; }
.so-search:focus-within { border-color: var(--accent); box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 16%, transparent); }
.so-icon-button { display: inline-grid; place-items: center; width: 38px; height: 38px; flex: none; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel); color: var(--muted); cursor: pointer; }
.so-icon-button:hover:not(:disabled) { color: var(--text); border-color: var(--line-strong); }
.so-icon-button:disabled { opacity: .45; cursor: not-allowed; }
.so-notice, .so-error { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin: 0 0 14px; padding: 10px 14px; border-radius: var(--radius-sm); font-size: 13.5px; }
.so-notice { color: var(--success); background: var(--success-soft); border: 1px solid color-mix(in srgb, var(--success) 30%, transparent); }
.so-notice button { border: 0; background: transparent; color: inherit; cursor: pointer; display: inline-grid; }
.so-error { color: var(--danger); background: var(--danger-soft); border: 1px solid color-mix(in srgb, var(--danger) 30%, transparent); }

.so-card { border: 1px solid var(--line); border-radius: var(--radius-lg); background: var(--panel); box-shadow: var(--shadow-sm); overflow: hidden; }
.so-product-grid { display: grid; grid-template-columns: 52px minmax(0, 2.2fr) minmax(0, 1.2fr) 90px 100px 24px; gap: 14px; align-items: center; }
.so-batch-grid { display: grid; grid-template-columns: 44px minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1.1fr) minmax(0, 1fr) minmax(0, 1.1fr) auto; gap: 12px; align-items: center; }
.so-head { padding: 11px 18px; font-size: 11.5px; font-weight: 700; letter-spacing: .05em; text-transform: uppercase; color: var(--muted-2); border-bottom: 1px solid var(--line); background: var(--panel-2); }
html[dir="rtl"] .so-head { text-transform: none; font-size: 12.5px; }
.so-state { display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 46px 16px; color: var(--muted); }
.so-state.small { padding: 18px; }

.so-product { border-bottom: 1px solid var(--line); }
.so-product:last-of-type { border-bottom: 0; }
.so-product-row { width: 100%; padding: 12px 18px; border: 0; background: transparent; color: var(--text); font: inherit; text-align: start; cursor: pointer; }
.so-product-row:hover, .so-product.open .so-product-row { background: color-mix(in srgb, var(--accent) 5%, transparent); }
.so-thumb { width: 52px; height: 52px; display: grid; place-items: center; overflow: hidden; border-radius: var(--radius-sm); border: 1px solid var(--line); background: var(--panel-3); color: var(--muted-2); }
.so-thumb.small { width: 44px; height: 44px; }
.so-thumb.fallback img { opacity: .55; filter: grayscale(.4); }
.so-thumb img { width: 100%; height: 100%; object-fit: cover; }
.so-title { display: grid; gap: 2px; min-width: 0; }
.so-title strong, .so-title small, .so-cell { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.so-title strong { font-weight: 650; }
.so-title small, .so-muted { color: var(--muted); font-size: 12.5px; }
.so-cell { font-size: 13.5px; min-width: 0; font-variant-numeric: tabular-nums; }
.so-cell small { color: var(--muted); }
.so-strong { font-weight: 700; }
.so-chevron { color: var(--muted); transition: transform var(--dur-base) var(--ease-out); }
.so-product.open .so-chevron { transform: rotate(180deg); }

.so-batches { padding: 4px 18px 18px; background: color-mix(in srgb, var(--panel-2) 70%, transparent); animation: so-open var(--dur-base) var(--ease-out); }
.so-batches-title { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 12px; padding: 12px 2px 10px; }
.so-batches-title small { color: var(--muted); font-size: 12.5px; }
.so-batches .so-head { border: 1px solid var(--line); border-bottom: 0; border-radius: var(--radius-md) var(--radius-md) 0 0; padding-inline: 12px; }
.so-batch { padding: 10px 12px; background: var(--panel); border: 1px solid var(--line); border-top: 0; cursor: pointer; transition: background-color var(--dur-fast) var(--ease-out); }
.so-batch:last-child { border-radius: 0 0 var(--radius-md) var(--radius-md); }
.so-batch:hover { background: color-mix(in srgb, var(--accent) 6%, var(--panel)); }
.so-batch:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
.so-color { display: inline-flex; align-items: center; gap: 8px; min-width: 0; }
.so-color i { width: 14px; height: 14px; flex: none; border-radius: 50%; border: 1px solid color-mix(in srgb, var(--text) 18%, transparent); }
.so-color code { color: var(--muted); font-size: 12px; }
.so-action { display: flex; justify-content: flex-end; }
.so-withdraw { display: inline-flex; align-items: center; gap: 6px; height: 34px; padding-inline: 13px; border-radius: var(--radius-sm); border: 1px solid var(--accent-border); background: var(--accent-soft); color: var(--accent-text); font: inherit; font-size: 13px; font-weight: 650; cursor: pointer; white-space: nowrap; }
.so-withdraw:hover:not(:disabled) { background: var(--accent); border-color: var(--accent); color: var(--accent-contrast); }
.so-withdraw:disabled { opacity: .45; cursor: not-allowed; }

.so-pager { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 12px 18px; border-top: 1px solid var(--line); color: var(--muted); font-size: 13px; }
.so-pager div { display: flex; gap: 8px; }
html[dir="rtl"] .flip-rtl { transform: scaleX(-1); }

.so-backdrop { position: fixed; inset: 0; z-index: 80; display: grid; place-items: center; padding: 16px; background: var(--scrim); backdrop-filter: blur(3px); }
.so-modal { width: min(560px, 100%); max-height: calc(100vh - 32px); overflow: auto; border: 1px solid var(--line); border-radius: var(--radius-xl); background: var(--panel); color: var(--text); box-shadow: var(--shadow); animation: so-pop var(--dur-base) var(--ease-out); }
.so-modal.so-detail { width: min(760px, 100%); }
.so-modal > header { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; padding: 20px 22px 14px; border-bottom: 1px solid var(--line); }
.so-modal > header p { margin: 0 0 2px; color: var(--muted); font-size: 12.5px; }
.so-modal > header h2 { margin: 0; font-size: 19px; }
.so-modal form { display: grid; gap: 14px; padding: 18px 22px 22px; }
.so-summary { display: flex; flex-wrap: wrap; gap: 8px 16px; margin: 0; padding: 10px 12px; border-radius: var(--radius-sm); background: var(--panel-2); border: 1px solid var(--line); font-size: 13px; color: var(--muted); }
.so-field { display: grid; gap: 7px; font-size: 13px; font-weight: 600; color: var(--muted); }
.so-field input { height: 42px; padding-inline: 12px; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--input-bg); color: var(--text); font: inherit; }
.so-modal footer { display: flex; justify-content: flex-end; gap: 10px; padding-top: 4px; }
.so-secondary, .so-primary { display: inline-flex; align-items: center; gap: 7px; height: 40px; padding-inline: 16px; border-radius: var(--radius-sm); font: inherit; font-weight: 650; cursor: pointer; }
.so-secondary { border: 1px solid var(--line); background: var(--panel); color: var(--text); }
.so-primary { border: 1px solid var(--accent-dark); background: var(--accent); color: var(--accent-contrast); }
.so-primary:disabled, .so-secondary:disabled { opacity: .5; cursor: not-allowed; }
.so-detail-body { display: grid; grid-template-columns: 220px minmax(0, 1fr); gap: 20px; padding: 20px 22px 24px; }
.so-detail-image { margin: 0; aspect-ratio: 1; display: grid; place-items: center; overflow: hidden; border-radius: var(--radius-lg); border: 1px solid var(--line); background: var(--panel-3); color: var(--muted-2); }
.so-detail-image img { width: 100%; height: 100%; object-fit: cover; }
.so-facts { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px 18px; margin: 0; }
.so-facts div { min-width: 0; }
.so-facts .wide { grid-column: 1 / -1; }
.so-facts dt { font-size: 11.5px; font-weight: 700; color: var(--muted-2); text-transform: uppercase; letter-spacing: .05em; }
html[dir="rtl"] .so-facts dt { text-transform: none; font-size: 12.5px; }
.so-facts dd { margin: 3px 0 0; font-size: 14px; overflow-wrap: anywhere; }
.so-pre { white-space: pre-wrap; line-height: 1.6; }
.so-chip { display: inline-flex; margin: 0 6px 6px 0; padding: 3px 10px; border-radius: 99px; background: var(--panel-2); border: 1px solid var(--line); font-size: 12.5px; }
.spin { animation: so-spin 1s linear infinite; }
@keyframes so-spin { to { transform: rotate(360deg); } }
@keyframes so-open { from { opacity: 0; transform: translateY(-4px); } to { opacity: 1; transform: none; } }
@keyframes so-pop { from { opacity: 0; transform: translateY(8px) scale(.98); } to { opacity: 1; transform: none; } }

@media (max-width: 900px) {
  .so-head { display: none; }
  .so-product-grid { grid-template-columns: 52px minmax(0, 1fr) 24px; }
  .so-product-grid .so-thumb { grid-row: span 4; align-self: start; }
  .so-product-grid .so-cell { grid-column: 2; }
  .so-product-grid .so-chevron { grid-column: 3; grid-row: 1; }
  .so-batch.so-batch-grid { grid-template-columns: 44px minmax(0, 1fr); gap: 6px 12px; border-top: 1px solid var(--line); border-radius: var(--radius-md); margin-bottom: 8px; }
  .so-batch-grid .so-thumb { grid-row: span 5; align-self: start; }
  .so-cell[data-label]::before { content: attr(data-label) ' · '; color: var(--muted-2); font-size: 12px; }
  .so-action { grid-column: 1 / -1; justify-content: stretch; }
  .so-withdraw { width: 100%; justify-content: center; }
  .so-detail-body { grid-template-columns: 1fr; }
  .so-detail-image { max-width: 240px; }
}
@media (max-width: 520px) {
  .so-facts { grid-template-columns: 1fr; }
}
</style>
