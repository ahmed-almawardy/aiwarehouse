#!/usr/bin/env bun
/** Regression checks for Nuxt type auto-imports and API/logout behavior. */
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const projectRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const read = relative => fs.readFileSync(path.join(projectRoot, relative), 'utf8')

const exportedAdminUserDefinitions = []
function walk(directory) {
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const absolute = path.join(directory, entry.name)
    if (entry.isDirectory()) walk(absolute)
    else if (/\.(?:ts|vue)$/.test(entry.name)) {
      const source = fs.readFileSync(absolute, 'utf8')
      if (/export\s+(?:interface|type)\s+AdminUser\b/.test(source)) {
        exportedAdminUserDefinitions.push(path.relative(projectRoot, absolute))
      }
    }
  }
}
walk(path.join(projectRoot, 'app'))
assert.deepEqual(exportedAdminUserDefinitions, ['app/types/catalog.ts'], 'AdminUser must have one canonical exported definition')

const adminApi = read('app/composables/useAdminApi.ts')
assert.match(adminApi, /import type \{ AdminUser \} from '\.\.\/types\/catalog'/)
assert.doesNotMatch(adminApi, /export\s+(?:interface|type)\s+AdminUser\b/)

const reviewModal = read('app/components/UserRegistrationReviewModal.vue')
assert.match(reviewModal, /import type \{ AdminUser \} from '\.\.\/types\/catalog'/)

const chatApi = read('app/composables/useChatApi.ts')
assert.match(chatApi, /Cannot reach the AI Warehouse API at/)
assert.match(chatApi, /async function logout\(\): Promise<boolean>/)

const adminShell = read('app/components/AdminShell.vue')
assert.match(adminShell, /query: \{ logout_pending: '1' \}/)

const workspace = read('app/pages/assistant.vue') // the assistant workspace moved from / to /assistant
assert.match(workspace, /query: \{ logout_pending: '1' \}/)

const login = read('app/pages/login.vue')
assert.match(login, /route\.query\.logout_pending !== '1'/)
assert.match(login, /api\/v1\/auth\/logout/)
assert.match(login, /route\.query\.logout_pending === '1'/)

const nuxt = read('nuxt.config.ts')
assert.match(nuxt, /http:\/\/localhost:8000/)

const internalChat = read('app/components/InternalChatPanel.vue')
assert.match(internalChat, /const name = value\.split\('@'\)\[0\] \?\? value/, 'initials must handle split results that may be undefined')
assert.match(internalChat, /function unreadCount\(roomId: string\): number \{\s*return unreadByRoom\.value\[roomId\] \?\? 0\s*\}/, 'unread room counts must index the value inside the Vue ref')
assert.doesNotMatch(internalChat, /return unreadByRoom\[roomId\]/, 'do not index the Ref wrapper directly')

const adminNotifications = read('app/composables/useAdminNotifications.ts')
assert.match(adminNotifications, /async function command<T>\(type: string, payload: Record<string, unknown> = \{\}, timeoutMs = 120_000\)/, 'WebSocket RPC timeout must be forwarded')
assert.match(adminNotifications, /ensureConnection\(\)\.request<T>\(type, payload, timeoutMs\)/, 'WebSocket RPC must honor caller timeout')
assert.match(internalChat, /const firstRoom = general \?\? rooms\.value\[0\][\s\S]*?if \(firstRoom\) activeRoomId\.value = firstRoom\.id/, 'room selection must handle an empty room list')
assert.match(internalChat, /const firstMessage = messages\.value\[0\][\s\S]*?if \(!firstMessage\) return[\s\S]*?const firstMessageId = firstMessage\.id/, 'pagination must guard an empty message list')

