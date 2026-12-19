<script setup lang="ts">
/**
 * Products: every variant, one row each (not one row per stock like Withdrawals), newest first: the variant's photo,
 * its product and colour, price (with the average price of its stock-ins), quantity, when it was added and who
 * added it. View only, for every role; read-only accounts do not see who added a variant. Products are added and
 * managed on /admin/productInventory.
 * Admin / Dev tick variants here (a box on each row, one in the header for the whole page; kept while searching and paging)
 * for Reports & tools (التقارير والأدوات): Prepare to stock-out (StockOutOrderDialog) and Download barcodes (a PDF to print).
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ChevronLeft, ChevronRight, ImageOff, LoaderCircle, PackageSearch, RefreshCw, Search } from '@lucide/vue'
import AdminShell from '~/components/AdminShell.vue'
import LedgerDetailModal, { type LedgerFact } from '~/components/LedgerDetailModal.vue'
import ImportBadge from '../../components/ImportBadge.vue'
import { useImportBadges } from '../../composables/useImportBadges'
import ReportsToolsMenu from '~/components/ReportsToolsMenu.vue'
import StockOutOrderDialog from '~/components/StockOutOrderDialog.vue'
import { useActionToast } from '~/composables/useActionToast'
import { useAdminApi, type SelectedVariant, type VariantRow, type VariantsResponse } from '~/composables/useAdminApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useAutosave } from '~/composables/useAutosave'
import { useCurrentUser } from '~/composables/useCurrentUser'
import { canManageInventory } from '~/utils/access'
import { variantLabel } from '~/utils/variantLabel'

useSeoMeta({
  title: 'Products — AI Warehouse',
  description: 'Every product variant with its photo, price, quantity, date added and who added it.'
})

const api = useAdminApi()
const { t, intlLocale, locale } = useAppPreferences()
const currentUser = useCurrentUser()
/** Reports & tools are Admin / Dev only (the API checks it too). */
const canManage = computed(() => canManageInventory(currentUser.role.value))
const pageSize = 25

const data = ref<VariantsResponse | null>(null)
const search = ref('')
const page = ref(0)
const loading = ref(true)
const error = ref('')
const detail = ref<VariantRow | null>(null) // the row whose info window is open
let searchTimer: ReturnType<typeof setTimeout> | undefined

const items = computed(() => data.value?.items || [])
/** Read-only accounts get no total: the pager only knows whether another page exists. */
const total = computed(() => data.value?.total ?? null)
const hasNext = computed(() => Boolean(data.value?.has_more))

const formatNumber = (value: number) => value.toLocaleString(intlLocale.value)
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
const variantTitle = (item: VariantRow) => item.product_name_ar && locale.value === 'ar' ? item.product_name_ar : item.product_name
const averageText = (item: VariantRow) => (item.avg_price ? `${t('variantAvgPrice')}: ${formatMoney(item.avg_price, item.currency)}` : t('noAvgPrice'))

function variantFacts(item: VariantRow): LedgerFact[] {
  return [
    { label: t('dateAdded'), value: formatDate(item.created_at) },
    { label: t('variantAddedBy'), value: item.added_by || '—', ltr: true },
    { label: t('product'), value: variantTitle(item) },
    { label: t('invBarcode'), value: item.barcode || '—', ltr: true },
    { label: t('color'), value: item.color_name || '—', color: item.color_hex },
    ...(item.style ? [{ label: t('invStyle'), value: item.style }] : []), ...(item.size ? [{ label: t('invSize'), value: item.size }] : []),
    { label: t('variantQuantity'), value: formatNumber(item.quantity) },
    { label: t('variantPrice'), value: formatMoney(item.price, item.currency) },
    { label: t('variantAvgPrice'), value: item.avg_price ? formatMoney(item.avg_price, item.currency) : '—' },
  ]
}

/** New / Updated badges (a store import saved the variant), until this person opens its details. */
const importBadges = useImportBadges()
watch(detail, item => { if (item) void importBadges.seen(item.product_id) })

