<script setup lang="ts">
/**
 * Products: every variant, one row each (not one row per stock like Withdrawals), newest first, in the columns of the owner's
 * catalogue sheet: number, photo, name (with the variant's colour), barcode, category, price, quantity, availability and stock
 * status. Each column sorts the whole list, not only the page on the screen; where there is no room for the columns every row
 * is a card, and a "Sort by" list does the same. The row's details window has the rest: when it was added and by whom, the
 * average price and every merchant's SKU. View only for every role except the delete below; read-only accounts do not see who
 * added a variant, nor the merchants' SKUs. Products are added and edited on /admin/productInventory.
 * Admin / Dev tick variants here (a box on each row, one in the header for the whole page, and "Select all" in the toolbar for
 * every page of the current search; kept while searching and paging) for Reports & tools (التقارير والأدوات): Prepare to
 * stock-out (StockOutOrderDialog) and Download barcodes (a PDF to print) — and for Delete, which asks first (ConfirmDialog).
 * The API has no variant delete, so Delete removes each ticked variant's whole product, once, with all of its variants.
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  ArrowDown, ArrowUp, ChevronLeft, ChevronRight, ChevronsUpDown, CircleCheck, CircleX, ImageOff, ListChecks, LoaderCircle, PackageSearch,
  RefreshCw, Search, Trash2, TriangleAlert,
} from '@lucide/vue'
import AdminShell from '~/components/AdminShell.vue'
import LedgerDetailModal, { type LedgerFact } from '~/components/LedgerDetailModal.vue'
import ImportBadge from '../../components/ImportBadge.vue'
import { useImportBadges } from '../../composables/useImportBadges'
import ReportsToolsMenu from '~/components/ReportsToolsMenu.vue'
import StockOutOrderDialog from '~/components/StockOutOrderDialog.vue'
import { useActionToast } from '~/composables/useActionToast'
import { useAdminApi, type SelectedVariant, type SortOrder, type VariantRow, type VariantSort, type VariantsResponse } from '~/composables/useAdminApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useAutosave } from '~/composables/useAutosave'
import { useConfirm } from '~/composables/useConfirm'
import { useCurrentUser } from '~/composables/useCurrentUser'
import { canManageInventory } from '~/utils/access'
import { OTHER_CATEGORY } from '~/utils/inventoryDraft'
import { variantLabel } from '~/utils/variantLabel'

useSeoMeta({
  title: 'Products — AI Warehouse',
  description: 'Every product variant with its photo, barcode, category, price, quantity and stock status.'
})

const api = useAdminApi()
const { t, intlLocale, locale } = useAppPreferences()
const currentUser = useCurrentUser()
const { confirm } = useConfirm()
/** Reports & tools, Select all and Delete are Admin / Dev only (the API checks it too). */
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
const categoryText = (item: VariantRow) => (item.category === OTHER_CATEGORY ? t('invCategoryOther') : item.category)
/** "8 held by merchants": why fewer units can go out than are in stock. Merchants rarely hold any. */
const heldText = (item: VariantRow) => (item.quantity > item.unassigned_quantity ? `${formatNumber(item.quantity - item.unassigned_quantity)} ${t('heldByMerchants')}` : '')

function variantFacts(item: VariantRow): LedgerFact[] {
  return [
    { label: t('dateAdded'), value: formatDate(item.created_at) },
    { label: t('variantAddedBy'), value: item.added_by || '—', dir: 'ltr' },
    { label: t('product'), value: variantTitle(item) },
    { label: t('invBarcode'), value: item.barcode || '—', dir: 'ltr' },
    { label: t('color'), value: item.color_name || '—', color: item.color_hex },
    ...(item.style ? [{ label: t('invStyle'), value: item.style }] : []), ...(item.size ? [{ label: t('invSize'), value: item.size }] : []),
    { label: t('variantCol_quantity'), value: [formatNumber(item.unassigned_quantity), heldText(item)].filter(Boolean).join('\n') },
    { label: t('variantPrice'), value: formatMoney(item.price, item.currency) },
    { label: t('variantAvgPrice'), value: item.avg_price ? formatMoney(item.avg_price, item.currency) : '—' },
  ]
}