// Products is view-only for every role; adding and managing products lives on /admin/addInventory.
const productsPage = read('app/pages/admin/products.vue')
assert.match(productsPage, /<ProductCatalogList /, 'the products page renders the shared read-only catalogue')
assert.doesNotMatch(productsPage, /add-product-button|ProductInventoryModal|api\.(create|update|delete|stock|copy)/, 'the products page must not add or edit anything')
const catalogList = read('app/components/ProductCatalogList.vue')
assert.doesNotMatch(catalogList, /api\.(create|update|delete|stock|copy|upload|withdraw)\w*\(/, 'the shared catalogue list never writes')

const addInventory = read('app/pages/admin/addInventory.vue')
assert.match(addInventory, /v-if="canManage" type="button" class="add-product-button"/, 'adding products is Admin/Dev only')
assert.match(addInventory, /canManageInventory\(currentUser\.role\.value\)/, 'role rules come from utils/access.ts, the role from the shared useState user')
const access = read('app/utils/access.ts')
assert.match(access, /export const canManageInventory = \(role\?: string \| null\) => \['admin', 'dev'\]\.includes/)

// Add/Edit product: rules are pure functions (utils/inventoryDraft.ts) behind a Pinia store (stores/productDraft.ts).
const inventoryModal = read('app/components/ProductInventoryModal.vue')
const draftStore = read('app/stores/productDraft.ts')
assert.match(read('nuxt.config.ts'), /modules: \[[^\]]*'@pinia\/nuxt'/, 'Pinia is registered as a Nuxt module')
assert.match(draftStore, /defineStore\('productDraft'/)
assert.match(draftStore, /const draft = reactive<Draft>\(initialDraft\(null\)\)/, 'the draft is reactive state in the store')
assert.match(draftStore, /variant\.colorName = arabicColorName\(hex\)/, 'the picked colour is saved with its Arabic name')
assert.match(draftStore, /api\.createInventoryProduct\(createPayload\(draft\), draft\.product\.photo!, draft\.variants\.map\(v => v\.photo!\)\)/, 'variant photos are sent in variant order')
assert.match(draftStore, /problem\.code === 'duplicate_product'/, 'a product added twice is reported as such')
assert.match(inventoryModal, /useProductDraftStore\(\)/)
assert.doesNotMatch(inventoryModal, /\{\{ store\.ui\.(skuErrors|photoErrors)[^}]*\|\|/, 'store error keys are translated before they are shown')
assert.match(inventoryModal, /useAutosave\(store\.draftKey, \(\) => store\.draft,/, 'the add-product form is auto-saved')
// Save: checks run in the browser first (wrong field red + focused, message under it); a valid draft closes the dialog at
// once and is saved in the background; a failed save reopens the dialog with the data and the server's errors.
assert.match(inventoryModal, /if \(!store\.validate\(\)\) \{ void nudge\(\); return focusFirstInvalid\(\) \}\s*\n\s*const job = store\.detach\(\)\s*\n\s*await autosave\.clear\(\)[^\n]*\n\s*emit\('submitted', job\)/)
assert.match(inventoryModal, /querySelector<HTMLElement>\('\[aria-invalid="true"\], \[data-invalid="true"\]'\)/, 'the first wrong field gets the focus')
assert.match(inventoryModal, /const resumed = store\.takeResumed\(\)\s*\nif \(!resumed\) store\.start/, 'a reopened dialog keeps the failed draft')
assert.match(inventoryModal, /:aria-disabled="Boolean\(store\.addVariantBlocker\)"/, 'Add variant is locked while the product is incomplete')
for (const field of ["'product', 'name'", "'product', 'brand'", "'product', 'description'", "variant.key, 'price'", "variant.key, 'quantity'", "variant.key, 'color'", "variant.key, 'description'"]) {
  assert.ok(inventoryModal.includes(`:aria-invalid="!!fieldError(${field})"`), `${field}: marked invalid`)
}
const pageSource = read('app/pages/admin/addInventory.vue')
assert.match(pageSource, /closePanel\(\)\s*\n\s*inventory\.track\(job\)\s*\n\s*try \{\s*\n\s*const \{ product, created \} = await productDraft\.runSave\(job\)/, 'the dialog closes before the save')
assert.match(pageSource, /inventory\.fail\(job, cause\)/)
assert.match(read('app/stores/inventory.ts'), /useProductDraftStore\(\)\.resume\(next\.job, next\.cause\)/)
// Motion: a withdrawn stock row leaves through a TransitionGroup; pages slide the way the pager went.
for (const page of ['stock-in', 'stock-out']) {
  assert.match(read(`app/pages/admin/${page}.vue`), /<TransitionGroup :key="rowsOf\(batch\)!\.page" tag="ol" name="stock-row"/)
}
assert.match(read('app/assets/css/premium.css'), /\.stock-row-leave-active \{ position: absolute;/)
assert.match(read('app/composables/useCurrentUser.ts'), /useState<AdminCurrentUser \| null>\('aiwarehouse:current-user'/, 'the signed-in user is shared through useState')

const draftLogic = await import('../app/utils/inventoryDraft.ts')
const fresh = draftLogic.initialDraft(null)
assert.deepEqual(draftLogic.productErrors(fresh.product), { name: 'invRequired', brand: 'invRequired', description: 'invRequired', photo: 'invRequired' })
const variant = draftLogic.newVariant(1)
assert.deepEqual(Object.keys(draftLogic.variantErrors(variant)).sort(), ['color', 'description', 'photo', 'price', 'quantity', 'skus'])
Object.assign(variant, {
  price: '1499.5', quantity: '3', colorHex: '#000000', colorName: 'أسود', description: '128 GB', photoUrl: '/media/x.jpg',
  skus: [{ key: 2, sku: 'S26-BLK', merchantId: 'm1', merchantName: 'Noon' }], pending: null,
})
assert.deepEqual(draftLogic.variantErrors(variant), {})
assert.equal(draftLogic.variantErrors({ ...variant, price: '12.345' }).price, 'invPriceInvalid')
assert.equal(draftLogic.variantErrors({ ...variant, quantity: '1', allocated: 2 }).quantity, 'invQuantityAllocated')
assert.equal(draftLogic.variantErrors({ ...variant, pending: { sku: 'typed', merchantText: '', merchantId: null } }).skus, 'invSkuPending')
fresh.variants.push(variant)
assert.equal(draftLogic.skuProblem(fresh, { sku: ' s26-blk ', merchantText: 'Noon', merchantId: 'm1' }, true), 'invSkuDuplicate', 'SKUs are unique in the draft, case-insensitively')
assert.equal(draftLogic.skuProblem(fresh, { sku: 'NEW-1', merchantText: 'No', merchantId: null }, false), 'invMerchantRequired')
assert.equal(draftLogic.skuProblem(fresh, { sku: 'NEW  1', merchantText: 'Noon', merchantId: 'm1' }, true), '')
assert.deepEqual(draftLogic.createPayload({ ...fresh, product: { ...fresh.product, name: ' Galaxy ', brand: 'Samsung', description: 'Phone' } }), {
  name: 'Galaxy', brand: 'Samsung', description: 'Phone',
  variants: [{ price: '1499.50', quantity: 3, color_name: 'أسود', color_hex: '#000000', currency: 'EGP', description: '128 GB', merchant_skus: [{ merchant_id: 'm1', sku: 'S26-BLK' }] }],
})
variant.original = draftLogic.variantValues(variant)
assert.deepEqual(draftLogic.variantChanges(variant), {}, 'an untouched variant sends nothing')
variant.quantity = '5'
assert.deepEqual(draftLogic.variantChanges(variant), { quantity: 5 })
assert.equal(draftLogic.isDraft({ nope: true }), false)

// A save job is a copy: typing after submit does not change what is sent.
const sent = draftLogic.cloneDraft(fresh)
fresh.variants[0].skus[0].sku = 'CHANGED'
assert.equal(sent.variants[0].skus[0].sku, 'S26-BLK')
fresh.variants[0].skus[0].sku = 'S26-BLK'
// Server errors go under the input they are about; the rest is shown as text at the bottom.
const placed = (problem, step = null) => draftLogic.placeServerErrors(fresh, problem, step)
const taken = placed({ message: 'SKU already assigned to another variant: S26-BLK.', code: 'invalid_field', detail: { field: 'skus', reason: 'sku_taken', values: ['s26-blk'] } })
assert.deepEqual(taken.placed.map(e => [e.scope, e.field, e.key]), [[1, 'skus', 'invSkuTaken']], 'a taken SKU marks the variant holding it (translated)')
assert.deepEqual(placed({ message: 'x', issues: [{ loc: ['variants', 0, 'price'], msg: 'bad price' }, { loc: ['name'], msg: 'too long' }] }).placed
  .map(e => [e.scope, e.field, e.text]), [[1, 'price', 'bad price'], ['product', 'name', 'too long']])
assert.deepEqual(placed({ message: 'x', issues: [{ loc: ['body', 'quantity'], msg: 'low' }] }, 1).placed.map(e => [e.scope, e.field]), [[1, 'quantity']],
  'edit mode: a body error belongs to the variant being saved')
assert.deepEqual(placed({ message: 'Failed to fetch' }), { placed: [], banner: ['Failed to fetch'] })
assert.equal(draftLogic.fieldValue(fresh, 1, 'price'), '1499.5')
assert.notEqual(draftLogic.fieldValue(fresh, 1, 'skus'), draftLogic.fieldValue({ ...fresh, variants: [{ ...variant, skus: [] }] }, 1, 'skus'))
assert.equal(draftLogic.photoProblem({ type: 'image/gif', size: 1 }), 'invPhotoType')

// A merchant missing from the variant SKU picker can be created there; the picker's texts are translated.
assert.match(read('app/components/ProductInventoryModal.vue'), /allow-create\s+:create-option="createMerchant"/)
assert.match(read('app/stores/merchants.ts'), /async function create\(name: string\)/)
assert.doesNotMatch(read('app/components/common/EntityAutocomplete.vue'), /No matching items found|Not found, Create/, 'picker texts go through t()')
// Dashboard: one filter above every statistic drives all of them; default = previous month → today.
const dashboardPage = read('app/pages/admin/dashboard.vue')
assert.ok(dashboardPage.indexOf('class="dashboard-filter"') < dashboardPage.indexOf("t('productOverview')"), 'the filter comes first')
assert.match(dashboardPage, /api\.getDashboardSummary\(/)
assert.match(dashboardPage, /analyticsStartDate\.value = monthBefore\(initialAnalyticsEnd\)/)
assert.doesNotMatch(dashboardPage, /new_last_30_days|getDashboardSnapshot\(\)/, 'no unfiltered statistic left')
// Top bar: one row at every width.
assert.match(read('app/components/AdminShell.vue'), /\.admin-topbar-actions \.app-preferences-control\{flex-wrap:nowrap\}/)
// Product and variant photos open in the lightbox (one viewer in app.vue, v-lightbox on each photo).
assert.match(read('app/app.vue'), /<ImageLightbox \/>/)
for (const file of ['app/components/ProductCatalogList.vue', 'app/components/ProductInventoryModal.vue', 'app/pages/admin/stock-in.vue',
  'app/pages/admin/stock-out.vue', 'app/pages/admin/receivedFromMerchants.vue', 'app/pages/admin/withdrawals.vue']) {
  assert.match(read(file), /<img[^>]*v-lightbox/, `${file}: photos open in the lightbox`)
}
// Received from merchants: the stock-in ledger, Withdrawals layout (shared ledger stylesheet).
const receivedPage = read('app/pages/admin/receivedFromMerchants.vue')
assert.match(receivedPage, /api\.getReceipts\(/)
assert.match(receivedPage, /receipt_type/, 'each row says whether it is opening stock, a stock-in or a correction')
// Stock In: Stock Out's layout (shared stylesheet); variants are read-only, Add stock opens a form whose colour is
// fixed, price and quantity default to the variant's, and the merchant is one of the variant's SKU merchants.
const stockInPage = read('app/pages/admin/stock-in.vue')
assert.match(stockInPage, /api\.stockInVariant\(/)
assert.match(stockInPage, /quantity: String\(batch\.quantity \|\| ''\), price: batch\.price/)
assert.match(stockInPage, /batch\.merchant_skus/)
assert.doesNotMatch(stockInPage, /color_hex"? *v-model|v-model="form\.color/, 'the colour cannot be changed on a stock-in')
assert.doesNotMatch(stockInPage, /updateProductProp|createProductProp/, 'Stock In never edits or creates variants')
for (const page of ['stock-in', 'stock-out']) {
  assert.match(read(`app/pages/admin/${page}.vue`), /<style scoped src="\.\.\/\.\.\/assets\/css\/stock-browser\.css"><\/style>/)
}
assert.match(read('app/components/AdminShell.vue'), /link\('stock-in', '\/admin\/stock-in'/)
assert.match(receivedPage, /aiwarehouse:products-changed/, 'edits made elsewhere refresh the page')
assert.match(receivedPage, /<style scoped src="\.\.\/\.\.\/assets\/css\/ledger\.css"><\/style>/)
assert.match(read('app/pages/admin/withdrawals.vue'), /<style scoped src="\.\.\/\.\.\/assets\/css\/ledger\.css"><\/style>/)
assert.match(read('app/components/AdminShell.vue'), /link\('received', '\/admin\/receivedFromMerchants'/)
const adminApiComposable = read('app/composables/useAdminApi.ts')
assert.match(adminApiComposable, /form\.append\('variant_photos', photo\)/, 'variant photos are posted as repeated variant_photos parts')
assert.match(adminApiComposable, /'\/api\/v1\/products\/inventory', \{ method: 'POST', body: form \}/)
assert.match(adminApiComposable, /uploadProductBatchImage\(productId: string, batchId: string, file: File\)/, 'batch photo upload API helper is required')
assert.doesNotMatch(adminApiComposable, /console\.log/, 'no debug logging in the API client')

const { arabicColorName } = await import('../app/utils/arabicColors.ts')
assert.equal(arabicColorName('#000000'), 'أسود')
assert.equal(arabicColorName('#FFFFFF'), 'أبيض')
assert.equal(arabicColorName('#FF0000'), 'أحمر')
assert.equal(arabicColorName('#1A237E'), 'كحلي')
assert.equal(arabicColorName('not a colour'), '')

const { toStorable } = await import('../app/utils/draftStore.ts')
const photo = new File(['x'], 'x.jpg', { type: 'image/jpeg' })
const stored = toStorable({ a: 1, nested: [{ photo, skip: () => 1 }], when: new Date(0) })
assert.equal(stored.nested[0].photo, photo, 'drafts keep File objects (photos survive a refresh)')
assert.equal('skip' in stored.nested[0], false, 'functions are not stored')
assert.ok(stored.when instanceof Date)
const autosaveSource = read('app/composables/useAutosave.ts')
assert.match(autosaveSource, /deleteDraftsWithPrefix\(`\$\{PREFIX\}\$\{userId\}:`\)/, 'sign-out removes every draft of the user')
assert.doesNotMatch(read('app/components/CallRoomsPanel.vue'), /useAutosave\([^)]*password/, 'passwords are never auto-saved')

console.log('Frontend regression checks passed: type exports, API/logout behavior, internal-chat guards, read-only products, Add inventory rules (Pinia + pure logic), colour names and auto-save.')
