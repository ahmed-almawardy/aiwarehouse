<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { ProductForm } from '~/types/catalog.ts'
import type {EntityAutocompleteItem} from '~/types/catalog.ts'

import {
  Barcode, Boxes, CalendarClock, CalendarDays, ChevronDown,
  ChevronLeft, ChevronRight, CircleCheck, Download, FileImage,
  Image as ImageIcon, LoaderCircle, Package, PackageOpen, PackageX,
  Plus, RefreshCw, Search, ShieldCheck, Trash2, X
} from '@lucide/vue'
import AdminShell from '../../components/AdminShell.vue'
import { prefetchOnIdle } from '../../utils/prefetchOnIdle'

import {
  useAdminApi,
  type AdminCurrentUser,
  type AdminMerchant,
  type AdminProduct,
  type AdminProductsResponse,
  type ProductMerchantInventory,
  type ProductPropBatch
} from '../../composables/useAdminApi'

import { useAppPreferences } from '../../composables/useAppPreferences'

useSeoMeta({
  title: 'Products | CatalogAI',
  description: 'Review product details, original images, generated variants, and barcode downloads.'
})

const api = useAdminApi()
const { t, intlLocale } = useAppPreferences()

/* -------------------------------------------------------------------------- */
/* Products                                                                   */
/* -------------------------------------------------------------------------- */

const products = ref<AdminProduct[]>([])
const total = ref(0)
const hasMore = ref(false)
const loading = ref(true)
const refreshing = ref(false)
const error = ref('')
const search = ref('')
const stockFilter = ref('')
const page = ref(0)
const pageSize = 20

const expandedId = ref<string | null>(null)
const currentUser = ref<AdminCurrentUser | null>(null)

const canWrite = computed(() =>
  ['admin', 'dev', 'moderator'].includes(currentUser.value?.role || '')
)

const canStock = computed(() =>
  ['admin', 'dev'].includes(currentUser.value?.role || '')
)

const canDelete = computed(() =>
  ['admin', 'dev'].includes(currentUser.value?.role || '')
)

/* -------------------------------------------------------------------------- */
/* Product editor state                                                       */
/* -------------------------------------------------------------------------- */

const editorOpen = ref(false)
const editorMode = ref<'create' | 'edit'>('create')
const editorBusy = ref(false)
const editorError = ref('')
const editorNotice = ref('')
const editingProduct = ref<AdminProduct | null>(null)

/* -------------------------------------------------------------------------- */
/* Merchants and inventory                                                    */
/* -------------------------------------------------------------------------- */

const merchants = ref<AdminMerchant[]>([])
const inventoryByProduct = ref<Record<string, ProductMerchantInventory[]>>({})
const inventoryLoading = ref<string | null>(null)

/**
 * Keep autocomplete option types compatible with Nuxt UI InputMenu:
 * description must be string or undefined, never null.
 */

const selectedSourceMerchantId = ref<string | null>(null)

const sourceMerchantOptions = computed<EntityAutocompleteItem[]>(() =>
  merchants.value
    .filter(merchant => merchant.is_active)
    .map(merchant => ({
      id: String(merchant.id),
      label: merchant.name,
      description: merchant.merchant_type ?? undefined
    }))
    .sort((a, b) => a.label.localeCompare(b.label))
)
/* -------------------------------------------------------------------------- */
/* Stock form                                                                 */
/* -------------------------------------------------------------------------- */

const stockProductTarget = ref<AdminProduct | null>(null)

const stockForm = ref({
  mode: 'fifo' as 'fifo' | 'selected' | 'new' | 'edit' | 'batch-create',
  merchantId: '',
  quantity: '',
  note: '',
  productPropId: '',
  // type="number" can make Vue's v-model produce a number at runtime.
  price: '' as string | number,
  colorName: '',
  colorHex: '#808080',
  currency: 'EGP'
})

const stockBusy = ref(false)
const stockError = ref('')
const selectedPhoto = ref<File | null>(null)

/* -------------------------------------------------------------------------- */
/* Product form                                                               */
/* -------------------------------------------------------------------------- */

function createEmptyProductForm(): ProductForm {
  return {
    name: '',
    brand: '',
    sku: '',
    merchant: '',
    description: '',
    price: '',
    currency: 'EGP',
    quantity: '',
    colorName: '',
    colorHex: '#808080'
  }
}

const productForm = ref<ProductForm>(createEmptyProductForm())

/* -------------------------------------------------------------------------- */
/* Product batch drafts                                                       */
/* -------------------------------------------------------------------------- */

interface ProductBatchDraft {
  key: number
  /** Set for a batch that already exists (product editor in edit mode); absent for a new batch. */
  id?: string
  /** Existing batches: units held by merchant balances (the quantity floor), current photo and the loaded values. */
  allocated?: number
  photoUrl?: string | null
  original?: { quantity: number; colorName: string; colorHex: string; price: string; description: string }
  // Vue's v-model on type="number" can produce numbers at runtime.
  quantity: string | number
  colorName: string
  colorHex: string
  price: string | number
  priceManuallySet: boolean
  description: string
  photo: File | null
}

const batchDrafts = ref<ProductBatchDraft[]>([])

/* Product batches collapsible states */
const productBatchesExpanded = ref(true)
const productBatchEditorExpanded = ref(true)

const route = useRoute()

let searchTimer: ReturnType<typeof setTimeout> | undefined
let nextBatchDraftKey = 0

const totalPages = computed(() =>
  Math.max(1, Math.ceil(total.value / pageSize))
)

const rangeStart = computed(() =>
  total.value === 0 ? 0 : page.value * pageSize + 1
)

const rangeEnd = computed(() =>
  Math.min(total.value, (page.value + 1) * pageSize)
)

/* -------------------------------------------------------------------------- */
/* Formatting                                                                 */
/* -------------------------------------------------------------------------- */

/** Average batch price: sum of batch prices / number of batches (per currency when batches differ). */
function averageBatchPrice(product: AdminProduct) {
  const groups = new Map<string, { sum: number; count: number }>()
  for (const batch of product.product_props || []) {
    const group = groups.get(batch.currency) ?? { sum: 0, count: 0 }
    group.sum += Number(batch.price) || 0
    group.count += 1
    groups.set(batch.currency, group)
  }
  if (!groups.size) return '—'
  return [...groups].map(([currency, group]) => formatMoney(String(group.sum / group.count), currency)).join(' · ')
}

/* Restock: copy existing batches with a new quantity and price. */
const restockTarget = ref<AdminProduct | null>(null)
const restockNotice = ref('')
let restockNoticeTimer: ReturnType<typeof setTimeout> | undefined
function onRestocked(updated: AdminProduct, count: number) {
  const index = products.value.findIndex(item => item.id === updated.id)
  if (index >= 0) products.value.splice(index, 1, updated)
  restockTarget.value = null
  restockNotice.value = t('restockDone').replace('{count}', count.toLocaleString(intlLocale.value))
  clearTimeout(restockNoticeTimer)
  restockNoticeTimer = setTimeout(() => { restockNotice.value = '' }, 6000)
}

function formatMoney(value: string, currency = 'EGP') {
  const numeric = Number(value)

  if (!Number.isFinite(numeric)) {
    return `${value} ${currency}`
  }

  return new Intl.NumberFormat(intlLocale.value, {
    style: 'currency',
    currency,
    maximumFractionDigits: 2
  }).format(numeric)
}

function formatInventoryValue(product: AdminProduct) {
  const totals = product.inventory_value_by_currency || []

  if (totals.length) {
    return totals
      .map(item => formatMoney(item.amount, item.currency))
      .join(' + ')
  }

  if (
    product.inventory_value !== null &&
    product.inventory_value !== undefined &&
    product.inventory_value_currency
  ) {
    return formatMoney(
      product.inventory_value,
      product.inventory_value_currency
    )
  }

  return formatMoney('0.00', product.currency || 'EGP')
}

function formatBatchTotal(batch: AdminProduct['product_props'][number]) {
  const total =
    batch.batch_total_value ??
    (Number(batch.price) * batch.quantity).toFixed(2)

  return formatMoney(total, batch.currency)
}

function formatDate(value: string | null) {
  if (!value) return '?'

  const date = new Date(value)

  return Number.isNaN(date.getTime())
    ? '?'
    : new Intl.DateTimeFormat(intlLocale.value, {
        day: '2-digit',
        month: 'short',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit'
      }).format(date)
}

function productOriginal(product: AdminProduct) {
  return (
    product.images.find(image => image.image_type === 'original') ||
    product.images[0]
  )
}

function generatedImages(product: AdminProduct) {
  return product.images.filter(image => image.image_type === 'generated')
}

function stockStatus(product: AdminProduct) {
  return product.stock_status || (
    product.quantity > 0 ? 'in_stock' : 'sold_out'
  )
}

/**
 * Safely convert values that may be strings, numbers, null, or undefined.
 */
function normalizeBatchDraftValue(value: unknown): string {
  return value === null || value === undefined
    ? ''
    : String(value).trim()
}

/* -------------------------------------------------------------------------- */
/* Product batch editor                                                       */
/* -------------------------------------------------------------------------- */

function createBatchDraft(): ProductBatchDraft {
  return {
    key: ++nextBatchDraftKey,
    quantity: '',
    colorName: '',
    colorHex: '#808080',
    price: normalizeBatchDraftValue(productForm.value.price),
    priceManuallySet: false,
    description: '',
    photo: null
  }
}

/** Editable copy of an existing batch; `original` lets the save send only the fields that changed. */
function batchDraftFromProp(prop: ProductPropBatch): ProductBatchDraft {
  const original = {
    quantity: Number(prop.quantity) || 0,
    colorName: prop.color_name || '',
    colorHex: (prop.color_hex || '#808080').toUpperCase(),
    price: normalizeBatchDraftValue(prop.price),
    description: prop.description || ''
  }
  return {
    key: ++nextBatchDraftKey,
    id: prop.id,
    allocated: Math.max(0, Number(prop.allocated_quantity) || 0),
    photoUrl: prop.photo_url || null,
    original,
    quantity: String(original.quantity),
    colorName: original.colorName,
    colorHex: original.colorHex,
    price: original.price,
    priceManuallySet: true,
    description: original.description,
    photo: null
  }
}