/* -------------------------------------------------------------------- sorting: the whole list, by any column */
const COLUMNS: VariantSort[] = ['created', 'photo', 'name', 'barcode', 'category', 'price', 'quantity', 'availability', 'stock_status']
const sort = ref<VariantSort>('created') // "#": the order they were added in, newest first
const order = ref<SortOrder>('desc')
const sorting = ref(false) // the rows on the screen wait, dimmed, for the sorted ones
const sortName = (column: VariantSort) => t(column === 'created' ? 'dateAdded' : `variantCol_${column}`)
/** Sort by this column; the same one again turns the order around. */
function sortBy(column: VariantSort) {
  order.value = column === sort.value ? (order.value === 'asc' ? 'desc' : 'asc') : column === 'created' ? 'desc' : 'asc'
  sort.value = column
  page.value = 0
  sorting.value = true
  void load(true)
}
watch(locale, () => { if (sort.value === 'name') void load(true) }) // the names on the screen are the other language's now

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
  if (!on) { allSelectedFor.value = null; cancelSelectAll() } // one box unticked: no longer everything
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
/** The search that "Select all" last ticked every page of (null: not everything is ticked). */
const allSelectedFor = ref<string | null>(null)
const selectingAll = ref(false)
let selectAllRun = 0 // a newer run, a clear or a new search makes a running one stale
function cancelSelectAll() { selectAllRun += 1; selectingAll.value = false }
function clearSelection() {
  cancelSelectAll()
  allSelectedFor.value = null
  selection.value = new Map()
}
/** Every variant of the current search, on every page (the header box only does this page). */
async function selectAllVariants() {
  if (!canManage.value || selectingAll.value || deleting.value) return
  const query = search.value.trim()
  if (allSelectedFor.value === query) return clearSelection() // everything is ticked: the same button clears it
  const run = ++selectAllRun
  selectingAll.value = true
  toolsError.value = ''
  try {
    const collected: VariantRow[] = []
    for (let offset = 0; offset < 100_000; offset += 100) {
      const response = await api.getVariants({ search: query, limit: 100, offset })
      if (run !== selectAllRun) return // stale: the search changed or the selection was cleared meanwhile
      collected.push(...response.items)
      if (!response.has_more || !response.items.length) break
    }
    const next = new Map(selection.value) // taken now, so a box ticked while this ran is kept
    for (const item of collected) next.set(item.id, selectedOf(item))
    selection.value = next
    allSelectedFor.value = query
  } catch (cause) {
    if (run === selectAllRun) toolsError.value = cause instanceof Error ? cause.message : t('variantsLoadFailed')
  } finally {
    if (run === selectAllRun) selectingAll.value = false
  }
}

/** Delete: the products behind the ticked variants, once each (a product is deleted whole: the API has no variant delete). */
const deleting = ref(false)
async function deleteSelected() {
  if (!canManage.value || !selection.value.size || deleting.value || selectingAll.value) return
  const products = new Map<string, string>() // product id -> name
  for (const picked of selection.value.values()) products.set(picked.product.id, (locale.value === 'ar' && picked.product.name_ar) || picked.product.name)
  const label = products.size === 1
    ? t('quotedName').replace('{name}', [...products.values()][0] ?? '')
    : t('orderProducts').replace('{count}', formatNumber(products.size))
  if (!await confirm({ message: t('confirmDeleteSelected').replace('{products}', label) })) return // deleted only after the user confirms
  deleting.value = true
  toolsError.value = ''
  const removed = new Map<string, string>()
  let failure = ''
  try {
    for (const [id, name] of products) {
      try { await api.deleteProduct(id); removed.set(id, name) }
      catch (cause) { failure = cause instanceof Error ? cause.message : t('invDeleteFailed'); break } // stop at the first failure
    }
  } finally {
    deleting.value = false
  }
  if (removed.size) {
    const next = new Map(selection.value)
    for (const [variantId, picked] of selection.value) if (removed.has(picked.product.id)) next.delete(variantId)
    selection.value = next
    allSelectedFor.value = null
    if (removed.size === 1) actionToast.done('deleted', { name: [...removed.values()][0] })
    else actionToast.done('deletedMany', { count: formatNumber(removed.size) })
  }
  if (failure) toolsError.value = failure
  await load(true)
  if (!items.value.length && page.value > 0) { page.value -= 1; await load(true) } // the last page was emptied
}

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
  clearSelection() // stocked out: the next order starts from a clean selection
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