/* ------------------------------------------------------------- Reports & tools: the ticked variants */
const selection = ref(new Map<string, SelectedVariant>())
const selectedIds = computed(() => [...selection.value.keys()])
/** What the order dialog needs of a row: the variant (its units available and merchant SKUs) and its product. */
const selectedOf = (item: VariantRow): SelectedVariant => ({
  product: { id: item.product_id, name: item.product_name, name_ar: item.product_name_ar },
  variant: {
    id: item.id, color_name: item.color_name, color_hex: item.color_hex, style: item.style, size: item.size, quantity: item.quantity,
    unassigned_quantity: item.unassigned_quantity, photo_url: item.photo_url, merchant_skus: item.merchant_skus,
  },
})
function tick(rows: VariantRow[], on: boolean) {
  const next = new Map(selection.value)
  for (const item of rows) {
    if (on) next.set(item.id, selectedOf(item))
    else next.delete(item.id)
  }
  selection.value = next
}
/** The header box: all of this page's rows ticked, some (a dash) or none. */
const pageTicked = computed(() => {
  const count = items.value.filter(item => selection.value.has(item.id)).length
  return !count ? 'none' : count === items.value.length ? 'all' : 'some'
})
/** A reload brings fresh rows: the ticked ones follow (their quantities may have changed). */
watch(items, rows => {
  if (!selection.value.size) return
  const next = new Map(selection.value)
  for (const item of rows) if (next.has(item.id)) next.set(item.id, selectedOf(item))
  selection.value = next
})
const ordering = ref<SelectedVariant[] | null>(null)
const downloading = ref(false)
const sending = ref(false)
const toolsError = ref('')
const actionToast = useActionToast()
/** Send to website: every ticked variant, with its product (the API notifies every Admin and Dev once). */
async function sendToWebsite() {
  if (!selection.value.size || sending.value) return
  sending.value = true
  toolsError.value = ''
  try {
    const sent = await api.sendVariantsToWebsite(selectedIds.value)
    actionToast.done('sentManyToWebsite', { count: formatNumber(sent.variants), detail: t('orderProducts').replace('{count}', formatNumber(sent.products)) })
  } catch (cause) {
    toolsError.value = cause instanceof Error ? cause.message : t('toolsWebsiteFailed')
  } finally {
    sending.value = false
  }
}
function onOrdered() {
  ordering.value = null
  selection.value = new Map() // stocked out: the next order starts from a clean selection
  void load(true)
}
/** Download barcodes: a PDF to print, one strip per ticked variant (barcode on the left, photo on the right). */
async function downloadBarcodes() {
  if (!selection.value.size || downloading.value) return
  downloading.value = true
  toolsError.value = ''
  try {
    const { blob, filename } = await api.downloadBarcodeLabels(selectedIds.value, locale.value === 'ar' ? 'ar' : 'en')
    const link = Object.assign(document.createElement('a'), { href: URL.createObjectURL(blob), download: filename })
    document.body.append(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(link.href), 10_000)
  } catch (cause) {
    toolsError.value = cause instanceof Error ? cause.message : t('toolsBarcodesFailed')
  } finally {
    downloading.value = false
  }
}

async function load(quiet = false) {
  if (!quiet) loading.value = true
  error.value = ''
  try {
    data.value = await api.getVariants({ search: search.value.trim(), limit: pageSize, offset: page.value * pageSize })
    void importBadges.load(data.value.items.map(item => item.product_id))
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('variantsLoadFailed')
  } finally {
    loading.value = false
  }
}

// The search survives a page refresh (auto-save); the first load waits for it.
let draftReady = false
const filtersDraft = useAutosave('products.variants.filters', () => ({ search: search.value }), saved => {
  search.value = typeof saved.search === 'string' ? saved.search : ''
})
watch(search, () => {
  if (!draftReady) return
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => { page.value = 0; void load() }, 300)
})

