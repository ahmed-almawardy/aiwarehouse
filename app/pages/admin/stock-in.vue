<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Check, ChevronDown, ChevronLeft, ChevronRight, ImageOff, LoaderCircle, Lock, PackageOpen, RefreshCw, Search, X } from '@lucide/vue'
import AdminShell from '../../components/AdminShell.vue'
import { useAdminApi, type AdminCurrentUser, type AdminProduct, type MerchantSku, type ProductPropBatch } from '../../composables/useAdminApi'
import { useCurrentUser } from '../../composables/useCurrentUser'
import { useAppPreferences } from '../../composables/useAppPreferences'
import { useAutosave } from '../../composables/useAutosave'

useSeoMeta({ title: 'Stock In · CatalogAI', description: 'Add new stock to a product variant, received from one of its merchants.' })

type VariantRef = { product: AdminProduct; batch: ProductPropBatch }

const api = useAdminApi()
const currentUser = useCurrentUser()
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
const activeMerchantIds = ref<Set<string> | null>(null) // null: not loaded, the server still validates
const target = ref<VariantRef | null>(null)
const form = ref({ merchantId: '', quantity: '', price: '', note: '' })
const formError = ref('')
const saving = ref(false)
let searchTimer: ReturnType<typeof setTimeout> | undefined

const canStockIn = computed(() => ['admin', 'dev'].includes(user.value?.role || ''))
const totalPages = computed(() => (total.value === null ? page.value + (hasMore.value ? 2 : 1) : Math.max(1, Math.ceil(total.value / pageSize))))

/* ----------------------------------------------------------------- display helpers */
const media = (url?: string | null) => (url ? api.apiUrl(url) : '')
const productImage = (product: AdminProduct) => media((product.images.find(image => image.image_type === 'original') || product.images[0])?.url || product.image)
const variantImage = (product: AdminProduct, batch: ProductPropBatch) => media(batch.photo_url) || productImage(product)
const productUnits = (product: AdminProduct) => product.product_props.reduce((sum, batch) => sum + batch.quantity, 0)
const formatNumber = (value: number) => value.toLocaleString(intlLocale.value)
/** The variant's merchants a stock-in can come from (active ones, one entry per merchant). */
function variantMerchants(batch: ProductPropBatch): MerchantSku[] {
  const seen = new Set<string>()
  return (batch.merchant_skus || []).filter(entry => {
    if (seen.has(entry.merchant_id) || (activeMerchantIds.value && !activeMerchantIds.value.has(entry.merchant_id))) return false
    seen.add(entry.merchant_id)
    return true
  })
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
  searchTimer = setTimeout(() => { page.value = 0; void loadProducts() }, 300)
})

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
  // Defaults: the variant's price and quantity (both can be changed); its colour is fixed.
  form.value = { merchantId: merchants.length === 1 ? merchants[0]!.merchant_id : '', quantity: String(batch.quantity || ''), price: batch.price, note: '' }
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
    notice.value = t('stockInSuccess').replace('{count}', formatNumber(quantity)).replace('{merchant}', merchant.merchant_name || '')
    target.value = null
  } catch (cause) {
    formError.value = cause instanceof Error ? cause.message : t('stockInFailed')
  } finally {
    saving.value = false
  }
}

function closeStockIn() {
  if (!saving.value) target.value = null
}
const closeOnEscape = (event: KeyboardEvent) => { if (event.key === 'Escape') closeStockIn() }
const handleProductsChanged = () => { if (!saving.value) void loadProducts(true) }
const handleMerchantsChanged = () => { void loadMerchants() }

onMounted(async () => {
  window.addEventListener('keydown', closeOnEscape)
  window.addEventListener('catalogai:products-changed', handleProductsChanged)
  window.addEventListener('catalogai:merchants-changed', handleMerchantsChanged)
  try { user.value = await currentUser.load() } catch { user.value = null }
  if (!canStockIn.value) { error.value = t('stockInAdminDevOnly'); loading.value = false; return }
  await pageDraft.ready
  draftReady = true
  await Promise.all([loadProducts(), loadMerchants()])
  refreshTarget()
})
onBeforeUnmount(() => {
  clearTimeout(searchTimer)
  window.removeEventListener('keydown', closeOnEscape)
  window.removeEventListener('catalogai:products-changed', handleProductsChanged)
  window.removeEventListener('catalogai:merchants-changed', handleMerchantsChanged)
})
</script>

<template>
  <AdminShell active="stock-in" :title="t('stockIn')" :subtitle="t('stockInSubtitle')">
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
          <button type="button" class="so-product-row si-product-grid" :aria-expanded="expandedId === product.id" :aria-controls="`variants-${product.id}`" @click="expandedId = expandedId === product.id ? null : product.id">
            <span class="so-thumb">
              <img v-if="productImage(product)" :src="productImage(product)" :alt="product.name" loading="lazy">
              <ImageOff v-else :size="18" />
            </span>
            <span class="so-title"><strong dir="auto">{{ product.name }}</strong><small dir="auto">{{ product.brand || '—' }}</small></span>
            <span class="so-cell" :data-label="t('variants')">{{ formatNumber(product.product_props.length) }}</span>
            <span class="so-cell so-strong" :data-label="t('quantity')">{{ formatNumber(productUnits(product)) }}</span>
            <ChevronDown class="so-chevron" :size="18" />
          </button>

          <div v-if="expandedId === product.id" :id="`variants-${product.id}`" class="so-batches">
            <header class="so-batches-title"><strong>{{ t('variants') }}</strong><small>{{ t('stockInHint') }}</small></header>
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
              <div v-for="batch in product.product_props" :key="batch.id" class="so-batch si-variant si-variant-grid">
                <span class="so-thumb small" :class="{ fallback: !batch.photo_url }">
                  <img v-if="variantImage(product, batch)" :src="variantImage(product, batch)" :alt="batch.color_name" loading="lazy">
                  <ImageOff v-else :size="15" />
                </span>
                <span class="so-cell so-strong" :data-label="t('quantity')">{{ formatNumber(batch.quantity) }}</span>
                <span class="so-cell" :data-label="t('price')">{{ formatMoney(batch.price, batch.currency) }}</span>
                <span class="so-cell so-color" :data-label="t('color')"><i :style="{ backgroundColor: batch.color_hex }" /><bdi>{{ batch.color_name }}</bdi></span>
                <span class="so-cell so-muted" :data-label="t('description')" :title="batch.description || ''"><bdi>{{ shortText(batch.description) }}</bdi></span>
                <span class="si-merchants" :data-label="t('variantMerchants')">
                  <span v-for="entry in batch.merchant_skus || []" :key="entry.sku" class="si-chip" :title="entry.sku"><bdi>{{ entry.merchant_name || '—' }}</bdi><code>{{ entry.sku }}</code></span>
                  <span v-if="!batch.merchant_skus?.length" class="so-muted">—</span>
                </span>
                <span class="so-action">
                  <button type="button" class="so-withdraw" :title="t('addStockTitle')" @click="openStockIn(product, batch)">
                    <PackageOpen :size="15" />{{ t('addStock') }}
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
              <span class="so-muted">{{ t('currentQuantity') }}: <b>{{ formatNumber(target.batch.quantity) }}</b> · {{ formatMoney(target.batch.price, target.batch.currency) }}</span>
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
                <input v-model="form.quantity" type="number" min="1" step="1" inputmode="numeric" required>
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
.si-variant { cursor: default; }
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