let request = 0 // a slow answer never replaces the one asked for after it
async function load(quiet = false) {
  const ticket = ++request
  if (!quiet) loading.value = true
  error.value = ''
  try {
    const found = await api.getVariants({
      search: search.value.trim(), sort: sort.value === 'name' && locale.value === 'ar' ? 'name_ar' : sort.value, order: order.value,
      limit: pageSize, offset: page.value * pageSize,
    })
    if (ticket !== request) return
    data.value = found
    void importBadges.load(found.items.map(item => item.product_id))
  } catch (cause) {
    if (ticket === request) error.value = cause instanceof Error ? cause.message : t('variantsLoadFailed')
  } finally {
    if (ticket === request) loading.value = sorting.value = false
  }
}

// The search and the sorting survive a page refresh (auto-save); the first load waits for them.
let draftReady = false
const filtersDraft = useAutosave('products.variants.filters', () => ({ search: search.value, sort: sort.value, order: order.value }), saved => {
  search.value = typeof saved.search === 'string' ? saved.search : ''
  if (COLUMNS.includes(saved.sort)) {
    sort.value = saved.sort
    order.value = saved.order === 'asc' ? 'asc' : 'desc'
  }
})
watch(search, () => {
  cancelSelectAll()
  allSelectedFor.value = null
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
  cancelSelectAll()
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
      <button
        v-if="canManage" type="button" class="vr-tool" :disabled="loading || selectingAll || deleting || (!items.length && allSelectedFor === null)"
        :title="t('selectAllHint')" :aria-pressed="allSelectedFor !== null" @click="selectAllVariants"
      >
        <LoaderCircle v-if="selectingAll" class="spin" :size="15" /><ListChecks v-else :size="15" />
        {{ selectingAll ? t('selectingAll') : allSelectedFor !== null ? t('deselectAllVariants') : t('selectAllVariants') }}
      </button>
      <ReportsToolsMenu
        v-if="canManage" :count="selection.size" :downloading="downloading" :sending="sending"
        @prepare="ordering = [...selection.values()]" @barcodes="downloadBarcodes" @website="sendToWebsite" @clear="clearSelection"
      />
      <button v-if="canManage && selection.size" type="button" class="vr-tool vr-delete" :disabled="deleting || selectingAll" @click="deleteSelected">
        <LoaderCircle v-if="deleting" class="spin" :size="15" /><Trash2 v-else :size="15" />
        {{ t('deleteSelected') }}<span class="vr-delete-count">{{ formatNumber(selection.size) }}</span>
      </button>
    </section>

    <p v-if="error" class="wd-error" role="alert">{{ error }}</p>
    <p v-if="toolsError" class="wd-error" role="alert">{{ toolsError }}</p>

    <section class="wd-card vr-list" :aria-busy="loading || sorting">
      <!-- Cards (no room for the columns) have no header row: its box and its sorting are here. -->
      <div class="vr-bar">
        <label v-if="canManage && items.length" class="vr-tick">
          <input
            type="checkbox" class="vr-check" :aria-label="t('selectPageVariants')" :title="t('selectPageVariants')"
            :checked="pageTicked === 'all'" :indeterminate.prop="pageTicked === 'some'" @change="tick(items, pageTicked !== 'all')"
          >
        </label>
        <select class="wd-select" :value="sort" :aria-label="t('sortOrder')" @change="sortBy(($event.target as HTMLSelectElement).value as VariantSort)">
          <option v-for="column in COLUMNS" :key="column" :value="column">{{ sortName(column) }}</option>
        </select>
        <button type="button" class="vr-tool" :title="t('sortReverse')" @click="sortBy(sort)">
          <component :is="order === 'asc' ? ArrowUp : ArrowDown" :size="15" />{{ t(order === 'asc' ? 'sortAscending' : 'sortDescending') }}
        </button>
      </div>

      <!-- The roles say what the elements already are: some browsers drop it once the rows are laid out as cards. -->
      <table class="vr-table" role="table" :aria-label="t('products')">
        <thead role="rowgroup">
          <tr role="row">
            <th v-if="canManage" role="columnheader" class="vr-tick">
              <label v-if="items.length">
                <input
                  type="checkbox" class="vr-check" :aria-label="t('selectPageVariants')" :title="t('selectPageVariants')"
                  :checked="pageTicked === 'all'" :indeterminate.prop="pageTicked === 'some'" @change="tick(items, pageTicked !== 'all')"
                >
              </label>
            </th>
            <th
              v-for="column in COLUMNS" :key="column" role="columnheader" scope="col" :class="`vr-${column}`"
              :aria-sort="sort === column ? (order === 'asc' ? 'ascending' : 'descending') : undefined"
            >
              <button type="button" :title="t('sortByColumn').replace('{column}', sortName(column))" @click="sortBy(column)">
                {{ t(`variantCol_${column}`) }}<component :is="sort !== column ? ChevronsUpDown : order === 'asc' ? ArrowUp : ArrowDown" :size="13" aria-hidden="true" />
              </button>
            </th>
          </tr>
        </thead>
        <tbody v-if="!loading && items.length" role="rowgroup" :class="{ waiting: sorting }">
          <tr
            v-for="(item, index) in items" :key="item.id" role="row" :class="['wd-row', 'wd-clickable', { 'vr-ticked': selection.has(item.id) }]"
            :title="t('rowDetailsHint')" @click="detail = item"
          >
            <!-- Ticking a row (for Reports & tools) does not open its info window. -->
            <td v-if="canManage" role="cell" class="vr-tick" @click.stop>
              <label>
                <input
                  type="checkbox" class="vr-check" :checked="selection.has(item.id)"
                  :aria-label="`${t('selectVariant')}: ${variantTitle(item)} · ${variantLabel(item)}`"
                  @click.stop @keydown.stop @change="tick([item], !selection.has(item.id))"
                >
              </label>
            </td>
            <td role="cell" class="vr-created">{{ formatNumber(data!.offset + index + 1) }}</td>
            <td role="cell" class="vr-photo">
              <span class="wd-thumb">
                <img v-if="item.photo_url" v-lightbox :title="t('lightboxHint')" :src="api.apiUrl(item.photo_url)" :alt="`${variantTitle(item)} ${item.color_name}`" loading="lazy">
                <ImageOff v-else :size="18" />
              </span>
            </td>
            <td role="cell" class="vr-name">
              <button type="button" class="vr-open" :aria-label="`${t('variantDetails')}: ${variantTitle(item)} ${variantLabel(item)}`" :title="variantTitle(item)" @click.stop="detail = item">
                <span><bdi>{{ variantTitle(item) }}</bdi></span>
              </button>
              <small class="vr-color"><i :style="{ backgroundColor: item.color_hex || 'var(--muted-2)' }" /><bdi>{{ variantLabel(item) || '—' }}</bdi><ImportBadge :kind="importBadges.variantBadge(item.product_id, item.id) ?? (importBadges.productBadge(item.product_id) === 'new' ? 'new' : null)" /></small>
            </td>
            <td role="cell" class="vr-barcode" :data-label="t('variantCol_barcode')"><bdi dir="ltr">{{ item.barcode || '—' }}</bdi></td>
            <td role="cell" class="vr-category" :data-label="t('variantCol_category')">
              <bdi>{{ categoryText(item) }}</bdi><small v-if="item.subcategory_name"><bdi>{{ item.subcategory_name }}</bdi></small>
            </td>
            <td role="cell" class="vr-price" :data-label="t('variantCol_price')"><bdi>{{ formatMoney(item.price, item.currency) }}</bdi></td>
            <td role="cell" class="vr-quantity" :data-label="t('variantCol_quantity')">
              <b class="wd-strong">{{ formatNumber(item.unassigned_quantity) }}</b><small v-if="heldText(item)">{{ heldText(item) }}</small>
            </td>
            <td role="cell" class="vr-availability" :data-label="t('variantCol_availability')">
              <span :class="['vr-pill', item.availability]">
                <component :is="item.availability === 'in_stock' ? CircleCheck : item.availability === 'low_stock' ? TriangleAlert : CircleX" :size="14" />{{ t(`availability_${item.availability}`) }}
              </span>
            </td>
            <td role="cell" :class="['vr-stock_status', item.stock_status]" :data-label="t('variantCol_stock_status')"><span>{{ t(`stock_${item.stock_status}`) }}</span></td>
          </tr>
        </tbody>
      </table>
      <AppLoader v-if="loading" />
      <div v-else-if="!items.length" class="wd-state"><PackageSearch :size="26" /><strong>{{ t('noVariants') }}</strong></div>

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
      :skus="detail.merchant_skus"
      @close="detail = null"
    />
    <StockOutOrderDialog v-if="canManage && ordering" :lines="ordering" @close="ordering = null" @done="onOrdered" />
  </AdminShell>
</template>

<style scoped src="../../assets/css/ledger.css"></style>
<style scoped>
/* A table while its columns fit, cards below that. The width is the list's own, so folding the menu makes room for the columns. */
.vr-list { container: variants / inline-size; }
.vr-bar { display: none; }
.vr-table { width: 100%; table-layout: fixed; }
.vr-table :is(th, td) { padding: 8px 6px; border-bottom: 1px solid var(--line); text-align: center; vertical-align: middle; }
.vr-table tbody tr:last-child td { border-bottom: 0; }
html[data-theme] .vr-table td { color: var(--text) !important; font-size: 13.5px; overflow-wrap: anywhere; } /* not the muted grey of the theme's cells */
.vr-table small { display: block; font-size: 12px; line-height: 1.4; }
.vr-table th { padding-block: 0; background: var(--panel-2); font-size: 12.5px; letter-spacing: 0; text-transform: none; }
.vr-table th button {
  display: inline-flex; align-items: center; justify-content: center; gap: 4px; width: 100%; min-height: 46px; padding: 5px 2px; border: 0;
  background: none; color: var(--muted); font: inherit; line-height: 1.3; cursor: pointer;
}
html[data-theme] .vr-table th button:focus-visible { outline-offset: -3px !important; }
.vr-table th button:hover, .vr-table th[aria-sort] button { color: var(--accent-text); }
.vr-table th svg { flex: none; }
.vr-table th:not([aria-sort]) svg { opacity: .6; }
.vr-table tbody { transition: opacity var(--dur-base) var(--ease-out); }
.vr-table .waiting { opacity: .5; transition-delay: .12s; } /* only a slow answer dims the rows */

.vr-tick { width: 38px; }
.vr-created { width: 42px; }
.vr-photo { width: 60px; }
.vr-barcode { width: 118px; }
.vr-category { width: 12%; }
.vr-price { width: 102px; }
.vr-quantity { width: 74px; }
.vr-availability { width: 122px; }
.vr-stock_status { width: 98px; }
.vr-barcode bdi { font-size: 12.5px; }
.vr-tick label { display: grid; place-items: center; min-height: 44px; cursor: pointer; }
.vr-check { width: 18px; height: 18px; flex: none; margin: 0; accent-color: var(--accent); cursor: pointer; }
.vr-ticked { background: color-mix(in srgb, var(--accent-soft) 70%, transparent); }
.vr-ticked td:first-child { box-shadow: inset 3px 0 0 var(--accent); }
[dir='rtl'] .vr-ticked td:first-child { box-shadow: inset -3px 0 0 var(--accent); }

.vr-photo .wd-thumb { width: 48px; height: 48px; margin-inline: auto; }
.vr-table .vr-name { text-align: start; }
.vr-table .vr-name button { justify-content: flex-start; padding-inline: 0; }
.vr-open { max-width: 100%; padding: 0; border: 0; background: none; color: inherit; font: inherit; font-size: 14px; font-weight: 650; line-height: 1.45; text-align: start; cursor: pointer; }
.vr-open span { display: -webkit-box; overflow: hidden; -webkit-box-orient: vertical; -webkit-line-clamp: 2; }
.vr-table .vr-color { display: flex; flex-wrap: wrap; align-items: center; gap: 2px 6px; margin-top: 2px; }
.vr-color i { width: 10px; height: 10px; flex: none; border-radius: 50%; border: 1px solid var(--line-strong); }
.vr-price { font-weight: 650; }

/* Green, amber, red: the status colour, darkened towards the text so that small letters stay readable on its tint. */
.in_stock { --tone: var(--success); --tint: var(--success-soft); }
.low_stock { --tone: var(--warning); --tint: var(--warning-soft); }
.out_of_stock { --tone: var(--danger); --tint: var(--danger-soft); }
.vr-pill, .vr-stock_status span { color: color-mix(in srgb, var(--tone) 70%, var(--text)); font-size: 12.5px; font-weight: 700; line-height: 1.4; }
.vr-pill { display: inline-flex; align-items: center; justify-content: center; gap: 5px; padding: 4px 10px; border-radius: 99px; background: var(--tint); }
.vr-pill svg { flex: none; }
td.vr-stock_status { background: var(--tint); }

@container variants (min-width: 1200px) {
  .vr-photo { width: 76px; }
  .vr-barcode { width: 11%; }
  .vr-price, .vr-stock_status { width: 10%; }
  .vr-quantity { width: 8%; }
  .vr-availability { width: 12%; }
}
@container variants (max-width: 899px) {
  .vr-bar { display: flex; align-items: center; gap: 10px; padding: 10px 14px; border-bottom: 1px solid var(--line); background: var(--panel-2); }
  .vr-bar .wd-select { flex: 0 1 260px; min-width: 0; }
  .vr-tick { width: auto; }
  .vr-table, .vr-table tbody { display: block; }
  .vr-table thead { display: none; }
  .vr-table tr { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; padding: 14px; }
  .vr-table tr td { width: auto; padding: 0; border: 0; background: none; text-align: start; }
  .vr-table .vr-name { flex: 1 1 calc(100% - 190px); } /* fills the first line; the figures start on the next one */
  .vr-table td[data-label] { flex: 0 0 calc((100% - 60px) / 6); display: grid; gap: 3px; align-self: start; justify-items: start; }
  .vr-table td[data-label]::before { content: attr(data-label); color: var(--muted); font-size: 12px; font-weight: 600; }
  .vr-stock_status span { padding: 4px 10px; border-radius: 99px; background: var(--tint); }
}
@container variants (max-width: 719px) {
  .vr-table td[data-label] { flex-basis: calc((100% - 24px) / 3); }
}
@container variants (max-width: 439px) {
  .vr-table td[data-label] { flex-basis: calc((100% - 12px) / 2); }
}
.wd-toolbar { flex-wrap: wrap; }
.wd-search { flex-basis: 220px; } /* on a phone the buttons go under it instead of squeezing it away */
.vr-tool {
  display: inline-flex; align-items: center; justify-content: center; gap: 7px; height: 40px; padding: 0 13px; border: 1px solid var(--accent-border);
  border-radius: var(--radius-sm); background: var(--panel-2); color: var(--accent-text); font: inherit; font-size: 13px; font-weight: 800; cursor: pointer; white-space: nowrap;
}
.vr-tool:hover:not(:disabled) { background: var(--accent-soft); }
.vr-tool:disabled { opacity: .6; cursor: not-allowed; }
.vr-tool[aria-pressed='true'] { background: var(--accent-soft); }
.vr-delete { border-color: color-mix(in srgb, var(--danger) 35%, var(--panel)); color: var(--danger); }
.vr-delete:hover:not(:disabled) { background: var(--danger-soft); }
.vr-delete-count { display: inline-grid; place-items: center; min-width: 20px; height: 20px; padding: 0 6px; border-radius: 99px; background: var(--danger); color: #fff; font-size: 11.5px; font-weight: 800; }
</style>