function goToPage(next: number) {
  if (next < 0 || next === page.value || (next > page.value && !hasNext.value)) return
  page.value = next
  void load()
}

const handleProductsChanged = () => { void load(true) }

onMounted(async () => {
  window.addEventListener('aiwarehouse:products-changed', handleProductsChanged)
  currentUser.load().catch(() => undefined)
  await filtersDraft.ready
  draftReady = true
  await load()
})
onBeforeUnmount(() => {
  clearTimeout(searchTimer)
  window.removeEventListener('aiwarehouse:products-changed', handleProductsChanged)
})
</script>

<template>
  <AdminShell active="products" :title="t('products')" :subtitle="t('productsVariantsSubtitle')">
    <section class="wd-toolbar">
      <label class="wd-search">
        <Search :size="16" />
        <input v-model="search" type="search" :placeholder="t('searchVariants')" :aria-label="t('searchVariants')" maxlength="160">
      </label>
      <button type="button" class="wd-icon-button" :title="t('refresh')" :aria-label="t('refresh')" @click="load()"><RefreshCw :size="16" /></button>
      <ReportsToolsMenu
        v-if="canManage" :count="selection.size" :downloading="downloading" :sending="sending"
        @prepare="ordering = [...selection.values()]" @barcodes="downloadBarcodes" @website="sendToWebsite" @clear="selection = new Map()"
      />
    </section>

    <p v-if="error" class="wd-error" role="alert">{{ error }}</p>
    <p v-if="toolsError" class="wd-error" role="alert">{{ toolsError }}</p>

    <section class="wd-card">
      <div class="wd-head wd-grid">
        <span class="vr-head-name">
          <input
            v-if="canManage && items.length" type="checkbox" class="vr-check" :aria-label="t('selectPageVariants')" :title="t('selectPageVariants')"
            :checked="pageTicked === 'all'" :indeterminate.prop="pageTicked === 'some'" @change="tick(items, pageTicked !== 'all')"
          >
          <span aria-hidden="true">{{ t('variantName') }}</span>
        </span>
        <span aria-hidden="true">{{ t('variantPrice') }}</span>
        <span aria-hidden="true">{{ t('variantQuantity') }}</span>
        <span aria-hidden="true">{{ t('dateAdded') }}</span>
        <span aria-hidden="true">{{ t('variantAddedBy') }}</span>
      </div>

      <div v-if="loading" class="wd-state"><LoaderCircle class="spin" :size="20" />{{ t('loading') }}</div>
      <div v-else-if="!items.length" class="wd-state"><PackageSearch :size="26" /><strong>{{ t('noVariants') }}</strong></div>
      <template v-else>
        <article
          v-for="item in items"
          :key="item.id"
          :class="['wd-row', 'wd-grid', 'wd-clickable', { 'vr-ticked': selection.has(item.id) }]"
          role="button"
          tabindex="0"
          :aria-label="`${t('variantDetails')}: ${variantTitle(item)} ${variantLabel(item)}`"
          :title="t('rowDetailsHint')"
          @click="detail = item"
          @keydown.enter.self.prevent="detail = item"
          @keydown.space.self.prevent="detail = item"
        >
          <span class="wd-product">
            <!-- Ticking a row (for Reports & tools) does not open its info window. -->
            <input
              v-if="canManage" type="checkbox" class="vr-check" :checked="selection.has(item.id)"
              :aria-label="`${t('selectVariant')}: ${variantTitle(item)} · ${variantLabel(item)}`"
              @click.stop @keydown.stop @change="tick([item], !selection.has(item.id))"
            >
            <span class="wd-thumb">
              <img v-if="item.photo_url" v-lightbox :title="t('lightboxHint')" :src="api.apiUrl(item.photo_url)" :alt="`${variantTitle(item)} ${item.color_name}`" loading="lazy">
              <ImageOff v-else :size="15" />
            </span>
            <span class="wd-title">
              <strong dir="auto">{{ variantTitle(item) }}</strong>
              <small class="vr-color"><i :style="{ backgroundColor: item.color_hex || 'var(--muted-2)' }" /><bdi>{{ variantLabel(item) || '—' }}</bdi><ImportBadge :kind="importBadges.variantBadge(item.product_id, item.id) ?? (importBadges.productBadge(item.product_id) === 'new' ? 'new' : null)" /></small>
            </span>
          </span>
          <span class="wd-cell wd-money" :data-label="t('variantPrice')">
            <b>{{ formatMoney(item.price, item.currency) }}</b>
            <small>{{ averageText(item) }}</small>
          </span>
          <span class="wd-cell wd-strong wd-qty" :data-label="t('variantQuantity')">{{ formatNumber(item.quantity) }}<UBadge v-if="item.quantity <= 0" :label="t('soldOut')" color="error" variant="subtle" size="sm" class="sold-out-badge" /></span>
          <span class="wd-cell wd-date" :data-label="t('dateAdded')"><time :datetime="item.created_at || undefined">{{ formatDate(item.created_at) }}</time></span>
          <span class="wd-cell wd-muted" :data-label="t('variantAddedBy')" :title="item.added_by || ''"><bdi dir="ltr">{{ item.added_by || '—' }}</bdi></span>
        </article>
      </template>

      <footer v-if="!loading && items.length" class="wd-pager">
        <span v-if="total !== null">{{ t('showing') }} {{ formatNumber(page * pageSize + 1) }}–{{ formatNumber(page * pageSize + items.length) }} {{ t('of') }} {{ formatNumber(total) }}</span>
        <span v-else>{{ t('showing') }} {{ formatNumber(page * pageSize + 1) }}–{{ formatNumber(page * pageSize + items.length) }}</span>
        <div>
          <button type="button" class="wd-icon-button" :disabled="page === 0" :aria-label="t('previousPage')" @click="goToPage(page - 1)"><ChevronLeft class="flip-rtl" :size="16" /></button>
          <button type="button" class="wd-icon-button" :disabled="!hasNext" :aria-label="t('nextPage')" @click="goToPage(page + 1)"><ChevronRight class="flip-rtl" :size="16" /></button>
        </div>
      </footer>
    </section>

    <LedgerDetailModal
      v-if="detail"
      :title="t('variantDetails')"
      :subtitle="`${variantTitle(detail)} · ${variantLabel(detail)}`"
      :photo="detail.photo_url ? api.apiUrl(detail.photo_url) : null"
      :alt="`${variantTitle(detail)} ${detail.color_name}`"
      :facts="variantFacts(detail)"
      @close="detail = null"
    />
    <StockOutOrderDialog v-if="canManage && ordering" :lines="ordering" @close="ordering = null" @done="onOrdered" />
  </AdminShell>
</template>

<style scoped src="../../assets/css/ledger.css"></style>
<style scoped>
/* Five columns instead of the ledger's seven (the narrow-screen rules of ledger.css still apply below 1100px). */
@media (min-width: 1101px) {
  .wd-grid { grid-template-columns: minmax(0, 2.6fr) minmax(0, 1.4fr) 135px minmax(150px, 1.2fr) minmax(0, 1.5fr); }
}
.wd-qty { display: flex; align-items: center; gap: 6px; }
.wd-qty .sold-out-badge { margin-inline-start: 0; }
.vr-color { display: inline-flex; align-items: center; gap: 6px; }
.vr-color i { width: 10px; height: 10px; flex: none; border-radius: 50%; border: 1px solid var(--line); }
.vr-head-name { display: inline-flex; align-items: center; gap: 10px; }
.vr-check { width: 18px; height: 18px; flex: none; margin: 0; accent-color: var(--accent); cursor: pointer; }
.vr-ticked { background: color-mix(in srgb, var(--accent-soft) 70%, transparent); box-shadow: inset 3px 0 0 var(--accent); }
[dir='rtl'] .vr-ticked { box-shadow: inset -3px 0 0 var(--accent); }
.wd-toolbar { flex-wrap: wrap; }
</style>