/** Validate one batch draft and return its API payload; throws a user-facing message. */
function readBatchDraft(batch: ProductBatchDraft, index: number) {
  const quantityText = normalizeBatchDraftValue(batch.quantity)
  const quantity = Number(quantityText)
  const batchColor = batch.colorName.trim()
  const batchPrice = normalizeBatchDraftValue(batch.price)

  if (
    quantityText === '' ||
    !Number.isSafeInteger(quantity) ||
    quantity < 0
  ) {
    throw new Error(
      `${t('batchNumber')} ${index + 1}: ${t('batchQuantityRequired')}`
    )
  }

  if (!batchColor) {
    throw new Error(
      `${t('batchNumber')} ${index + 1}: ${t('colorRequired')}`
    )
  }

  if (
    batchPrice &&
    (!Number.isFinite(Number(batchPrice)) || Number(batchPrice) < 0)
  ) {
    throw new Error(
      `${t('batchNumber')} ${index + 1}: ${t('invalidBatchPrice')}`
    )
  }

  return {
    quantity,
    color_name: batchColor,
    color_hex: batch.colorHex.toUpperCase(),
    ...(batchPrice ? { price: batchPrice } : {}),
    description: batch.description.trim() || null
  }
}

/** Edit mode: validate every batch first, so an invalid row stops the save before anything is written. */
function planBatchEdits() {
  return batchDrafts.value.map((batch, index) => {
    const data = readBatchDraft(batch, index)
    if (batch.id && data.quantity < (batch.allocated || 0)) {
      throw new Error(
        `${t('batchNumber')} ${index + 1}: ${batch.allocated} ${t('heldByMerchants')}`
      )
    }
    return { batch, data }
  })
}

/** Edit mode: update changed batches and create new ones; returns the batch id for every draft (photo uploads). */
async function applyBatchEdits(productId: string, plan: ReturnType<typeof planBatchEdits>) {
  const ids: string[] = []
  for (const { batch, data } of plan) {
    if (batch.id && batch.original) {
      const changes: { quantity?: number; price?: string; color_name?: string; color_hex?: string; description?: string } = {}
      if (data.quantity !== batch.original.quantity) changes.quantity = data.quantity
      if (data.color_name !== batch.original.colorName) changes.color_name = data.color_name
      if (data.color_hex !== batch.original.colorHex) changes.color_hex = data.color_hex
      if (data.price && Number(data.price) !== Number(batch.original.price)) changes.price = data.price
      if ((data.description || '') !== batch.original.description) changes.description = data.description || ''
      if (Object.keys(changes).length) {
        await api.updateProductProp(productId, batch.id, changes)
      }
      ids.push(batch.id)
    } else {
      const created = await api.createProductProp(productId, {
        price: data.price || normalizeBatchDraftValue(productForm.value.price) || '0',
        quantity: data.quantity,
        color_name: data.color_name,
        color_hex: data.color_hex,
        currency: productForm.value.currency.toUpperCase(),
        description: data.description
      })
      ids.push(created.product_prop?.id || '')
    }
  }
  return ids
}

function addProductBatch() {
  if (!canStock.value) return

  batchDrafts.value.push(createBatchDraft())

  // Adding a batch automatically expands the editor.
  productBatchEditorExpanded.value = true
}

function removeProductBatch(index: number) {
  const batch = batchDrafts.value[index]

  // Existing batches cannot be deleted here; a new product keeps at least one batch.
  if (!canStock.value || !batch || batch.id) return
  if (editorMode.value === 'create' && batchDrafts.value.length <= 1) return

  batchDrafts.value.splice(index, 1)
}

function markBatchPriceManual(index: number) {
  const batch = batchDrafts.value[index]

  if (batch) {
    batch.priceManuallySet = true
  }
}

function onBatchPhotoSelected(index: number, event: Event) {
  const input = event.target as HTMLInputElement
  const batch = batchDrafts.value[index]

  if (batch) {
    batch.photo = input.files?.[0] || null
  }
}

watch(() => productForm.value.price, price => {
  for (const batch of batchDrafts.value) {
    if (!batch.priceManuallySet) {
      batch.price = normalizeBatchDraftValue(price)
    }
  }
})

/* -------------------------------------------------------------------------- */
/* Product details                                                            */
/* -------------------------------------------------------------------------- */

async function toggleDetails(id: string) {
  expandedId.value = expandedId.value === id ? null : id

  if (expandedId.value === id && !inventoryByProduct.value[id]) {
    inventoryLoading.value = id

    try {
      const result = await api.getProductInventory(id)
      inventoryByProduct.value[id] = result.items
    } catch {
      inventoryByProduct.value[id] = []
    } finally {
      inventoryLoading.value = null
    }
  }
}

/* -------------------------------------------------------------------------- */
/* Merchant inventory and source merchant autocomplete                       */
/* -------------------------------------------------------------------------- */

async function loadMerchants() {
  if (!canStock.value) return

  const result = await api.getMerchants()

  merchants.value = result.items.filter(item => item.is_active)
}

function normalizeMerchantName(value: string): string {
  return value.trim().toLocaleLowerCase()
}

/**
 * Creates a supplier in the shared merchant directory.
 *
 * Existing suppliers are reused.
 * New suppliers are created through the existing Admin API.
 * Concurrent duplicate creation is handled by refreshing the directory.
 */
async function persistSourceMerchant(
  name: string
): Promise<EntityAutocompleteItem> {
  const cleanName = name.trim()

  if (!cleanName) {
    throw new Error('Supplier name is required.')
  }

  if (cleanName.length > 160) {
    throw new Error('Supplier name cannot exceed 160 characters.')
  }

  const normalizedName = normalizeMerchantName(cleanName)

  const existing = merchants.value.find(
    merchant =>
      normalizeMerchantName(merchant.name) === normalizedName
  )

  if (existing) {
    return {
      id: String(existing.id),
      label: existing.name,
      description: existing.merchant_type ?? undefined
    }
  }

  if (!canStock.value) {
    throw new Error('Only Admin and Dev can create merchants.')
  }

  try {
    await api.createMerchant({
      name: cleanName,
      merchant_type: 'dealer'
    } as Parameters<typeof api.createMerchant>[0])
  } catch (cause) {
    // Handle a possible duplicate created by another user.
    try {
      await loadMerchants()

      const duplicate = merchants.value.find(
        merchant =>
          normalizeMerchantName(merchant.name) === normalizedName
      )

      if (duplicate) {
        return {
          id: String(duplicate.id),
          label: duplicate.name,
          description: duplicate.merchant_type ?? undefined
        }
      }
    } catch {
      // Preserve the original creation error.
    }

    throw cause
  }

  // Retrieve the database ID of the newly created merchant.
  await loadMerchants()

  const created = merchants.value.find(
    merchant =>
      normalizeMerchantName(merchant.name) === normalizedName
  )

  if (!created) {
    throw new Error(
      'Merchant was created, but its ID could not be retrieved. Refresh the merchant list and try again.'
    )
  }

  window.dispatchEvent(
    new CustomEvent('catalogai:merchants-changed')
  )

  return {
    id: String(created.id),
    label: created.name,
    description: created.merchant_type ?? undefined
  }
}
function openStockProduct(product: AdminProduct) {
  if (!canStock.value) return

  stockProductTarget.value = product

  stockForm.value = {
    mode: 'fifo',
    merchantId: merchants.value[0]?.id || '',
    quantity: '',
    note: '',
    productPropId: '',
    price: '',
    colorName: '',
    colorHex: '#808080',
    currency: 'EGP'
  }

  stockError.value = ''
}

function openNewProductBatch(product: AdminProduct) {
  if (!canWrite.value) return

  stockProductTarget.value = product

  stockForm.value = {
    mode: 'batch-create',
    merchantId: '',
    quantity: '',
    note: '',
    productPropId: '',
    price: '',
    colorName: '',
    colorHex: product.color_hex || '#808080',
    currency: product.currency || 'EGP'
  }

  stockError.value = ''
}

function openEditProductBatch(
  product: AdminProduct,
  batch: AdminProduct['product_props'][number]
) {
  if (!canStock.value) return

  stockProductTarget.value = product

  stockForm.value = {
    mode: 'edit',
    merchantId: '',
    quantity: '',
    note: '',
    productPropId: batch.id,
    price: batch.price,
    colorName: batch.color_name,
    colorHex: batch.color_hex,
    currency: batch.currency
  }

  stockError.value = ''
}

async function receiveStock() {
  const product = stockProductTarget.value
  const quantity = Number(stockForm.value.quantity)
  const price = normalizeBatchDraftValue(stockForm.value.price)

  if (!product || stockBusy.value) return

  if (
    stockForm.value.mode === 'selected' &&
    !stockForm.value.productPropId
  ) {
    stockError.value = t('selectProductBatch')
    return
  }

  if (stockForm.value.mode === 'edit') {
    if (
      !stockForm.value.productPropId ||
      !price ||
      !stockForm.value.colorName.trim()
    ) {
      stockError.value = t('batchFieldsRequired')
      return
    }
  } else if (stockForm.value.mode === 'batch-create') {
    if (
      !Number.isSafeInteger(quantity) ||
      quantity < 0 ||
      !price
    ) {
      stockError.value = t('productBatchNeedsDetails')
      return
    }
  } else if (
    !stockForm.value.merchantId ||
    !Number.isSafeInteger(quantity) ||
    quantity <= 0
  ) {
    stockError.value = t('stockValidation')
    return
  }

  if (
    (stockForm.value.mode === 'new' ||
      stockForm.value.mode === 'batch-create') &&
    !price
  ) {
    stockError.value = t('batchFieldsRequired')
    return
  }

  stockBusy.value = true
  stockError.value = ''

  try {
    if (stockForm.value.mode === 'edit') {
      await api.updateProductProp(
        product.id,
        stockForm.value.productPropId,
        {
          price,
          color_name: stockForm.value.colorName.trim(),
          color_hex: stockForm.value.colorHex.toUpperCase(),
          currency: stockForm.value.currency.toUpperCase()
        }
      )
    } else if (stockForm.value.mode === 'batch-create') {
      const colorName = stockForm.value.colorName.trim()

      await api.createProductProp(product.id, {
        price,
        quantity,
        ...(colorName
          ? {
              color_name: colorName,
              color_hex: stockForm.value.colorHex.toUpperCase()
            }
          : {}),
        currency: stockForm.value.currency.toUpperCase(),
        note: stockForm.value.note.trim() || undefined
      })
    } else if (stockForm.value.mode === 'new') {
      const colorName = stockForm.value.colorName.trim()

      await api.stockProduct(product.id, {
        mode:stockForm.value.mode,
        merchant_id: stockForm.value.merchantId,
        quantity,
        price,
        ...(colorName
          ? {
              color_name: colorName,
              color_hex: stockForm.value.colorHex.toUpperCase()
            }
          : {}),
        currency: stockForm.value.currency.toUpperCase(),
        note: stockForm.value.note.trim() || undefined
      })
    } else {
      await api.stockProduct(product.id, {
        mode:stockForm.value.mode,
        merchant_id: stockForm.value.merchantId,
        quantity,
        product_prop_id:
          stockForm.value.mode === 'selected'
            ? stockForm.value.productPropId
            : undefined,
        note: stockForm.value.note.trim() || undefined
      })
    }

    const inventory = await api.getProductInventory(product.id)

    inventoryByProduct.value[product.id] = inventory.items
    stockProductTarget.value = null

    await loadProducts(true)
  } catch (cause) {
    stockError.value =
      cause instanceof Error ? cause.message : t('stockFailed')
  } finally {
    stockBusy.value = false
  }
}

/* -------------------------------------------------------------------------- */
/* Loading products                                                           */
/* -------------------------------------------------------------------------- */

async function loadProducts(isRefresh = false) {
  if (isRefresh) refreshing.value = true
  else loading.value = true

  error.value = ''

  try {
    const result: AdminProductsResponse = await api.getProducts({
      search: search.value,
      stockStatus: stockFilter.value,
      limit: pageSize,
      offset: page.value * pageSize
    })

    products.value = result.items
    total.value = result.total ?? 0
    hasMore.value = result.has_more

    if (
      expandedId.value &&
      !result.items.some(item => item.id === expandedId.value)
    ) {
      expandedId.value = null
    }
  } catch (cause) {
    error.value =
      cause instanceof Error ? cause.message : 'Could not load products.'
  } finally {
    loading.value = false
    refreshing.value = false
  }
}

watch(search, () => {
  if (searchTimer) clearTimeout(searchTimer)

  searchTimer = setTimeout(() => {
    page.value = 0
    void loadProducts()
  }, 280)
})

watch(stockFilter, () => {
  page.value = 0
  void loadProducts()
})

watch(() => route.query.product, value => {
  if (
    typeof value === 'string' &&
    products.value.some(item => item.id === value)
  ) {
    expandedId.value = value
  }
})

function handleProductsChanged() {
  void loadProducts(true)

  if (expandedId.value) {
    const productId = expandedId.value

    void api.getProductInventory(productId)
      .then(result => {
        if (expandedId.value === productId) {
          inventoryByProduct.value[productId] = result.items
        }
      })
      .catch(() => undefined)
  }
}

function handleMerchantsChanged() {
  void loadMerchants().catch(() => {
    merchants.value = []
  })
}

onMounted(async () => {
  // The source-merchant picker (and its UI library) is only needed in the editor modal.
  prefetchOnIdle(() => import('../../components/common/EntityAutocomplete.vue'))
  window.addEventListener(
    'catalogai:products-changed',
    handleProductsChanged
  )

  window.addEventListener(
    'catalogai:merchants-changed',
    handleMerchantsChanged
  )

  try {
    currentUser.value = await api.getMe()
  } catch {
    currentUser.value = null
  }

  await Promise.all([
    loadProducts(),
    loadMerchants().catch(() => {
      merchants.value = []
    })
  ])

  const requestedProduct =
    typeof route.query.product === 'string'
      ? route.query.product
      : null

  if (
    requestedProduct &&
    products.value.some(item => item.id === requestedProduct)
  ) {
    expandedId.value = requestedProduct
  }
})

onBeforeUnmount(() => {
  if (searchTimer) clearTimeout(searchTimer)

  window.removeEventListener(
    'catalogai:products-changed',
    handleProductsChanged
  )

  window.removeEventListener(
    'catalogai:merchants-changed',
    handleMerchantsChanged
  )
})

function changePage(next: number) {
  page.value = canWrite.value
    ? Math.max(0, Math.min(totalPages.value - 1, next))
    : Math.max(0, next)

  void loadProducts()
}

/* -------------------------------------------------------------------------- */
/* Product editor                                                             */
/* -------------------------------------------------------------------------- */

function openCreateProduct() {
  if (!canStock.value) return

  editorMode.value = 'create'
  editingProduct.value = null
  selectedSourceMerchantId.value = null

  productForm.value = {
    ...createEmptyProductForm(),
    quantity: '0'
  }

  selectedPhoto.value = null
  batchDrafts.value = [createBatchDraft()]

  productBatchEditorExpanded.value = true

  editorError.value = ''
  editorNotice.value = ''
  editorOpen.value = true
}

function openEditProduct(product: AdminProduct) {
  editorMode.value = 'edit'
  editingProduct.value = product

  const productWithMerchant = product as AdminProduct & {
    merchant_id?: string | null
    merchant_name?: string | null
    merchant?: string | null
  }

  selectedSourceMerchantId.value =
    productWithMerchant.merchant_id
      ? String(productWithMerchant.merchant_id)
      : null

  productForm.value = {
    name: product.name,
    brand: product.brand || '',
    sku: product.sku || '',
    merchant:
      productWithMerchant.merchant_name ||
      productWithMerchant.merchant ||
      '',
    description: product.description || '',
    price: String(product.price),
    currency: product.currency || 'EGP',
    quantity: String(product.quantity),
    colorName: product.color_name || '',
    colorHex: product.color_hex || '#808080'
  }

  selectedPhoto.value = null
  // Admin/Dev edit the existing batches and may add new ones in the same modal.
  batchDrafts.value = canStock.value
    ? [...(product.product_props || [])]
        .sort((a, b) => String(a.created_at || '').localeCompare(String(b.created_at || '')))
        .map(batchDraftFromProp)
    : []
  productBatchEditorExpanded.value = true
  editorError.value = ''
  editorNotice.value = ''
  editorOpen.value = true
}
function onPhotoSelected(event: Event) {
  const input = event.target as HTMLInputElement
  selectedPhoto.value = input.files?.[0] || null
}

async function saveProduct() {
  if (
    !canWrite.value ||
    (editorMode.value === 'create' && !canStock.value) ||
    editorBusy.value
  ) {
    return
  }

  editorBusy.value = true
  editorError.value = ''
  editorNotice.value = ''

  try {
    const productPrice = normalizeBatchDraftValue(productForm.value.price)
    const merchantName = productForm.value.merchant.trim()

    let merchantId: string | null = selectedSourceMerchantId.value

    /* ---------------------------------------------------------------------- */
    /* Resolve source merchant ID                                             */
    /* ---------------------------------------------------------------------- */

    if (!merchantName) {
      merchantId = null
    } else if (canStock.value) {
      // First verify that the selected ID belongs to the displayed name.
      const selectedMerchant = merchants.value.find(
        merchant =>
          String(merchant.id) === merchantId &&
          normalizeMerchantName(merchant.name) ===
            normalizeMerchantName(merchantName)
      )

      // Otherwise look for an existing merchant by exact name.
      const existingMerchant = selectedMerchant ||
        merchants.value.find(
          merchant =>
            normalizeMerchantName(merchant.name) ===
              normalizeMerchantName(merchantName)
        )

      if (existingMerchant) {
        merchantId = String(existingMerchant.id)
        productForm.value.merchant = existingMerchant.name
      } else {
        // Create the merchant and retrieve its database ID.
        const created = await persistSourceMerchant(merchantName)

        merchantId = created.id
        productForm.value.merchant = created.label
      }
    } else if (!merchantId) {
      // A user without merchant-management permissions must retain
      // the existing merchant ID rather than submitting a merchant name.
      throw new Error(
        'The existing merchant ID is missing. Reload the product before editing.'
      )
    }

    selectedSourceMerchantId.value = merchantId

    /* ---------------------------------------------------------------------- */
    /* Product payload                                                        */
    /* ---------------------------------------------------------------------- */

    const payload: {
      name: string
      brand: string | null
      sku: string | null
      merchant_id: string | null
      description: string | null
      price?: string
      currency?: string
      color_name?: string
      color_hex?: string
    } = {
      name: productForm.value.name.trim(),
      brand: productForm.value.brand.trim() || null,
      sku: productForm.value.sku.trim() || null,
      merchant_id: merchantId,
      description: productForm.value.description.trim() || null
    }

    const colorName = productForm.value.colorName.trim()

    const colorPayload = colorName
      ? {
          color_name: colorName,
          color_hex: productForm.value.colorHex.toUpperCase()
        }
      : {}

    // Moderators can edit product metadata but cannot modify batch attributes.
    if (editorMode.value === 'create' || canStock.value) {
      payload.price = productPrice
      payload.currency = productForm.value.currency.toUpperCase()
      Object.assign(payload, colorPayload)
    }

    let productId = editingProduct.value?.id
    let createdBatchIds: string[] = []

    /* ---------------------------------------------------------------------- */
    /* Create product                                                         */
    /* ---------------------------------------------------------------------- */

    if (editorMode.value === 'create') {
      if (!canStock.value) {
        throw new Error(t('onlyAdminDevCreateProduct'))
      }

      if (!batchDrafts.value.length) {
        throw new Error(t('atLeastOneBatchRequired'))
      }

      const batches = batchDrafts.value.map(readBatchDraft)

      const totalQuantity = batches.reduce(
        (sum, batch) => sum + batch.quantity,
        0
      )

      if (
        !Number.isSafeInteger(totalQuantity) ||
        totalQuantity > 2_147_483_647
      ) {
        throw new Error(t('batchQuantityTotalTooLarge'))
      }

      const firstBatch = batches[0]!

      const result = await api.createProduct({
        ...payload,
        price: productPrice,
        color_name: firstBatch.color_name,
        color_hex: firstBatch.color_hex,
        quantity: totalQuantity,
        currency: productForm.value.currency.toUpperCase(),
        batches
      })

      productId = result.product.id

      createdBatchIds =
        result.created_batch_ids ||
        result.product.product_props?.map(batch => batch.id) ||
        []

    /* ---------------------------------------------------------------------- */
    /* Update product                                                         */
    /* ---------------------------------------------------------------------- */

    } else if (productId) {
      const batchPlan = canStock.value ? planBatchEdits() : []

      await api.updateProduct(productId, {
        ...payload,
        ...colorPayload
      })

      if (batchPlan.length) {
        createdBatchIds = await applyBatchEdits(productId, batchPlan)
      }
    } else {
      throw new Error('The product to edit could not be identified.')
    }

    /* ---------------------------------------------------------------------- */
    /* Upload product and batch images                                        */
    /* ---------------------------------------------------------------------- */

    const uploadIssues: string[] = []

    if (selectedPhoto.value && productId) {
      try {
        await api.uploadProductImage(productId, selectedPhoto.value)
      } catch (photoError) {
        uploadIssues.push(
          `Product photo: ${
            photoError instanceof Error
              ? photoError.message
              : 'Upload failed.'
          }`
        )
      }
    }

    if (productId && (editorMode.value === 'create' || createdBatchIds.length)) {
      for (
        let index = 0;
        index < batchDrafts.value.length;
        index += 1
      ) {
        const photo = batchDrafts.value[index]?.photo

        if (!photo) continue

        const batchId = createdBatchIds[index]

        if (!batchId) {
          uploadIssues.push(
            `${t('batchNumber')} ${index + 1}: ${t('batchPhotoUploadFailed')}`
          )
          continue
        }

        try {
          await api.uploadProductBatchImage(productId, batchId, photo)
        } catch (photoError) {
          uploadIssues.push(
            `${t('batchNumber')} ${index + 1}: ${
              photoError instanceof Error
                ? photoError.message
                : t('batchPhotoUploadFailed')
            }`
          )
        }
      }
    }

    /* ---------------------------------------------------------------------- */
    /* Refresh and close                                                      */
    /* ---------------------------------------------------------------------- */

    editorOpen.value = false

    await loadProducts(true)

    if (productId) {
      expandedId.value = productId
    }

    if (uploadIssues.length) {
      error.value =
        `${t('productSavedPhotoUploadFailed')} ${uploadIssues.join(' · ')}`
    }

  } catch (cause) {
    editorError.value =
      cause instanceof Error
        ? cause.message
        : 'Could not save the product.'

  } finally {
    editorBusy.value = false
  }
}

async function removeProduct(product: AdminProduct) {
  if (!canDelete.value || !import.meta.client) return

  const confirmed = window.confirm(
    t('confirmDeleteProduct').replace('{name}', product.name)
  )

  if (!confirmed) return

  try {
    await api.deleteProduct(product.id)

    if (expandedId.value === product.id) {
      expandedId.value = null
    }

    await loadProducts(true)
  } catch (cause) {
    error.value =
      cause instanceof Error
        ? cause.message
        : 'Could not delete this product.'
  }
}
</script>

<template>
  <AdminShell
    active="products"
    :title="t('products')"
    :subtitle="t('productsSubtitle')"
  >
    <template #default>
      <section
        class="product-overview-strip"
        :aria-label="t('productListSummary')"
      >
        <div class="overview-main">
          <span class="overview-icon">
            <Package :size="18" />
          </span>

          <div v-if="canWrite">
            <strong>{{ total.toLocaleString(intlLocale) }}</strong>
            <small>{{ t('productInThisView') }}</small>
          </div>

          <div v-else>
            <strong>{{ t('products') }}</strong>
            <small>{{ t('readOnlyAccess') }}</small>
          </div>
        </div>

        <div class="overview-actions">
          <div class="overview-hint">
            <ShieldCheck :size="15" />
            {{ canWrite ? t('canManageProducts') : t('readOnlyAccess') }}
          </div>

          <button
            v-if="canStock"
            class="add-product-button"
            @click="openCreateProduct"
          >
            <Package :size="15" />
            {{ t('addProduct') }}
          </button>
        </div>
      </section>

      <section class="product-list-card">
        <div class="product-list-toolbar">
          <div class="product-search">
            <Search :size="16" />
            <input
              v-model="search"
              :aria-label="t('searchProducts')"
              :placeholder="t('searchProducts')"
            />
            <button
              v-if="search"
              :aria-label="t('clearFilters')"
              @click="search = ''"
            >
              <X :size="14" />
            </button>
          </div>

          <label class="stock-filter">
            <span>{{ t('status') }}</span>
            <select
              v-model="stockFilter"
              :aria-label="t('filterStock')"
            >
              <option value="">{{ t('allProducts') }}</option>
              <option value="in_stock">{{ t('inStockOption') }}</option>
              <option value="sold_out">{{ t('soldOutOption') }}</option>
            </select>
            <ChevronDown :size="13" />
          </label>

          <button
            class="products-refresh"
            :disabled="loading || refreshing"
            :aria-label="t('refreshProducts')"
            :title="t('refreshProducts')"
            @click="loadProducts(true)"
          >
            <RefreshCw
              :size="16"
              :class="{ 'spin-refresh': refreshing }"
            />
          </button>
        </div>

        <div v-if="error" class="products-error" role="alert">
          <ShieldCheck :size="17" />
          <span>{{ error }}</span>
          <button @click="loadProducts(true)">
            {{ t('tryAgain') }}
          </button>
        </div>

        <div v-else-if="loading" class="products-loading" role="status">
          <LoaderCircle :size="20" class="spin-refresh" />
          {{ t('loadingCatalog') }}
        </div>

        <div v-else-if="products.length === 0" class="products-empty">
          <span>
            <PackageOpen :size="25" />
          </span>
          <strong>{{ t('noProducts') }}</strong>
          <p>{{ t('trySearchOrFilter') }}</p>
          <button @click="search = ''; stockFilter = ''">
            {{ t('clearFilters') }}
          </button>
        </div>

        <div
          v-else
          class="products-list"
          :aria-label="t('productCatalog')"
        >
          <article
            v-for="product in products"
            :key="product.id"
            class="product-entry"
          >
            <div class="product-row">
              <div class="product-identity">
                <button
                  class="product-thumb"
                  :aria-label="`${t('viewProductDetails')}: ${product.name}`"
                  @click="toggleDetails(product.id)"
                >
                  <img
                    v-if="productOriginal(product)"
                    :src="api.apiUrl(productOriginal(product)!.url)"
                    :alt="`${product.name} original photo`"
                  />
                  <span v-else>
                    <ImageIcon :size="20" />
                  </span>
                </button>

                <div class="product-title-copy">
                  <button
                    class="product-name-button"
                    @click="toggleDetails(product.id)"
                  >
                    {{ product.name }}
                  </button>

                  <span class="product-sku">
                    {{ product.brand || product.sku || t('skuMissing') }}
                  </span>

                  <span
                    v-if="product.color_name"
                    class="product-color-label"
                  >
                    <i
                      :style="{
                        backgroundColor: product.color_hex || '#808080'
                      }"
                    />
                    {{ product.color_name }}
                  </span>

                  <small class="product-id">
                    {{ product.id.slice(0, 8) }}
                  </small>
                </div>
              </div>


              <div class="product-avg-price-cell">
                <strong >
                  <b>{{ averageBatchPrice(product) }}</b>
                </strong>
                <span  class="product-avg-price" :title="t('avgPriceHint')">
                  {{ t('avgPrice') }}
                </span>
              </div>

              <div class="product-quantity-cell">
                <strong>
                  {{ product.quantity.toLocaleString(intlLocale) }}
                </strong>
                <small>{{ t('inQuantity') }}</small>
              </div>

              <div class="product-value-cell">
                <strong>{{ formatInventoryValue(product) }}</strong>
                <small>{{ t('productTotalValue') }}</small>
              </div>

              <div class="product-status-cell">
                <span :class="['stock-pill', stockStatus(product)]">
                  <CircleCheck
                    v-if="stockStatus(product) === 'in_stock'"
                    :size="12"
                  />
                  <PackageX v-else :size="12" />
                  {{
                    stockStatus(product) === 'in_stock'
                      ? t('inStock')
                      : t('soldOut')
                  }}
                </span>
                <small class="catalog-status">{{ product.status }}</small>
              </div>

              <div class="product-images-cell">
                <span class="image-count">
                  <ImageIcon :size="14" />
                  {{ product.images.length }}
                </span>
                <small>{{ t('photos') }}</small>
              </div>

              <button
                :class="[
                  'expand-product',
                  { expanded: expandedId === product.id }
                ]"
                :aria-label="`${
                  expandedId === product.id
                    ? t('hideProductDetails')
                    : t('viewProductDetails')
                } ${product.name}`"
                @click="toggleDetails(product.id)"
              >
                <ChevronDown :size="17" />
              </button>
            </div>

            <div
              v-if="expandedId === product.id"
              class="product-detail-panel"
            >
              <div class="detail-heading">
                <div>
                  <p class="detail-eyebrow">{{ t('productRecord') }}</p>
                  <h3>{{ product.name }}</h3>
                </div>

                <div class="detail-heading-actions">
                  <span
                    class="detail-stock"
                    :class="stockStatus(product)"
                  >
                    {{
                      stockStatus(product) === 'in_stock'
                        ? t('availableForSale')
                        : t('outOfStock')
                    }}
                  </span>

                  <button
                    v-if="canStock && product.product_props.length"
                    class="product-restock-button"
                    :title="t('restockHint')"
                    @click="restockTarget = product"
                  >
                    {{ t('restockAction') }}
                  </button>

                  <button
                    v-if="canWrite"
                    class="product-edit-button"
                    @click="openEditProduct(product)"
                  >
                    {{ t('editProductAction') }}
                  </button>

                  <button
                    v-if="canDelete"
                    class="product-delete-button"
                    @click="removeProduct(product)"
                  >
                    {{ t('deleteProductAction') }}
                  </button>
                </div>
              </div>

              <p v-if="restockNotice" class="restock-notice" role="status">{{ restockNotice }}</p>

              <div class="detail-meta-grid">
                <!--
                <div>
                  <span>{{ t('productPrice') }}</span>
                  <strong>{{ formatMoney(product.price, product.currency) }}</strong>
                </div>
                <div>
                  <span>{{ t('availableQuantity') }}</span>
                  <strong>{{ product.quantity.toLocaleString(intlLocale) }}</strong>
                </div>
                -->

                <div>
                  <span>{{ t('createdOn') }}</span>
                  <strong>
                    <CalendarDays :size="13" />
                    {{ formatDate(product.created_at) }}
                  </strong>
                </div>

                <div>
                  <span>{{ t('lastUpdated') }}</span>
                  <strong>
                    <CalendarClock :size="13" />
                    {{ formatDate(product.updated_at) }}
                  </strong>
                </div>
              </div>

              <!-- Product batches: collapsible -->
              <section class="product-batches-panel">
                <header>
                  <button
                    type="button"
                    class="product-batches-collapse"
                    :aria-expanded="productBatchesExpanded"
                    :aria-controls="`product-batches-${product.id}`"
                    @click="
                      productBatchesExpanded = !productBatchesExpanded
                    "
                  >
                    <span>
                      <strong>{{ t('productBatches') }}</strong>
                      <small>{{ t('productBatchesHint') }}</small>
                      <small class="product-total-inline">
                        {{ t('productTotalValue') }}:
                        <strong>{{ formatInventoryValue(product) }}</strong>
                      </small>
                    </span>

                    <ChevronDown
                      :class="{
                        'collapse-chevron-open': productBatchesExpanded
                      }"
                      :size="17"
                    />
                  </button>

                  <button
                    v-if="canWrite"
                    class="product-edit-button"
                    @click="openNewProductBatch(product)"
                  >
                    {{ t('addPriceColorBatch') }}
                  </button>
                </header>

                <div
                  v-show="productBatchesExpanded"
                  :id="`product-batches-${product.id}`"
                >
                  <div
                    v-if="product.product_props?.length"
                    class="product-batch-list"
                  >
                    <article
                      v-for="batch in product.product_props"
                      :key="batch.id"
                      class="product-batch-card"
                    >
                      <div class="product-batch-top">
                        <span
                          class="color-dot"
                          :style="{
                            backgroundColor: batch.color_hex || '#808080'
                          }"
                        />

                        <strong>
                          {{ formatMoney(batch.price, batch.currency) }}
                        </strong>

                        <span class="batch-quantity">
                          {{ batch.quantity.toLocaleString(intlLocale) }}
                          {{ t('units') }}
                        </span>

<!--                        <button-->
<!--                          v-if="canStock"-->
<!--                          type="button"-->
<!--                          class="batch-edit-button"-->
<!--                          @click="openEditProductBatch(product, batch)"-->
<!--                        >-->
<!--                          {{ t('editBatch') }}-->
<!--                        </button>-->
                      </div>

                      <div class="product-batch-meta">
                        <span>
                          {{ batch.color_name }} · {{ batch.color_hex }}
                        </span>
                        <span>{{ formatDate(batch.created_at) }}</span>
                      </div>

                      <p
                        v-if="batch.description"
                        class="product-batch-description"
                      >
                        {{ batch.description }}
                      </p>

                      <img
                        v-if="batch.photo_url"
                        class="product-batch-photo"
                        :src="api.apiUrl(batch.photo_url)"
                        :alt="`${product.name} · ${batch.color_name}`"
                        loading="lazy"
                      />

                      <div class="product-batch-total">
                        <span>{{ t('batchTotalValue') }}</span>
                        <strong>{{ formatBatchTotal(batch) }}</strong>
                      </div>

                      <div class="product-batch-merchants">
                        <span
                          v-for="allocation in batch.merchant_stocks || []"
                          :key="allocation.merchant_id"
                        >
                          {{ allocation.merchant_name || allocation.merchant_id }}:
                          {{ allocation.quantity }}
                        </span>

                        <span v-if="(batch.unassigned_quantity ?? 0) > 0">
                          {{ t('unassignedQuantity') }}:
                          {{
                            batch.unassigned_quantity?.toLocaleString(
                              intlLocale
                            )
                          }}
                        </span>

                        <span
                          v-if="
                            !batch.merchant_stocks?.length &&
                            !(batch.unassigned_quantity ?? batch.quantity)
                          "
                        >
                          {{ t('noMerchantStock') }}
                        </span>
                      </div>
                    </article>
                  </div>

                  <p v-else class="inventory-empty">
                    {{ t('noProductBatches') }}
                  </p>
                </div>
              </section>

              <section class="merchant-inventory-panel">
                <header>
                  <div>
                    <strong>{{ t('merchantInventory') }}</strong>
                    <small>{{ t('merchantInventoryHint') }}</small>
                  </div>

                  <button
                    v-if="canStock"
                    class="product-edit-button"
                    @click="openStockProduct(product)"
                  >
                    {{ t('stockAtMerchant') }}
                  </button>
                </header>

                <div
                  v-if="inventoryLoading === product.id"
                  class="inventory-loading"
                >
                  {{ t('loadingInventory') }}
                </div>

                <div
                  v-else-if="(inventoryByProduct[product.id] || []).length"
                  class="merchant-inventory-list"
                >
                  <div
                    v-for="balance in inventoryByProduct[product.id]"
                    :key="`${balance.product_prop_id}:${balance.merchant_id}`"
                    class="merchant-balance-row"
                  >
                    <i
                      class="color-dot"
                      :style="{
                        backgroundColor: balance.color_hex || '#808080'
                      }"
                    />

                    <span class="text-amber-600">
                      {{ balance.merchant_name }} ·
                      {{ balance.color_name }} ·
                      {{ formatMoney(balance.sale_price, balance.currency) }}
                    </span>

                    <strong>
                      {{ balance.quantity.toLocaleString(intlLocale) }}
                    </strong>

                    <small>{{ t('units') }}</small>

                    <span>
                      {{ t('batchTotalValue') }}:
                      {{
                        formatMoney(
                          (
                            Number(balance.quantity ?? 0) *
                            Number(balance.sale_price ?? 0)
                          ).toLocaleString(intlLocale),
                          balance.currency
                        )
                      }}
                    </span>
                  </div>
                </div>

                <p v-else class="inventory-empty">
                  {{ t('noMerchantStock') }}
                </p>
              </section>

              <div class="product-color-line">
                <span
                  class="color-dot"
                  :style="{
                    backgroundColor: product.color_hex || '#808080'
                  }"
                />
                <strong>
                  {{ product.color_name || t('colorNotSet') }}
                </strong>
                <code>{{ product.color_hex || '?' }}</code>
              </div>

              <div class="detail-description">
                <div class="detail-block-title">
                  <FileImage :size="15" />
                  {{ t('productDescription') }}
                </div>

                <template
                  v-if="product.description_ar || product.description_en"
                >
                  <section
                    v-if="product.description_ar"
                    class="bilingual-description bilingual-description-ar"
                    lang="ar"
                    dir="rtl"
                  >
                    <strong>الوصف بالعربية</strong>
                    <p>{{ product.description_ar }}</p>
                  </section>

                  <section
                    v-if="product.description_en"
                    class="bilingual-description bilingual-description-en"
                    lang="en"
                    dir="ltr"
                  >
                    <strong>English description</strong>
                    <p>{{ product.description_en }}</p>
                  </section>
                </template>

                <p v-else>
                  {{ product.description || t('noDescription') }}
                </p>
              </div>

              <div class="detail-media-grid">
                <section class="media-section">
                  <div class="detail-block-title">
                    <ImageIcon :size="15" />
                    {{ t('originalPhoto') }}
                  </div>

                  <div
                    v-if="productOriginal(product)"
                    class="original-image-card"
                  >
                    <img
                      :src="api.apiUrl(productOriginal(product)!.url)"
                      :alt="`${product.name} original product photo`"
                    />
                    <a
                      :href="
                        api.imageDownloadUrl(
                          product.id,
                          productOriginal(product)!.id
                        )
                      "
                      :download="`${product.sku || product.id}-original`"
                    >
                      <Download :size="14" />
                      {{ t('downloadOriginal') }}
                    </a>
                  </div>

                  <div v-else class="no-media">
                    {{ t('originalPhotoStored') }}
                  </div>
                </section>

                <section class="media-section">
                  <div class="detail-block-title">
                    <Boxes :size="15" />
                    {{ t('generatedImages') }}
                    <span class="media-count">
                      {{ generatedImages(product).length }}
                    </span>
                  </div>

                  <div
                    v-if="generatedImages(product).length"
                    class="generated-gallery"
                  >
                    <article
                      v-for="image in generatedImages(product)"
                      :key="image.id"
                      class="generated-image-card"
                    >
                      <img
                        :src="api.apiUrl(image.url)"
                        :alt="`${product.name} ${image.variant} generated image`"
                      />

                      <div>
                        <span>
                          {{ image.variant || t('generatedVariant') }}
                        </span>

                        <a
                          :href="api.imageDownloadUrl(product.id, image.id)"
                          :download="`${product.sku || product.id}-${
                            image.variant || 'generated'
                          }`"
                          :aria-label="`Download ${image.variant} image`"
                        >
                          <Download :size="14" />
                        </a>
                      </div>
                    </article>
                  </div>

                  <div v-else class="no-media">
                    {{ t('generatedImagesMissing') }}
                  </div>
                </section>
              </div>

              <section class="barcode-section">
                <div class="detail-block-title">
                  <Barcode :size="15" />
                  {{ t('barcode') }}
                </div>

                <div v-if="product.barcode" class="barcode-card">
                  <div class="barcode-art">
                    <img
                      :src="api.barcodePreviewUrl(product.id)"
                      :alt="`Barcode ${product.barcode}`"
                    />
                  </div>

                  <div class="barcode-copy">
                    <strong>{{ product.barcode }}</strong>
                    <small>{{ product.barcode_format || 'Barcode' }}</small>
                  </div>

                  <a
                    :href="api.barcodeDownloadUrl(product.id)"
                    :download="`barcode-${product.barcode}.svg`"
                  >
                    <Download :size="14" />
                    {{ t('downloadBarcode') }}
                  </a>
                </div>

                <div v-else class="no-media">
                  {{ t('barcodeMissing') }}
                </div>
              </section>
            </div>
          </article>
        </div>

        <footer
          v-if="!loading && !error && products.length > 0"
          class="products-pagination"
        >
          <span v-if="canWrite">
            {{ t('showing') }}
            <strong>{{ rangeStart }}–{{ rangeEnd }}</strong>
            {{ t('of') }}
            <strong>{{ total }}</strong>
            {{ t('productsUnit') }}
          </span>

          <span v-else>
            {{ t('showing') }}
            <strong>{{ products.length }}</strong>
            {{ t('productsUnit') }}
          </span>

          <div>
            <button
              :disabled="page === 0"
              :aria-label="t('previousPage')"
              @click="changePage(page - 1)"
            >
              <ChevronLeft :size="16" />
            </button>

            <span v-if="canWrite">
              {{ t('page') }} {{ page + 1 }} {{ t('of') }} {{ totalPages }}
            </span>

            <span v-else>
              {{ t('page') }} {{ page + 1 }}
            </span>

            <button
              :disabled="
                canWrite ? page + 1 >= totalPages : !hasMore
              "
              :aria-label="t('nextPage')"
              @click="changePage(page + 1)"
            >
              <ChevronRight :size="16" />
            </button>
          </div>
        </footer>
      </section>

      <LazyRestockBatchesModal
        v-if="restockTarget"
        :product="restockTarget"
        @close="restockTarget = null"
        @restocked="onRestocked"
      />

      <!-- Stock / batch modal -->
      <div
        v-if="stockProductTarget"
        class="product-modal-backdrop"
        role="presentation"
        @click.self="stockProductTarget = null"
      >
        <section
          class="product-editor-modal stock-editor-modal"
          role="dialog"
          aria-modal="true"
          :aria-labelledby="'stock-editor-title'"
        >
          <header>
            <div>
              <p>
                {{
                  stockForm.mode === 'batch-create'
                    ? t('productBatches')
                    : t('merchantInventory')
                }}
              </p>

              <h2 id="stock-editor-title">
                {{
                  stockForm.mode === 'edit'
                    ? t('editBatch')
                    : stockForm.mode === 'new' ||
                        stockForm.mode === 'batch-create'
                      ? t('createNewBatch')
                      : t('stockAtMerchant')
                }}
              </h2>
            </div>

            <button
              type="button"
              :aria-label="t('closeProductEditor')"
              @click="stockProductTarget = null"
            >
              <X :size="18" />
            </button>
          </header>

          <form @submit.prevent="receiveStock">
            <div class="stock-product-summary">
              <span
                class="color-dot"
                :style="{
                  backgroundColor: stockProductTarget.color_hex || '#808080'
                }"
              />

              <div>
                <strong>{{ stockProductTarget.name }}</strong>
                <small>
                  {{
                    stockProductTarget.barcode ||
                    stockProductTarget.sku ||
                    stockProductTarget.id
                  }}
                </small>
              </div>
            </div>

            <div class="product-form-grid">
              <label
                v-if="
                  stockForm.mode !== 'edit' &&
                  stockForm.mode !== 'batch-create'
                "
                class="product-form-field product-form-wide"
              >
                <span>{{ t('stockBatchMode') }}</span>
                <select v-model="stockForm.mode">
                  <option value="fifo">{{ t('fifoOldestBatch') }}</option>
                  <option value="selected">
                    {{ t('selectExistingBatch') }}
                  </option>
<!--                  <option value="new">{{ t('createNewBatch') }}</option>-->
                </select>
              </label>

              <label
                v-if="stockForm.mode === 'selected'"
                class="product-form-field product-form-wide"
              >
                <span>{{ t('selectProductBatch') }} *</span>
                <select v-model="stockForm.productPropId" required>
                  <option value="" disabled>
                    {{ t('selectBatchPlaceholder') }}
                  </option>
                  <option
                    v-for="batch in stockProductTarget.product_props || []"
                    :key="batch.id"
                    :value="batch.id"
                  >
                    {{ formatMoney(batch.price, batch.currency) }} ·
                    {{ batch.color_name }} ·
                    {{ batch.quantity }} {{ t('units') }}
                  </option>
                </select>
              </label>

              <label
                v-if="
                  stockForm.mode === 'new' ||
                  stockForm.mode === 'edit' ||
                  stockForm.mode === 'batch-create'
                "
                class="product-form-field"
              >
                <span>{{ t('batchPrice') }} *</span>
                <input
                  v-model="stockForm.price"
                  type="number"
                  min="0"
                  step="0.01"
                  required
                  placeholder="0.00"
                />
              </label>

<!--              <label-->
<!--                v-if="-->
<!--                  stockForm.mode === 'new' ||-->
<!--                  stockForm.mode === 'edit' ||-->
<!--                  stockForm.mode === 'batch-create'-->
<!--                "-->
<!--                class="product-form-field"-->
<!--              >-->
<!--                <span>{{ t('batchCurrency') }} *</span>-->
<!--                <input-->
<!--                  v-model="stockForm.currency"-->
<!--                  minlength="3"-->
<!--                  maxlength="3"-->
<!--                  required-->
<!--                  placeholder="EGP"-->
<!--                />-->
<!--              </label>-->

              <label
                v-if="
                  stockForm.mode === 'new' ||
                  stockForm.mode === 'edit' ||
                  stockForm.mode === 'batch-create'
                "
                class="product-form-field"
              >
                <span>
                  {{ t('productColor') }}{{ stockForm.mode === 'edit' ? ' *' : '' }}
                </span>
                <input
                  v-model="stockForm.colorName"
                  :required="stockForm.mode === 'edit'"
                  maxlength="80"
                  :placeholder="t('colorNamePlaceholder')"
                />
              </label>

              <label
                v-if="
                  stockForm.mode === 'new' ||
                  stockForm.mode === 'edit' ||
                  stockForm.mode === 'batch-create'
                "
                class="product-form-field"
              >
                <span>
                  {{ t('colorSwatch') }}{{ stockForm.mode === 'edit' ? ' *' : '' }}
                </span>
                <div class="color-picker-wrap">
                  <input
                    v-model="stockForm.colorHex"
                    type="color"
                  />
                  <code>{{ stockForm.colorHex }}</code>
                </div>
              </label>

              <label
                v-if="
                  stockForm.mode !== 'edit' &&
                  stockForm.mode !== 'batch-create'
                "
                class="product-form-field product-form-wide"
              >
                <span>{{ t('receivingMerchant') }} *</span>
                <select v-model="stockForm.merchantId" required>
                  <option value="" disabled>
                    {{ t('selectMerchant') }}
                  </option>
                  <option
                    v-for="merchant in merchants"
                    :key="merchant.id"
                    :value="merchant.id"
                  >
                    {{ merchant.name }}
                  </option>
                </select>
              </label>

              <label
                v-if="stockForm.mode !== 'edit'"
                class="product-form-field product-form-wide"
              >
                <span>
                  {{
                    stockForm.mode === 'batch-create'
                      ? t('initialQuantity')
                      : t('quantityToReceive')
                  }}
                  *
                </span>
                <input
                  v-model="stockForm.quantity"
                  type="number"
                  :min="stockForm.mode === 'batch-create' ? 0 : 1"
                  step="1"
                  required
                  placeholder="0"
                />
              </label>

              <label
                v-if="stockForm.mode !== 'batch-create'"
                class="product-form-field product-form-wide"
              >
                <span>{{ t('batchPrice') }} *</span>
                <input
                  v-model="stockForm.price"
                  type="number"
                  :min="1"
                  step="1"
                  required
                  placeholder="1"
                />
              </label>

              <label
                v-if="stockForm.mode !== 'edit'"
                class="product-form-field product-form-wide"
              >
                <span>{{ t('stockNote') }}</span>
                <textarea
                  v-model="stockForm.note"
                  rows="2"
                  maxlength="1000"
                  :placeholder="t('stockNoteOptional')"
                />
              </label>
            </div>

            <p v-if="stockError" class="product-form-error" role="alert">
              {{ stockError }}
            </p>

            <footer>
              <span>
                {{
                  stockForm.mode === 'edit'
                    ? t('batchEditHint')
                    : stockForm.mode === 'batch-create'
                      ? t('batchCreatedWithoutMerchantHint')
                      : t('stockMovementRecorded')
                }}
              </span>

              <div>
                <button
                  type="button"
                  class="editor-cancel"
                  @click="stockProductTarget = null"
                >
                  {{ t('cancel') }}
                </button>

                <button
                  type="submit"
                  class="editor-save"
                  :disabled="
                    stockBusy ||
                    (
                      stockForm.mode !== 'edit' &&
                      stockForm.mode !== 'batch-create' &&
                      !merchants.length
                    )
                  "
                >
                  {{
                    stockBusy
                      ? t('loading')
                      : stockForm.mode === 'batch-create'
                        ? t('save')
                        : t('receiveStock')
                  }}
                </button>
              </div>
            </footer>
          </form>
        </section>
      </div>

      <!-- Create / edit product modal -->
      <div
        v-if="editorOpen"
        class="product-modal-backdrop"
        role="presentation"
        @click.self="editorOpen = false"
      >
        <section
          class="product-editor-modal"
          role="dialog"
          aria-modal="true"
          :aria-labelledby="'product-editor-title'"
        >
          <header>
            <div>
              <p>{{ t('catalogEyebrow') }}</p>
              <h2 id="product-editor-title">
                {{
                  editorMode === 'create'
                    ? t('addProductTitle')
                    : t('editProductTitle')
                }}
              </h2>
            </div>

            <button
              type="button"
              :aria-label="t('closeProductEditor')"
              @click="editorOpen = false"
            >
              <X :size="18" />
            </button>
          </header>

          <form @submit.prevent="saveProduct">
            <div class="product-form-grid">
              <label class="product-form-field product-form-wide">
                <span>{{ t('productName') }} *</span>
                <input
                  v-model="productForm.name"
                  required
                  maxlength="255"
                  :placeholder="t('productName')"
                />
              </label>

              <label class="product-form-field">
                <span>{{ t('sku') }}</span>
                <input
                  v-model="productForm.sku"
                  maxlength="100"
                  :placeholder="t('optionalSku')"
                />
              </label>

              <label class="product-form-field">
                <span>{{ t('brand') }}</span>
                <input
                  v-model="productForm.brand"
                  maxlength="160"
                  :placeholder="t('optionalBrand')"
                />
              </label>

              <!-- Reusable autocomplete for source merchants -->
              <label class="product-form-field product-form-wide">
                <span>Source merchant / supplier</span>
                  <LazyCommonEntityAutocomplete
                    v-model="productForm.merchant"
                    v-model:selected-id="selectedSourceMerchantId"
                    :items="sourceMerchantOptions"
                    :disabled="!canStock"
                    :allow-create="canStock"
                    :create-option="canStock ? persistSourceMerchant : undefined"
                    placeholder="Search merchants or enter a new supplier..."
                    :maxlength="160"
                  />
                <small>
                  Select an existing supplier or create a new one by entering its name.
                </small>
              </label>

              <label
                v-if="editorMode === 'create' || canStock"
                class="product-form-field"
              >
                <span>{{ t('priceEGP') }} *</span>
                <input
                  v-model="productForm.price"
                  type="number"
                  min="0"
                  step="0.01"
                  required
                  placeholder="0.00"
                />
              </label>

              <label
                v-if="editorMode === 'create' || canStock"
                class="product-form-field"
              >
                <span>{{ t('batchCurrency') }} *</span>
                <input
                  v-model="productForm.currency"
                  minlength="3"
                  maxlength="3"
                  pattern="[A-Za-z]{3}"
                  required
                  placeholder="EGP"
                />
              </label>

              <label
                v-if="editorMode === 'edit' && canStock"
                class="product-form-field"
              >
                <span>{{ t('productColor') }}</span>
                <input
                  v-model="productForm.colorName"
                  maxlength="80"
                  :placeholder="t('colorNamePlaceholder')"
                />
              </label>

              <label
                v-if="editorMode === 'edit' && canStock"
                class="product-form-field"
              >
                <span>{{ t('colorSwatch') }}</span>
                <div class="color-picker-wrap">
                  <input
                    v-model="productForm.colorHex"
                    type="color"
                    aria-label="Product color"
                  />
                  <code>{{ productForm.colorHex.toUpperCase() }}</code>
                </div>
              </label>


              <p
                v-if="editorMode === 'edit' && !canStock"
                class="product-form-wide form-hint"
              >
                {{ t('stockSeparateWorkflow') }}
              </p>

              <label class="product-form-field product-form-wide">
                <span>{{ t('descriptionOptional') }}</span>
                <textarea
                  v-model="productForm.description"
                  rows="4"
                  :placeholder="t('descriptionOptional')"
                />
              </label>

              <label class="product-form-field product-form-wide">
                <span>{{ t('originalPhotoOptionalLabel') }}</span>
                <input
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  @change="onPhotoSelected"
                />
                <small>{{ t('acceptedImageFormats') }}</small>
              </label>

                            <!-- Product Batches editor: collapsible -->
              <section
                v-if="editorMode === 'create' || canStock"
                class="product-batch-editor product-form-wide"
              >
                <header class="product-batch-editor-header">
                  <button
                    type="button"
                    class="batch-editor-collapse"
                    :aria-expanded="productBatchEditorExpanded"
                    aria-controls="product-batch-editor-content"
                    @click="
                      productBatchEditorExpanded = !productBatchEditorExpanded
                    "
                  >
                    <span>
                      <strong>{{ t('productBatches') }}</strong>
                      <small>{{ editorMode === 'create' ? t('createProductBatchesHint') : t('batchEditInEditorHint') }}</small>
                    </span>

                    <ChevronDown
                      :class="{
                        'collapse-chevron-open': productBatchEditorExpanded
                      }"
                      :size="17"
                    />
                  </button>

                  <button
                    type="button"
                    class="add-batch-row-button"
                    @click="addProductBatch"
                  >
                    <Plus :size="15" />
                    {{ t('addBatch') }}
                  </button>
                </header>

                <div
                  v-if="productBatchEditorExpanded"
                  id="product-batch-editor-content"
                >
                  <article
                    v-for="(batch, index) in batchDrafts"
                    :key="batch.key"
                    class="product-batch-draft"
                  >
                    <header>
                      <strong>
                        {{ t('batchNumber') }} {{ index + 1 }}
                        <span
                          v-if="editorMode === 'edit'"
                          :class="['batch-state-badge', { 'is-new': !batch.id }]"
                        >{{ batch.id ? t('existingBatch') : t('newBatch') }}</span>
                      </strong>

                      <button
                        v-if="!batch.id && (editorMode === 'edit' || batchDrafts.length > 1)"
                        type="button"
                        :aria-label="`${t('removeBatch')} ${index + 1}`"
                        @click="removeProductBatch(index)"
                      >
                        <Trash2 :size="14" />
                      </button>
                    </header>

                    <div class="product-form-grid">
                      <label class="product-form-field">
                        <span>{{ batch.id ? t('batchQuantity') : t('initialQuantity') }} *</span>
                        <input
                          v-model="batch.quantity"
                          type="number"
                          :min="batch.allocated || 0"
                          step="1"
                          required
                          placeholder="0"
                        />
                        <small v-if="batch.allocated">
                          {{ batch.allocated }} {{ t('heldByMerchants') }}
                        </small>
                      </label>

                      <label class="product-form-field">
                        <span>{{ t('productColor') }} *</span>
                        <input
                          v-model="batch.colorName"
                          required
                          maxlength="80"
                          :placeholder="t('colorNamePlaceholder')"
                        />
                      </label>

                      <label class="product-form-field">
                        <span>{{ t('colorSwatch') }}</span>
                        <div class="color-picker-wrap">
                          <input
                            v-model="batch.colorHex"
                            type="color"
                            :aria-label="`${t('colorSwatch')} ${index + 1}`"
                          />
                          <code>{{ batch.colorHex.toUpperCase() }}</code>
                        </div>
                      </label>

                      <label class="product-form-field">
                        <span>{{ batch.id ? t('batchPrice') : t('batchPriceOptional') }}</span>
                        <input
                          v-model="batch.price"
                          type="number"
                          min="0"
                          step="0.01"
                          :placeholder="batch.id ? '0.00' : t('batchPriceAutoFromMain')"
                          @input="markBatchPriceManual(index)"
                        />
                      </label>

                      <label class="product-form-field product-form-wide">
                        <span>{{ t('batchDescriptionOptional') }}</span>
                        <textarea
                          v-model="batch.description"
                          rows="2"
                          maxlength="5000"
                          :placeholder="t('batchDescriptionOptional')"
                        />
                      </label>

                      <label class="product-form-field product-form-wide">
                        <span>{{ t('batchPhotoOptional') }}</span>
                        <span v-if="batch.photoUrl && !batch.photo" class="batch-current-photo">
                          <img :src="api.apiUrl(batch.photoUrl)" :alt="t('currentPhoto')" />
                          <small>{{ t('currentPhoto') }}</small>
                        </span>
                        <input
                          type="file"
                          accept="image/jpeg,image/png,image/webp"
                          @change="onBatchPhotoSelected(index, $event)"
                        />
                        <small>
                          {{ batch.photo?.name || t('acceptedImageFormats') }}
                        </small>
                      </label>
                    </div>
                  </article>
                </div>
              </section>

<!--              <p-->
<!--                v-if="editorMode === 'create'"-->
<!--                class="product-form-wide form-hint"-->
<!--              >-->
<!--                {{ t('merchantSelectedWhenStocking') }}-->
<!--              </p>-->

            </div>

            <p v-if="editorError" class="product-form-error" role="alert">
              {{ editorError }}
            </p>

            <p v-if="editorNotice" class="product-form-notice" role="status">
              {{ editorNotice }}
            </p>

            <footer>
              <span>{{ t('priceQuantityRequiredHint') }}</span>

              <div>
                <button
                  type="button"
                  class="editor-cancel"
                  @click="editorOpen = false"
                >
                  {{ t('cancel') }}
                </button>

                <button
                  type="submit"
                  class="editor-save"
                  :disabled="editorBusy"
                >
                  {{ editorBusy ? t('loading') : t('save') }}
                </button>
              </div>
            </footer>
          </form>
        </section>
      </div>
    </template>
  </AdminShell>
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

.product-restock-button {
  border: 1px solid var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent-text);
}

.restock-notice {
  margin: 0 0 12px;
  padding: 9px 12px;
  border-radius: 10px;
  background: var(--success-soft);
  color: var(--success);
  font-size: 13px;
}

.product-overview-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: linear-gradient(105deg, var(--accent-soft), var(--panel) 55%, var(--panel-2));
  border: 1px solid var(--accent-border);
  border-radius: 14px;
  padding: 14px 17px;
  margin-bottom: 17px;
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
  box-shadow: 0 6px 22px #172b4b06;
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
  padding-right: 14px;
  cursor: pointer;
}

.stock-filter svg {
  position: absolute;
  right: 8px;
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
  margin-left: auto;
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
    minmax(200px, 2.1fr)
    minmax(85px, .78fr)
    minmax(75px, .62fr)
    minmax(125px, 1.05fr)
    minmax(105px, .9fr)
    minmax(65px, .55fr)
    34px;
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
  text-align: left;
  color: var(--text);
  background: none;
  border: 0;
  padding: 0;
  cursor: pointer;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
}

.product-name-button:hover {
  color: var(--accent-text);
}

.product-sku {
  font-size: 13px;
  color: var(--muted);
}

.product-color-label {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--muted);
  font-size: 12.5px;
}

.product-color-label i {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  border: 1px solid color-mix(in srgb, var(--muted-2) 13%, transparent);
}

.product-id {
  font-size: 12.5px;
  color: var(--muted-2);
}

.product-price-cell,
.product-quantity-cell,
.product-images-cell,
.product-value-cell {
  display: grid;
  gap: 4px;
}

.product-price-cell strong,
.product-quantity-cell strong,
.product-avg-price-cell strong
.product-value-cell strong {
  font-size: 14px;
  color: var(--text);
}

.product-price-cell small,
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

.stock-pill.in_stock,
.detail-stock.in_stock {
  background: var(--panel-3);
  color: var(--success);
}

.stock-pill.sold_out,
.detail-stock.sold_out {
  background: var(--danger-soft);
  color: var(--danger);
}

.catalog-status {
  font-size: 12.5px;
  color: var(--muted-2);
  text-transform: capitalize;
  padding-left: 3px;
}

.image-count {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--muted);
  font-size: 14px;
  font-weight: 750;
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

.detail-stock {
  font-size: 12.5px;
  font-weight: 750;
  padding: 6px 9px;
  border-radius: 999px;
  white-space: nowrap;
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
  border-left: 1px solid var(--line);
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
  color: var(--muted);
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
  color: var(--muted);
}

.bilingual-description-en {
  background: var(--panel);
}

.detail-media-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.5fr);
  gap: 15px;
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
  margin-left: auto;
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
  margin-left: auto;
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

.add-product-button,
.product-edit-button,
.product-restock-button,
.product-delete-button {
  height: 34px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  border: 1px solid var(--accent-border);
  background: var(--panel-2);
  color: var(--accent-text);
  padding: 0 11px;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 800;
  cursor: pointer;
}

.add-product-button:hover,
.product-edit-button:hover {
  background: var(--accent-soft);
}

.product-delete-button {
  border-color: color-mix(in srgb, var(--danger) 30%, var(--panel));
  background: var(--panel-2);
  color: var(--danger);
}

.product-delete-button:hover {
  background: var(--danger-soft);
}

.detail-heading-actions {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}

.product-modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 100;
  background: color-mix(in srgb, var(--ink) 66%, transparent);
  backdrop-filter: blur(4px);
  display: grid;
  place-items: center;
  padding: 18px;
}

.product-editor-modal {
  width: min(650px, 100%);
  max-height: min(92vh, 850px);
  overflow: auto;
  background: var(--panel);
  border-radius: 17px;
  box-shadow: 0 25px 90px #08132655;
}

.product-editor-modal > header {
  padding: 20px 22px 16px;
  border-bottom: 1px solid var(--line);
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
}

.product-editor-modal > header p {
  font-size: 12.5px;
  letter-spacing: 1.3px;
  font-weight: 850;
  color: var(--muted-2);
  margin: 0 0 6px;
}

.product-editor-modal > header h2 {
  font-size: 22px;
  letter-spacing: -.4px;
  color: var(--text);
  margin: 0;
}

.product-editor-modal > header button {
  height: 30px;
  width: 30px;
  border: 0;
  border-radius: 8px;
  background: var(--panel-2);
  color: var(--muted);
  display: grid;
  place-items: center;
  cursor: pointer;
}

.product-editor-modal form {
  padding: 18px 22px 20px;
}

.product-form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.product-form-wide {
  grid-column: 1 / -1;
}

.product-form-field {
  display: grid;
  gap: 7px;
  color: var(--muted);
  font-size: 13px;
  font-weight: 750;
}

.product-form-field input,
.product-form-field textarea {
  width: 100%;
  min-width: 0;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: var(--panel);
  color: var(--text);
  padding: 10px 11px;
  font: inherit;
  font-size: 14px;
  outline: 0;
}

.product-form-field input:focus,
.product-form-field textarea:focus {
  border-color: var(--accent-border);
  background: var(--panel);
  box-shadow: 0 0 0 3px color-mix(in srgb, color-mix(in srgb, var(--accent) 100%, transparent) 8%, transparent);
}

.product-form-field input[type='file'] {
  padding: 8px;
  background: var(--panel);
}

.product-form-field small {
  font-size: 12.5px;
  color: var(--muted-2);
  font-weight: 600;
}

.product-editor-modal form > footer {
  margin-top: 19px;
  padding-top: 15px;
  border-top: 1px solid var(--line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
}

.product-editor-modal form > footer > span {
  max-width: 260px;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--muted-2);
}

.product-editor-modal form > footer > div {
  display: flex;
  gap: 8px;
}

.editor-cancel,
.editor-save {
  height: 36px;
  padding: 0 13px;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 800;
  cursor: pointer;
}

.editor-cancel {
  border: 1px solid var(--line);
  background: var(--panel);
  color: var(--muted);
}

.editor-save {
  border: 1px solid var(--accent);
  background: color-mix(in srgb, var(--accent) 55%, var(--panel));
  color: var(--accent-contrast);
}

.editor-save:disabled {
  opacity: .55;
  cursor: wait;
}

.product-form-error,
.product-form-notice {
  margin: 14px 0 0;
  padding: 10px 12px;
  border-radius: 8px;
  font-size: 13px;
}

.product-form-error {
  color: var(--danger);
  background: var(--panel-2);
}

.product-form-notice {
  color: var(--warning);
  background: var(--warning-soft);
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
}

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
  margin-left: auto;
  color: var(--muted);
  font-size: 13px;
  font-weight: 800;
}

.batch-edit-button {
  border: 1px solid var(--accent-border);
  background: var(--panel-2);
  color: var(--accent-text);
  border-radius: 7px;
  padding: 5px 8px;
  font-size: 12.5px;
  font-weight: 800;
  cursor: pointer;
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

.product-batch-editor {
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--panel);
  padding: 13px;
}

.product-batch-editor-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}

.product-batch-editor-header strong {
  font-size: 15px;
  color: var(--text);
}

.product-batch-editor-header small {
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--muted);
}

.add-batch-row-button {
  height: 32px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 0 10px;
  border: 1px solid var(--accent-border);
  border-radius: 8px;
  background: var(--accent-soft);
  color: var(--accent-text);
  font-size: 13px;
  font-weight: 800;
  white-space: nowrap;
  cursor: pointer;
}

.add-batch-row-button:hover {
  background: var(--accent-soft);
}

.product-batch-draft {
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--panel);
}

.product-batch-draft + .product-batch-draft {
  margin-top: 10px;
}

.product-batch-draft > header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 11px;
}

.product-batch-draft > header strong {
  font-size: 13px;
  color: var(--text);
}

.product-batch-draft > header button {
  height: 27px;
  width: 27px;
  display: grid;
  place-items: center;
  border: 1px solid color-mix(in srgb, var(--danger) 30%, var(--panel));
  border-radius: 7px;
  background: var(--panel-2);
  color: var(--danger);
  cursor: pointer;
}

.product-batch-draft .product-form-grid {
  gap: 11px;
}

.batch-state-badge {
  margin-inline-start: 8px;
  padding: 2px 8px;
  border-radius: 99px;
  border: 1px solid var(--line);
  background: var(--panel-2);
  color: var(--muted);
  font-size: 11px;
  font-weight: 650;
}

.batch-state-badge.is-new {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent-text);
}

.batch-current-photo {
  display: flex;
  align-items: center;
  gap: 10px;
}

.batch-current-photo img {
  width: 54px;
  height: 54px;
  object-fit: cover;
  border-radius: 8px;
  border: 1px solid var(--line);
}

.product-batch-description {
  margin: 8px 0;
  padding: 8px 10px;
  border-radius: 7px;
  background: var(--panel-2);
  color: var(--muted);
  font-size: 13px;
  line-height: 1.55;
  white-space: pre-wrap;
}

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

.merchant-inventory-panel {
  padding: 14px;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 11px;
  margin: 0 0 15px;
}

.merchant-inventory-panel > header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.merchant-inventory-panel > header > div {
  display: grid;
  gap: 4px;
}

.merchant-inventory-panel > header strong {
  font-size: 14px;
  color: var(--text);
}

.merchant-inventory-panel > header small {
  font-size: 12.5px;
  color: var(--muted);
}

.merchant-inventory-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}

.merchant-balance-row {
  display: flex;
  align-items: center;
  gap: 7px;
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 13px;
  color: var(--muted);
}

.merchant-balance-row strong {
  color: var(--text);
}

.merchant-balance-row small {
  color: var(--muted-2);
}

.inventory-empty,
.inventory-loading {
  font-size: 13px;
  color: var(--muted);
  margin: 12px 0 0;
}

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

.color-picker-wrap {
  display: flex;
  align-items: center;
  gap: 10px;
}

.color-picker-wrap input[type='color'] {
  width: 48px;
  height: 38px;
  border: 1px solid var(--line);
  background: var(--panel);
  border-radius: 8px;
  padding: 3px;
}

.color-picker-wrap code {
  color: var(--muted);
}

.product-form-field select {
  width: 100%;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: var(--panel);
  color: var(--text);
  padding: 10px 11px;
  font: inherit;
  font-size: 14px;
}

.form-hint {
  font-size: 13px;
  color: var(--muted);
  padding: 10px;
  background: var(--panel-2);
  border-radius: 8px;
}

.stock-product-summary {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 15px 22px;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--panel);
}

.stock-product-summary > div {
  display: grid;
  gap: 4px;
}

.stock-product-summary strong {
  font-size: 15px;
  color: var(--text);
}

.stock-product-summary small {
  font-size: 13px;
  color: var(--muted);
}

/* Collapsible section headers */

.product-batches-collapse,
.batch-editor-collapse {
  display: flex;
  flex: 1;
  min-width: 0;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 0;
  border: 0;
  background: transparent;
  text-align: left;
  cursor: pointer;
}

.product-batches-collapse > span,
.batch-editor-collapse > span {
  display: grid;
  gap: 4px;
}

.product-batches-collapse > svg,
.batch-editor-collapse > svg {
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
      minmax(190px, 2fr)
      minmax(85px, .8fr)
      minmax(75px, .7fr)
      minmax(115px, 1fr)
      minmax(98px, .9fr)
      35px;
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

  .product-price-cell,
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
    border-left: 0;
    border-top: 1px solid var(--line);
  }

  .detail-meta-grid > div:nth-child(4) {
    border-top: 1px solid var(--line);
  }

  .detail-media-grid {
    grid-template-columns: 1fr;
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
    margin-left: 0;
  }

  .product-batches-panel > header {
    align-items: flex-start;
  }

  .product-batches-collapse,
  .batch-editor-collapse {
    align-items: flex-start;
  }

  .product-batch-editor-header {
    align-items: flex-start;
  }
}

@media (max-width: 600px) {
  .product-editor-modal form {
    padding: 15px;
  }

  .product-editor-modal > header {
    padding: 17px 15px;
  }

  .product-form-grid {
    grid-template-columns: 1fr;
  }

  .product-form-wide {
    grid-column: auto;
  }

  .product-editor-modal form > footer {
    align-items: flex-start;
    flex-direction: column;
  }

  .product-editor-modal form > footer > div {
    width: 100%;
  }

  .product-editor-modal form > footer > div button {
    flex: 1;
  }

  .detail-heading {
    align-items: flex-start;
    flex-direction: column;
  }

  .detail-heading-actions {
    width: 100%;
  }
}

@media (max-width: 520px) {
  .product-batch-editor-header {
    align-items: flex-start;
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
</style>