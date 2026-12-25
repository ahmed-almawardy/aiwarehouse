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
assert.match(chatApi, /throw new Error\(friendlyError\(undefined, `Cannot reach \$\{url\}/, 'no connection: a plain message; the address goes to the console')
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

// Products is a view-only list: adding and editing products lives on /admin/productInventory. The one write here is Delete
// (Admin/Dev, once variants are ticked, after a confirmation): the API has no variant delete, so it removes whole products.
const productsPage = read('app/pages/admin/products.vue')
assert.match(productsPage, /api\.getVariants\(/, 'the products page lists variants, one row each')
assert.match(productsPage, /grouped: true, limit: pageSize/, 'a page holds whole products: a product is never cut by its end')
assert.match(productsPage, /class="vr-open" :aria-expanded="isOpen\(group\)"/, 'a product folds from the keyboard, and says whether it is open')
assert.match(read('app/middleware/auth.global.ts'), /onlySeesProducts\(me\?\.role\)/, 'read-only accounts go straight to Products')
assert.match(productsPage, /item\.added_by/, 'each variant shows who added it')
assert.doesNotMatch(productsPage, /add-product-button|ProductInventoryModal|api\.(create|update|stock|copy|upload)/, 'the products page must not add or edit anything')
assert.doesNotMatch(productsPage, /api\.delete(?!Product\()/, 'the products page deletes whole products only (the API has no variant delete)')
assert.match(productsPage, /if \(!await confirm\(\{ message: t\('confirmDeleteSelected'\)[^\n]*\n[\s\S]*?api\.deleteProduct\(id\)/, 'nothing is deleted before the user confirms')
assert.match(productsPage, /v-if="canManage && selection\.size" type="button" class="vr-tool vr-delete"/, 'Delete is Admin/Dev only and appears once something is ticked')
assert.match(productsPage, /v-if="canManage" type="button" class="vr-tool"[^>]*[\s\S]*?@click="selectAllVariants"/, 'Select all (every page of the search) is Admin/Dev only')
// Its columns are the owner's catalogue sheet, and each one sorts the whole list (on the server).
assert.match(productsPage, /const COLUMNS: VariantSort\[\] = \['created', 'photo', 'name', 'barcode', 'category', 'price', 'quantity', 'availability', 'stock_status'\]/)
assert.match(productsPage, /if \(ticket !== request\) return/, 'a slow answer never replaces a newer one')
assert.match(productsPage, /:skus="detail\.merchant_skus"/)
// The details window: a value starts where its label does; only the text inside has a direction of its own.
const detailModal = read('app/components/LedgerDetailModal.vue')
assert.match(detailModal, /<bdi :dir="fact\.dir \?\? 'auto'">/)
assert.doesNotMatch(detailModal, /<(dd|p)[^>]*\bdir=/, 'no direction on a box: in Arabic its value would start on the left')
for (const page of ['withdrawals', 'receivedFromMerchants']) {
  assert.match(read(`app/pages/admin/${page}.vue`), /:skus="detail\.merchant_skus"/)
  assert.doesNotMatch(read(`app/pages/admin/${page}.vue`), / → /, `${page}: before and after are joined with the page's own arrow`)
}
const catalogList = read('app/components/ProductCatalogList.vue')
assert.doesNotMatch(catalogList, /api\.(create|update|delete|stock|copy|upload|withdraw)\w*\(/, 'the shared catalogue list never writes')
assert.match(catalogList, /v-if="batch\.barcode && batch\.barcode_image">\s*<USeparator \/>\s*<div class="product-batch-barcode"/, 'every variant card in the inventory list shows its barcode')

const addInventory = read('app/pages/admin/productInventory.vue')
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
assert.match(draftStore, /api\.createInventoryProduct\(createPayload\(draft\), draft\.variants\.flatMap\(v => v\.photos\)\)/, 'every variant photo is sent, variant after variant (the product has no photos of its own)')
assert.match(draftStore, /problem\.code === 'duplicate_product'/, 'a product added twice is reported as such')
assert.match(inventoryModal, /useProductDraftStore\(\)/)
assert.doesNotMatch(inventoryModal, /\{\{ store\.ui\.(skuErrors|photoErrors)[^}]*\|\|/, 'store error keys are translated before they are shown')
assert.match(inventoryModal, /useAutosave\(store\.draftKey, \(\) => store\.draft,/, 'the add-product form is auto-saved')
// Save: checks run in the browser first (wrong field red + focused, message under it); a valid draft closes the dialog at
// once and is saved in the background; a failed save reopens the dialog with the data and the server's errors.
assert.match(inventoryModal, /if \(!store\.validate\(\)\) \{ void nudge\(\); return focusFirstInvalid\(\) \}\s*\n\s*const job = store\.detach\((?:sendToWebsite)?\)\s*\n\s*await autosave\.clear\(\)[^\n]*\n\s*emit\('submitted', job\)/)

// "Send to website": Add product only, off until a variant exists and nothing is wrong, 5-second toast with progress.
assert.match(inventoryModal, /v-if="!store\.isEdit" class="inv-send"/)
assert.match(inventoryModal, /:disabled="busy !== null \|\| !store\.canSendToWebsite"/)
assert.ok(inventoryModal.indexOf('class="inv-send"') < inventoryModal.indexOf('<nav class="inv-tabs"'), '"Send to website" sits in the header; the footer keeps two buttons')
assert.match(read('app/stores/productDraft.ts'), /const canSendToWebsite = computed\(\(\) => !isEdit\.value\s*\n\s*&& draft\.variants\.length > 0/)
assert.match(read('app/app.vue'), /<AppToaster \/>/, 'one toaster for the whole app')
assert.match(read('app/pages/admin/productInventory.vue'), /sendProductToWebsite\(product\.id\)[\s\S]*actionToast\.done\('sentToWebsite'/)
// Every save, edit, delete, stock-in and withdrawal ends with the same 5-second toast and an audit line.
assert.match(read('app/composables/useActionToast.ts'), /tone: 'success', duration: 5000/)
assert.match(read('app/pages/admin/productInventory.vue'), /actionToast\.done\(created \? 'created' : 'updated'/)
assert.match(read('app/pages/admin/productInventory.vue'), /actionToast\.done\('deleted'/)
assert.match(read('app/pages/admin/stock-in.vue'), /actionToast\.done\('stockIn'/)
assert.match(read('app/pages/admin/stock-out.vue'), /actionToast\.done\('withdrawn'/)
assert.match(inventoryModal, /querySelector<HTMLElement>\('\[aria-invalid="true"\], \[data-invalid="true"\]'\)/, 'the first wrong field gets the focus')
assert.match(inventoryModal, /const resumed = store\.takeResumed\(\)\s*\nif \(!resumed\) store\.start/, 'a reopened dialog keeps the failed draft')
assert.match(inventoryModal, /:aria-disabled="Boolean\(store\.addVariantBlocker\)"/, 'Add variant is locked while the product is incomplete')
for (const field of ["'product', 'name'", "'product', 'nameAr'", "'product', 'brand'", "'product', field.key", "variant.key, 'price'", "variant.key, 'quantity'", "variant.key, 'color'", "variant.key, field.key"]) {
  assert.ok(inventoryModal.includes(`:aria-invalid="!!fieldError(${field})"`), `${field}: marked invalid`)
}
assert.match(inventoryModal, /@input="store\.setDescription\(field\.key, /, 'a product description is copied to its variants as it is typed')
const pageSource = read('app/pages/admin/productInventory.vue')
assert.match(pageSource, /closePanel\(\)\s*\n\s*inventory\.track\(job\)\s*\n\s*try \{\s*\n\s*const \{ product, created \} = await productDraft\.runSave\(job\)/, 'the dialog closes before the save')
assert.match(pageSource, /inventory\.fail\(job, cause\)/)
assert.match(read('app/stores/inventory.ts'), /useProductDraftStore\(\)\.resume\(next\.job, next\.cause\)/)
// Motion: a row that leaves a list (Accounting columns) slides out through the shared stock-row TransitionGroup.
assert.match(read('app/assets/css/premium.css'), /\.stock-row-leave-active \{ position: absolute;/)
assert.match(read('app/composables/useCurrentUser.ts'), /useState<AdminCurrentUser \| null>\('aiwarehouse:current-user'/, 'the signed-in user is shared through useState')

const draftLogic = await import('../app/utils/inventoryDraft.ts')
const fresh = draftLogic.initialDraft(null)
assert.deepEqual(draftLogic.productErrors(fresh.product), {
  name: 'invRequired', nameAr: 'invRequired', category: 'invCategoryRequired', descriptionAr: 'invRequired', descriptionEn: 'invRequired',
}, 'the brand is optional; the category is required; the product has no photo of its own (its first variant\'s first photo)')
// The category: required, never blank; a draft saved before categories existed has none; an old product is under "Other".
assert.equal(draftLogic.productErrors({ ...fresh.product, category: '   ' }).category, 'invCategoryRequired')
assert.equal(draftLogic.productErrors({ ...fresh.product, category: undefined }).category, 'invCategoryRequired')
/** What an empty "Features & Attributes" section saves. */
const noFeatures = { recommended_use: null, special_features: null, included_components: null, care_instructions: null, assembly_required: null, attributes: [] }
const optionalDetails = draftLogic.initialDraft({
  id: 'test', name: 'Desk', category: 'Office', manufacturer_id: 'maker-id', manufacturer_name: 'Factory',
  subcategory_id: 'desk-id', subcategory_name: 'Desks', finish_type: '  Satin  ', country_of_origin: 'EG',
})
assert.deepEqual(draftLogic.detailsPayload(optionalDetails.product), {
  manufacturer_id: 'maker-id', subcategory_id: 'desk-id', finish_type: 'Satin', country_of_origin: 'EG', bullets_ar: [], bullets_en: [], ...noFeatures,
})
assert.deepEqual(draftLogic.detailsPayload(draftLogic.productDetails()), {
  manufacturer_id: null, subcategory_id: null, finish_type: null, country_of_origin: null, bullets_ar: [], bullets_en: [], ...noFeatures,
})
assert.equal(draftLogic.categoryOf({ category: '  Home   kitchen ' }), 'Home kitchen')
// Searched by its name, saved by its id; the name is sent only while the category is a new one.
assert.deepEqual(draftLogic.categoryPayload({ category: ' Home   kitchen ', categoryId: 'home-id' }), { category_id: 'home-id' })
assert.deepEqual(draftLogic.categoryPayload({ category: ' Home   kitchen ', categoryId: null }), { category: 'Home kitchen' })
assert.equal(draftLogic.initialDraft({ id: 'p', name: 'Old', category_id: 'c', category: 'Home', images: [], videos: [], product_props: [], status: 'in_stock' }).product.categoryId, 'c')
assert.equal(draftLogic.initialDraft({ id: 'p', name: 'Old', brand: null, images: [], videos: [], product_props: [], status: 'in_stock' }).product.category, 'Other')
// Bullets under the product's descriptions: typed in an input, read-only in their place after ✓, each language on its own.
{
  const { addBullet, cancelBullet, confirmBullet, removeBullet, readBullets, writeBullets, MAX_BULLETS } = await import('../app/utils/bullets.ts')
  const texts = list => list.map(bullet => bullet.typing === null ? bullet.text : `[${bullet.typing}]`)
  const draft = draftLogic.initialDraft({ id: 'p', name: 'Box', product_props: [], status: 'in_stock', bullets_ar: ['أول', 'تاني'] })
  const { bulletsAr, bulletsEn } = draft.product
  assert.deepEqual([texts(bulletsAr), texts(bulletsEn)], [['أول', 'تاني'], []], 'a saved product opens with its bullets')
  addBullet(bulletsEn)
  assert.equal(confirmBullet(bulletsEn[0]), false, '✓ with nothing typed does nothing')
  bulletsEn[0].typing = '  Tight   lid\n'
  assert.deepEqual(writeBullets(bulletsEn), ['Tight lid'], 'Save before ✓ keeps what was typed')
  addBullet(bulletsEn)
  assert.deepEqual(texts(bulletsEn), ['Tight lid', '[]'], '"Add a bullet" confirms the open one first')
  addBullet(bulletsEn)
  assert.deepEqual(texts(bulletsEn), ['Tight lid', '[]'], 'and never leaves two empty inputs')
  assert.deepEqual(writeBullets(bulletsEn), ['Tight lid'], 'an empty input is not saved')
  bulletsEn[0].typing = 'Changed'
  cancelBullet(bulletsEn, bulletsEn[0])
  cancelBullet(bulletsEn, bulletsEn[1])
  assert.deepEqual(texts(bulletsEn), ['Tight lid'], 'Cancel brings the bullet back as it was; a new one goes away')
  bulletsAr[0].typing = 'الأول'
  assert.equal(confirmBullet(bulletsAr[0]), true)
  addBullet(bulletsAr)
  assert.equal(new Set(bulletsAr.map(bullet => bullet.key)).size, 3)
  const job = draftLogic.cloneDraft(draft)
  removeBullet(bulletsAr, bulletsAr[1])
  bulletsAr[0].typing = 'later'
  assert.deepEqual([texts(bulletsAr), texts(job.product.bulletsAr)], [['[later]', '[]'], ['الأول', 'تاني', '[]']], 'a save job keeps its own copy')
  assert.deepEqual(draftLogic.createPayload(job).bullets_ar, ['الأول', 'تاني'], 'an edited bullet keeps its place')
  const full = readBullets(Array.from({ length: MAX_BULLETS }, () => 'x'))
  addBullet(full)
  assert.equal(full.length, MAX_BULLETS)
}
assert.match(draftStore, /product: \{ \.\.\.productDetails\(product\.value\), \.\.\.saved\.product \}/, 'a draft saved before bullets existed keeps the product\'s own')
// Features & Attributes: optional; an attribute has both its sides, or neither, and is sent by its id.
{
  const { addAttribute, attributeErrors, attributesError, cancelAttribute, confirmAttribute, isEmptyBox, newNames, refuseAttributes, removeAttribute, shownErrors } = await import('../app/utils/features.ts')
  const saved = {
    recommended_use: 'Kitchen', assembly_required: false,
    attributes: [{ attribute_id: 'volt-id', name: 'Voltage', value: '220 V' }, { attribute_id: 'cap-id', name: 'السعة', value: '5 لتر' }],
  }
  const draft = draftLogic.initialDraft({ id: 'p', name: 'Mixer', product_props: [], status: 'in_stock', ...saved })
  const { product } = draft
  const { attributes } = product
  const looks = () => attributes.map(box => box.typing ? `[${box.typing.name}|${box.typing.value}]` : `${box.name}|${box.value}`)
  const sent = () => draftLogic.detailsPayload(product).attributes
  assert.deepEqual([looks(), sent()], [['Voltage|220 V', 'السعة|5 لتر'], saved.attributes.map(({ name, ...rest }) => rest)], 'a saved product opens with its attributes')
  Object.assign(product, { special_features: '  Light\nand quiet ', care_instructions: '   ' })
  const { recommended_use, special_features, care_instructions, assembly_required } = draftLogic.detailsPayload(product)
  assert.deepEqual([recommended_use, special_features, care_instructions, assembly_required], ['Kitchen', 'Light\nand quiet', null, false], '"No" is an answer; blank texts are none')

  addAttribute(attributes)
  const box = attributes[2]
  refuseAttributes(attributes)
  assert.equal(box.typing.refused, undefined, 'an empty box is nothing to refuse')
  assert.deepEqual([isEmptyBox(box), attributesError(attributes), confirmAttribute(attributes, box)], [true, '', false], 'an empty box is fine, and ✓ does nothing')
  addAttribute(attributes)
  assert.deepEqual(looks(), ['Voltage|220 V', 'السعة|5 لتر', '[|]'], 'one empty box at a time')
  const only = attributes.at(-1)
  only.typing.name = '  Power  '
  assert.deepEqual([attributeErrors(attributes, only), shownErrors(attributes, only)], [{ value: 'attrValueMissing' }, {}], 'nothing is red while the name is being typed')
  assert.equal(draftLogic.productErrors({ ...product, name: 'x' }).attributes, 'attrValueMissing', 'half a box is not saved')
  assert.equal(confirmAttribute(attributes, only), false)
  assert.deepEqual(shownErrors(attributes, only), { value: 'attrValueMissing' }, 'a refused ✓ says why')
  only.typing = { id: null, name: '', value: '750 W' }
  assert.deepEqual(shownErrors(attributes, only), { name: 'attrNameMissing' }, 'a value without its name says so at once')
  Object.assign(only.typing, { name: ' VOLTAGE ' })
  assert.deepEqual(attributeErrors(attributes, only), { name: 'attrTwice' }, 'an attribute is there once, whatever its letter case')
  assert.deepEqual(shownErrors(attributes, only), {})
  refuseAttributes(attributes)
  assert.equal(attributesError(attributes, shownErrors), 'attrTwice', 'so does a refused Save')
  attributes[0].typing = { id: null, name: 'Input voltage', value: '220 V' }
  assert.deepEqual(attributeErrors(attributes, only), { name: 'attrTwice' }, 'nor can it take the name of one being renamed: ✕ brings that back')
  cancelAttribute(attributes, attributes[0])
  Object.assign(only.typing, { name: ' Power  rating ', value: ' 750   W\n' })
  assert.equal(attributesError(attributes), '')
  const job = draftLogic.cloneDraft(draft)
  assert.deepEqual(newNames(job.product.attributes).map(text => text.name), [' Power  rating '], 'Save before ✓ keeps a complete box; its new name needs an id')
  for (const text of newNames(job.product.attributes)) text.id = 'power-id'
  assert.deepEqual(draftLogic.createPayload(job).attributes.at(-1), { attribute_id: 'power-id', value: '750 W' })
  assert.equal(only.typing.id, null, 'a save job keeps its own copy')
  assert.equal(confirmAttribute(attributes, only), true)
  assert.deepEqual(looks(), ['Voltage|220 V', 'السعة|5 لتر', 'Power rating|750 W'], '✓ makes it read-only, spaces tidied')

  attributes[1].typing = { id: 'cap-id', name: 'السعة', value: '7 لتر' }
  cancelAttribute(attributes, attributes[1])
  assert.equal(looks()[1], 'السعة|5 لتر', 'Cancel brings the attribute back as it was')
  attributes[1].typing = { id: null, name: ' ', value: '' }
  assert.deepEqual(sent().map(item => item.attribute_id), ['volt-id', ''], 'both sides emptied: it is not saved')
  addAttribute(attributes)
  assert.deepEqual(looks(), ['Voltage|220 V', 'Power rating|750 W', '[|]'])
  cancelAttribute(attributes, attributes[2])
  removeAttribute(attributes, attributes[0])
  assert.deepEqual(looks(), ['Power rating|750 W'])
  const before = draftLogic.fieldValue(draft, 'product', 'attributes')
  attributes[0].value = '800 W'
  assert.notEqual(draftLogic.fieldValue(draft, 'product', 'attributes'), before, 'a server error about them goes away with an edit')
  for (const step of ['product', null]) { // an edit, and a new product sent in one request
    const { placed, banner } = draftLogic.placeServerErrors(draft, { message: 'x', code: 'invalid_field', detail: { field: 'attributes', reason: 'attribute_unknown', values: [] } }, step)
    assert.deepEqual([placed, banner], [[{ scope: 'product', field: 'attributes', text: 'x', values: [], key: 'attrUnknown' }], []])
  }
  assert.deepEqual(draftLogic.placeServerErrors(draft, { message: 'x', code: 'invalid_field', detail: { field: 'price', reason: 'price_invalid' } }, null).banner, ['x'], 'which variant is not known')
}
assert.equal(draftStore.match(/showWrong\(\)/g).length, 3, 'Save and "Add variant" show what is wrong the same way')
assert.match(draftStore, /await Promise\.all\(newNames\(job\.draft\.product\.attributes\)[\s\S]{0,140}?createDetailOption\('attribute'[\s\S]{0,80}?const saved = job\.product/, 'a new attribute name gets its id before the product is sent')
assert.match(inventoryModal, /<\/label>\s*<DescriptionBullets :bullets="store\.draft\.product\[field\.bullets\]" :lang="field\.lang"/, 'each description of the product is followed by its bullets')
const dimensionLogic = await import('../app/utils/dimensions.ts')
for (const field of dimensionLogic.measurements) {
  const unit = field + '_unit'
  const valid = { [field]: '0.125', [unit]: field.endsWith('weight') ? 'grams' : 'cm' }
  assert.deepEqual(dimensionLogic.writeDimensions(dimensionLogic.readDimensions(valid)), valid)
  assert.equal(dimensionLogic.dimensionErrors({ [field]: '3' })[unit], 'dimChooseUnit')
  for (const bad of ['0', '-1', '1e99', '3.14159265']) {
    assert.equal(dimensionLogic.dimensionErrors({ [field]: bad })[field], 'dimPositive')
  }
  assert.deepEqual(dimensionLogic.writeDimensions({ ...valid, [field]: '' }), { [field]: null, [unit]: null })
}
assert.deepEqual(dimensionLogic.writeDimensions({ fragile: false, units_per_carton: '12' }), { fragile: false, units_per_carton: 12 })
assert.equal(dimensionLogic.dimensionErrors({ units_per_carton: '1.5' }).units_per_carton, 'dimWhole')
const variant = draftLogic.newVariant(1)
assert.deepEqual(Object.keys(draftLogic.variantErrors(variant)).sort(), ['color', 'descriptionAr', 'descriptionEn', 'photo', 'price', 'quantity', 'skus'])
Object.assign(variant, {
  price: '1499.5', quantity: '3', colorHex: '#000000', colorName: 'أسود', descriptionAr: '١٢٨ جيجا', descriptionEn: '128 GB', savedPhotos: [{ id: 'p1', url: '/media/x.jpg' }],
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
assert.deepEqual(draftLogic.createPayload({ ...fresh, product: { ...fresh.product, name: ' Galaxy ', nameAr: ' جالاكسي ', brand: ' ', category: ' Phones ', descriptionAr: 'موبايل', descriptionEn: 'Phone' } }), {
  manufacturer_id: null, subcategory_id: null, finish_type: null, country_of_origin: null, bullets_ar: [], bullets_en: [], ...noFeatures,
  name: 'Galaxy', name_ar: 'جالاكسي', brand: null, category: 'Phones', fn_sku: null, description_ar: 'موبايل', description_en: 'Phone',
  variants: [{ price: '1499.50', quantity: 3, color_name: 'أسود', color_hex: '#000000', currency: 'EGP', description_ar: '١٢٨ جيجا', description_en: '128 GB', merchant_skus: [{ merchant_id: 'm1', sku: 'S26-BLK' }], set_of: null, shape: null, material: null, style: null, size: null, label: null, fn_sku: null, photo_count: 0 }],
  photo_count: 0,
})
// Style, size and FN SKU: optional texts, spaces tidied, null when empty; on edit only what changed (null clears it).
const styled = draftLogic.variantPayload({ ...variant, style: '  Round   neck ', size: 'XL', fnSku: ' X00ABC ' })
assert.deepEqual([styled.style, styled.size, styled.fn_sku], ['Round neck', 'XL', 'X00ABC'])
const saved = { ...variant, id: 'v1', style: 'Slim', size: 'M', fnSku: '' }
saved.original = draftLogic.variantValues(saved)
assert.deepEqual(draftLogic.variantChanges({ ...saved, style: '', fnSku: 'X1' }), { style: null, fn_sku: 'X1' })
assert.deepEqual(draftLogic.variantChanges({ ...saved, size: 'M' }), {}, 'nothing changed: nothing sent')
// The variant label (a store's "Number of Items: 2"): the same; a draft saved before it existed has none.
assert.equal(draftLogic.variantPayload({ ...variant, label: '  Pack  of 3 ' }).label, 'Pack of 3')
assert.equal(draftLogic.variantPayload({ ...variant, label: undefined }).label, null)
assert.deepEqual(draftLogic.variantChanges({ ...saved, label: '2' }), { label: '2' })
assert.equal(draftLogic.createPayload({ ...fresh, product: { ...fresh.product, fnSku: ' X00P ' } }).fn_sku, 'X00P')
// "Set of": optional; empty or a positive whole number; sent as a number, cleared on edit with null.
assert.equal(draftLogic.variantErrors({ ...variant, setOf: '' }).setOf, undefined)
for (const wrong of ['0', '-3', '2.5', 'six']) assert.equal(draftLogic.variantErrors({ ...variant, setOf: wrong }).setOf, 'invSetOfInvalid', wrong)
assert.equal(draftLogic.variantPayload({ ...variant, setOf: ' 6 ' }).set_of, 6)
assert.equal(draftLogic.variantPayload({ ...variant, setOf: undefined }).set_of, null) // a draft saved before the field existed
assert.deepEqual(draftLogic.variantChanges({ ...variant, setOf: '', original: { ...draftLogic.variantValues(variant), setOf: '4' } }), { set_of: null })
// The product description is copied, as it is typed, to variants still showing it; a variant's own text stays.
{
  const sync = draftLogic.initialDraft(null)
  draftLogic.setProductDescription(sync, 'descriptionEn', 'Ph')
  sync.variants.push(draftLogic.newVariant(1, sync.product), draftLogic.newVariant(2, sync.product))
  assert.equal(sync.variants[0].descriptionEn, 'Ph', 'a new variant starts with the product description')
  sync.variants[1].descriptionEn = 'Own text'
  draftLogic.setProductDescription(sync, 'descriptionEn', 'Phone')
  draftLogic.setProductDescription(sync, 'descriptionAr', 'موبايل')
  assert.deepEqual(sync.variants.map(v => [v.descriptionEn, v.descriptionAr]), [['Phone', 'موبايل'], ['Own text', 'موبايل']])
  assert.equal(sync.product.descriptionEn, 'Phone', 'variant edits are not copied back to the product')
}
// A new variant is a copy of the previous one, except for its colour and merchants (SKUs).
{
  const product = draftLogic.initialDraft(null).product
  product.descriptionEn = 'Product text'
  const previous = draftLogic.newVariant(1, product)
  Object.assign(previous, {
    price: '10.00', quantity: '7', colorHex: '#FF0000', colorName: 'أحمر', colorNameEdited: true, descriptionAr: 'نص النوع', descriptionEn: 'Own text',
    allocated: 2, id: 'saved-1', savedPhotos: [{ id: 's1', url: '/media/s1.jpg' }],
    photos: [new File(['a'], 'a.png', { type: 'image/png' })], videos: [new File(['v'], 'v.mp4', { type: 'video/mp4' })],
    skus: [{ key: 5, sku: 'SKU-1', merchantId: 'm1', merchantName: 'Noon' }], pending: null,
  })
  const next = draftLogic.newVariant(2, product, previous)
  assert.deepEqual(
    [next.price, next.quantity, next.descriptionAr, next.descriptionEn], ['10.00', '7', 'نص النوع', 'Own text'],
    'price, quantity and descriptions are copied',
  )
  assert.deepEqual([next.colorHex, next.colorName, next.skus.length, next.colorNameEdited], ['', '', 0, undefined], 'colour and merchants are not copied')
  assert.deepEqual([next.id, next.allocated, next.original, next.savedPhotos.length], [undefined, 0, undefined, 0], 'it is a new variant, not the saved one')
  assert.deepEqual([next.photos.length, next.videos.length], [1, 1], 'files still to be saved are copied')
  assert.notEqual(next.photos[0], previous.photos[0], 'each variant owns its File (previews are released per File)')
  assert.equal(next.photos[0].name, 'a.png')
  assert.deepEqual(Object.keys(draftLogic.variantErrors(next)).sort(), ['color', 'skus'], 'only the colour and the merchants are still to fill in')
  next.photos.pop()
  assert.equal(previous.photos.length, 1, 'removing a copied photo leaves the previous variant alone')
  const first = draftLogic.newVariant(3, product)
  assert.deepEqual([first.price, first.quantity, first.descriptionEn], ['', '', 'Product text'], 'the first variant starts from the product')
}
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
assert.ok(dashboardPage.indexOf('class="dashboard-filter"') < dashboardPage.indexOf("t('variantOverview')"), 'the filter comes first')
assert.match(dashboardPage, /api\.getDashboardSummary\(/)
assert.match(dashboardPage, /analyticsStartDate\.value = monthBefore\(initialAnalyticsEnd\)/)
assert.doesNotMatch(dashboardPage, /new_last_30_days|getDashboardSnapshot\(\)/, 'no unfiltered statistic left')
// Stock Out lists products, variants and stock rows by created_at, oldest first.
assert.match(read('app/components/VariantStocksModal.vue'), /order: props\.mode === 'out' \? 'asc' : 'desc'/)
assert.match(read('app/pages/admin/stock-out.vue'), /api\.getProducts\(\{[^}]*order: 'asc'/)
// Stock In / Stock Out: matching stock rows are standalone results; a variant's stocks open in its pop-up (a tab per stock),
// never listed under the variant row.
for (const [page, mode] of [['stock-in', 'in'], ['stock-out', 'out']]) {
  const source = read(`app/pages/admin/${page}.vue`)
  assert.match(source, /<StockSearchResults[\s\S]*hits\.rows\.value\.length/, `${page}: search results list the matching stock rows`)
  assert.match(source, /hits\.load\(search\.value\)/, `${page}: the search also looks up stock rows`)
  assert.match(source, /@click="stocksOf = \{ product, batch \}"/, `${page}: clicking a variant opens its stocks`)
  assert.match(source, new RegExp(`<VariantStocksModal[^>]*mode="${mode}"`), `${page}: the stocks pop-up`)
  assert.ok(!/si-stocks|stock\.collapsed|so-detail/.test(source), `${page}: no inline stock list or old details window`)
  assert.match(source, /else stocksOf\.value = null/, `${page}: Escape closes the form first, then the pop-up`)
  // Adding stock and withdrawing happen only inside the pop-up: no button on a variant row or a search result.
  assert.ok(!/class="so-action"|class="so-withdraw/.test(source), `${page}: no Add stock / Withdraw button on a row`)
  assert.match(source, /@open="openHit"/, `${page}: a search result opens its variant's pop-up`)
  assert.match(source, /stocksOf\.value = \{ product, batch, selectId: row\.id \}/, `${page}: ...on that stock`)
  assert.match(source, new RegExp(`<VariantStocksModal[^>]*:select-id="stocksView\\.selectId"`), `${page}: the pop-up starts on the chosen stock`)
}
{
  const results = read('app/components/StockSearchResults.vue')
  assert.ok(!/so-withdraw|emit\('act'/.test(results), 'search results have no action button')
  assert.match(results, /role="button"[^>]*\n?[^>]*@click="emit\('open', row\)"/, 'a search result is a button that opens its stock')
  // Products are separate cards with a gap; the open one is lifted with a shadow and a light accent outline.
  const css = read('app/assets/css/stock-browser.css')
  assert.match(css, /\.so-product \{ margin: 10px 12px; border: 1px solid var\(--line\); border-radius: var\(--radius-md\)/)
  assert.match(css, /\.so-product\.open \{[^}]*box-shadow: 0 0 0 3px color-mix\(in srgb, var\(--accent\) 14%/)
}
{
  const modal = read('app/components/VariantStocksModal.vue')
  assert.match(modal, /role="tablist"[\s\S]*v-for="\(row, index\) in rows"[\s\S]*role="tab"/, 'one tab per stock')
  assert.match(modal, /:aria-selected="row\.id === activeId"/)
  assert.match(modal, /role="tabpanel"/)
  assert.match(modal, /openOnly: true, order: props\.mode === 'out' \? 'asc' : 'desc'/, 'Stock out: oldest first; Stock In: newest first')
  assert.match(modal, /while \(found\.length < count\)/, 'every open stock gets a tab, not only the first page')
  assert.match(modal, /emit\('act', active\)/, 'withdraw from the chosen stock')
  assert.match(modal, /v-if="mode === 'out'" type="button" class="so-withdraw" :disabled="!available" @click="emit\('act', null\)"/, 'older stock without rows is withdrawn whole')
  assert.match(modal, /ArrowRight: rtl \? -1 : 1/, 'arrow keys follow the reading direction')
  assert.match(modal, /if \(id !== loadId\) return/, 'a slower, older load never replaces a newer one')
  assert.match(modal, /onMounted\(\(\) => \{ dialogEl\.value\?\.focus\(\)/, 'focus moves into the pop-up')
  assert.match(modal, /opener\?\.isConnected\) opener\.focus\(\)/, 'and back to the variant row when it closes')
}
assert.match(read('app/composables/useStockSearch.ts'), /openOnly: true/, 'only stock rows that still hold units are found')
// Numbers and dates are English digits in every language: Intl formats use en-US, the browser's own date and number inputs
// are told to use English, and the assistant's text is rewritten to 0-9.
const intlTags = await import('../app/i18n/messages.ts')
assert.deepEqual(intlTags.localeIntlTags, { ar: 'en-US', en: 'en-US' })
{
  const { latinDigits } = await import('../app/utils/digits.ts')
  assert.equal(latinDigits('عندك ٣٠ منتج بسعر ١٬٢٥٠٫٥٠ في ٢٠٢٦-١٢-١٣'), 'عندك 30 منتج بسعر 1,250.50 في 2026-12-13')
  assert.equal(latinDigits('۰۱۲۳۴۵۶۷۸۹'), '0123456789')
  assert.equal(latinDigits(null), '')
}
for (const file of ['app/pages/assistant.vue', 'app/pages/admin/dashboard.vue', 'app/pages/admin/stock-in.vue', 'app/pages/admin/stock-out.vue']) {
  const inputs = read(file).match(/<input[^>]*type="(?:date|number)"[^>]*>/g) || []
  assert.ok(inputs.length, `${file} has date or number inputs`)
  for (const input of inputs) assert.match(input, /lang="en-US"/, `${file}: a date/number input must use English digits: ${input.slice(0, 60)}`)
}
assert.match(read('app/pages/assistant.vue'), /latinDigits\(message\.content\)/, 'assistant text is shown with English digits')
// Top bar: one row at every width, and its buttons never shrink under the account.
assert.match(read('app/components/AdminShell.vue'), /\.admin-topbar-actions\{flex:none\}\.admin-topbar-actions \.app-preferences-control\{flex-wrap:nowrap\}/)
// It is see-through (one colour for the three themes, always with a blur), and folds smoothly although it has a minimum height.
assert.equal(read('app/assets/css/theme.css').split('--topbar-bg:').length, 2)
assert.match(read('app/assets/css/theme.css'), /--topbar-bg: color-mix\(in srgb, var\(--bg\) 62%, transparent\);/)
assert.match(read('app/components/AdminShell.vue'), /background:var\(--topbar-bg\);-webkit-backdrop-filter:blur\(14px\);backdrop-filter:blur\(14px\)/)
assert.match(read('app/components/CollapseTransition.vue'), /'height', 'minHeight',/)
// Product and variant photos open in the lightbox (one viewer in app.vue, v-lightbox on each photo).
assert.match(read('app/app.vue'), /<ImageLightbox \/>/)
for (const file of ['app/components/ProductCatalogList.vue', 'app/components/MediaPicker.vue', 'app/pages/admin/products.vue', 'app/pages/admin/stock-in.vue',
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
assert.match(stockInPage, /quantity: String\(batch\.quantity \|\| ''\), price: unitPrice\(batch\)/)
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

// Accounting: a new column's type follows its name; column letters; a template is checked before the merchant popup.
const accounting = await import('../app/utils/accounting.ts')
assert.deepEqual(accounting.suggestColumn('Order Date'), { data_type: 'date', default_value: 'today' })
assert.deepEqual(accounting.suggestColumn('created_datetime'), { data_type: 'datetime', default_value: 'now' })
assert.deepEqual(accounting.suggestColumn('تاريخ البيع'), { data_type: 'date', default_value: 'today' })
assert.equal(accounting.suggestColumn('Last update').data_type, 'string', '"update" is not a date')
assert.equal(accounting.suggestColumn('SKU').data_type, 'string')
assert.equal(accounting.suggestColumn('date/time').data_type, 'datetime')
assert.deepEqual(['Purchase date', 'PickupDate', 'LastUpdate'].map(name => accounting.suggestColumn(name).data_type), ['date', 'date', 'string'], '"date" must be its own word at the end')
assert.deepEqual([0, 25, 26, 27, 701, 702].map(accounting.columnLetter), ['A', 'Z', 'AA', 'AB', 'ZZ', 'AAA'])
const template = accounting.emptyDraft()
assert.deepEqual(Object.keys(accounting.draftProblems(template)).sort(), ['columns', 'match_rules', 'name', 'revenue'])
const typed = accounting.newColumn(template, 'Sale date')
assert.equal(typed.data_type, 'date')
accounting.renameColumn(typed, 'Qty')
assert.equal(typed.data_type, 'string', 'the type follows the name until a type is picked')
typed.typeChosen = true
accounting.renameColumn(typed, 'Paid date')
assert.equal(typed.data_type, 'string')
template.name = 'Amazon'
template.columns.push(typed, { ...accounting.newColumn(template, 'paid DATE') })
template.match_rules.push({ column: typed.key, attribute: 'merchant_sku' })
template.calc_settings.revenue = typed.key
assert.deepEqual(Object.keys(accounting.draftProblems(template)), [`column:${typed.key}`, `column:${template.columns[1].key}`], 'repeated names (case and spaces ignored)')
template.calc_settings.cost_source = 'file'
assert.ok(accounting.draftProblems(template).cost, 'cost from the file needs a cost column')
assert.deepEqual(accounting.guessRoles([{ key: 'a', name: 'Qty', data_type: 'integer' }, { key: 'b', name: 'Unit Price', data_type: 'decimal' }, { key: 'c', name: 'Commission', data_type: 'decimal' }, { key: 'd', name: 'Order Date', data_type: 'date' }]),
  { quantity: 'a', revenue: 'b', revenue_mode: 'unit', cost: null, fees: ['c'], fees_mode: 'deduct', date: 'd', type: null, total: null })
assert.deepEqual((({ quantity, revenue }) => [quantity, revenue])(accounting.guessRoles([{ key: 'p', name: 'Unit Price', data_type: 'decimal' }, { key: 'q', name: 'Units sold', data_type: 'integer' }])), ['q', 'p'], '"Unit price" is no quantity')
template.calc_settings.tax = 101
assert.ok(accounting.draftProblems(template).tax, 'a rate is a percentage')
template.calc_settings.tax = 14
template.calc_settings.fees = [typed.key]
assert.equal(accounting.draftProblems(template).fees, 'acFeeRepeated', 'the sales column cannot be a fee too')
template.calc_settings.fees = []
// Amazon's transactions report: what is sold is a line total, every other amount is part of the total, with its sign.
{
  const report = ['date/time:datetime', 'settlement-id:string', 'type:string', 'order id:string', 'sku:string', 'description:string', 'quantity:integer', 'product-sales:decimal',
    'shipping credits:decimal', 'promotional rebates:decimal:-', 'selling fees:decimal:-', 'fba fees:decimal:-', 'other transaction fees:decimal', 'other:decimal', 'total:decimal']
    .map(text => { const [name, data_type, sign] = text.split(':'); return { key: name, name, data_type, negative: Boolean(sign) } })
  const roles = accounting.guessRoles(report)
  const fees = ['shipping credits', 'promotional rebates', 'selling fees', 'fba fees', 'other transaction fees', 'other']
  assert.deepEqual(roles, { quantity: 'quantity', revenue: 'product-sales', revenue_mode: 'total', cost: null, fees, fees_mode: 'signed', date: 'date/time', type: 'type', total: 'total' })
  assert.deepEqual(accounting.guessRule(report), { column: 'sku', attribute: 'any_sku' })
  assert.deepEqual(['asin1', 'Barcode', 'item_name', 'order-id', 'Item type'].map(name => accounting.guessRule([{ key: 'k', name }])?.attribute ?? null), ['asin', 'barcode', 'product_name', null, null])
  const chosen = accounting.applyGuess({ ...accounting.emptyCalcSettings(), revenue: 'mine', revenue_mode: 'unit', commission: 10 }, roles)
  assert.deepEqual([chosen.revenue, chosen.revenue_mode, chosen.fees_mode, chosen.quantity, chosen.commission], ['mine', 'unit', 'signed', 'quantity', 10], 'a guess never replaces a choice')
  const draft = { ...accounting.emptyDraft(), match_rules: [{ column: 'sku', attribute: 'any_sku' }, { column: 'total', attribute: 'brand' }], calc_settings: chosen }
  accounting.forgetColumn(draft, 'total')
  accounting.forgetColumn(draft, 'fba fees')
  assert.ok(draft.match_rules.length === 1 && draft.calc_settings.total === null && draft.calc_settings.fees.length === 5 && !draft.calc_settings.fees.includes('fba fees'), 'a removed column leaves its rules and roles')
}
// A draft kept on the device by an older version (one fees column) opens with today's settings; anything else is no draft.
{
  const old = { name: 'x', columns: [], match_rules: [], nextKey: 3, calc_settings: { cost_source: 'file', quantity: null, revenue: 'b', revenue_mode: 'unit', cost: 'c', cost_mode: 'unit', fees: 'f', date: null } }
  const draft = accounting.restoredDraft(old)
  assert.deepEqual([draft.calc_settings.fees, draft.calc_settings.fees_mode, draft.calc_settings.tax, draft.calc_settings.cost_source], [['f'], 'deduct', 0, 'file'])
  assert.deepEqual(accounting.restoredDraft({ ...old, calc_settings: { ...old.calc_settings, fees: null } }).calc_settings.fees, [])
  assert.deepEqual([null, 'x', {}, { name: 'x' }].map(accounting.restoredDraft), [null, null, null, null])
}
// A purchase price as people type it; what is no price is refused, never guessed.
assert.deepEqual(['53', '53.5', '1,250', '1,250.75', '53,5', 'EGP 53', '53.', ''].map(accounting.parsePrice), ['53', '53.5', '1250', '1250.75', '53.5', '53', '53', null])
assert.equal(accounting.parsePrice(String.fromCharCode(0x0665, 0x0663)), '53', 'Arabic digits')
assert.deepEqual(['abc', '-5', '53.555', '1e5', '12345678901'].map(accounting.parsePrice), Array(5).fill(undefined))
assert.equal(accounting.fillText('{count} of {name}', { count: '2', name: 'A $& B' }), '2 of A $& B', 'names are put in as they are')
const accountingMessages = (await import('../app/i18n/accounting.ts')).accountingMessages
assert.deepEqual(Object.keys(accountingMessages.ar).sort(), Object.keys(accountingMessages.en).sort(), 'accounting texts exist in Arabic and English')
for (const type of accounting.COLUMN_TYPES) assert.ok(accountingMessages.en[`acType_${type}`] && accountingMessages.ar[`acType_${type}`])
for (const attribute of accounting.MATCH_ATTRIBUTES) assert.ok(accountingMessages.en[`acAttr_${attribute}`] && accountingMessages.ar[`acAttr_${attribute}`])
for (const source of ['typed', 'stock_in', 'mixed', 'file']) assert.ok(accountingMessages.en[`acPriceSource_${source}`] && accountingMessages.ar[`acPriceSource_${source}`])
for (const check of ['missing', 'store', 'high']) assert.ok(accountingMessages.en[`acPriceCheck_${check}`] && accountingMessages.ar[`acPriceCheck_${check}`])
for (const key of Object.keys(accountingMessages.en)) {
  const places = text => (text.match(/\{\w+\}/g) ?? []).sort().join()
  assert.equal(places(accountingMessages.ar[key]), places(accountingMessages.en[key]), `${key}: the same values are put in both languages`)
}
assert.match(read('app/components/accounting/MerchantPickerModal.vue'), /missing\.value = !chosen\.value/, 'a template cannot be saved without a merchant')
// The browser may send the API only GET, POST, PATCH and DELETE (CORS in backend/app/main.py).
assert.doesNotMatch(read('app/composables/useAccountingApi.ts'), /'PUT'/)
assert.match(read('app/components/accounting/PurchasePriceField.vue'), /@change="commit\(\)" @keydown\.enter="commit\(\)"/, 'Enter saves a price, in the last field too')


// Photos (required, many) and videos (optional, many) on the product and on every variant; both are saved.
{
  const file = (name, type, size = 10) => ({ name, type, size, lastModified: 1 })
  assert.equal(draftLogic.videoProblem(file('a.mp4', 'video/mp4')), '')
  assert.equal(draftLogic.videoProblem(file('a.webm', 'video/webm')), '')
  assert.equal(draftLogic.videoProblem(file('a.mov', 'video/quicktime')), '')
  assert.equal(draftLogic.videoProblem(file('a.avi', 'video/x-msvideo')), 'invVideoType')
  assert.equal(draftLogic.videoProblem(file('big.mp4', 'video/mp4', 101 * 1024 * 1024)), 'invVideoSize')
  const media = draftLogic.initialDraft(null)
  assert.equal(draftLogic.productErrors(media.product).photo, undefined, 'the product needs no photo: its first variant\'s first photo is its photo')
  const second = draftLogic.newVariant(1)
  assert.equal(draftLogic.variantErrors(second).photo, 'invPhotoRequired', 'every variant needs a photo of its own')
  second.photos.push(file('v1.png', 'image/png'), file('v2.png', 'image/png'), file('v3.png', 'image/png'))
  second.savedPhotos.push({ id: 's1', url: '/media/s1.jpg' })
  assert.equal(draftLogic.variantErrors(second).photo, undefined)
  const withMedia = { ...media, variants: [{ ...second, id: undefined }] }
  const payload = draftLogic.createPayload(withMedia)
  assert.equal(payload.photo_count, 0, 'no product photos are sent')
  assert.equal(payload.variants[0].photo_count, 3, 'and how many photos each variant owns, in order')
  assert.equal(draftLogic.variantPayload(second).photo_count, undefined, 'adding a variant to a saved product sends no photo count')
  // An older saved draft (one photo per owner) is not restored into the new shape.
  assert.equal(draftLogic.isDraft({ product: { name: '', nameAr: '', descriptionEn: '', photo: null }, variants: [], nextKey: 1 }), false)
  assert.equal(draftLogic.isDraft(media), true)
  // A job keeps its own copy of the files; sending one removes it from the copy only.
  const copy = draftLogic.cloneDraft(withMedia)
  copy.variants[0].photos.shift()
  assert.equal(withMedia.variants[0].photos.length, 3)
  // After a product is created its photos count as saved and the variants know their ids.
  const created = { images: [{ id: 'i1', url: '/media/a.jpg', image_type: 'original' }, { id: 'g1', url: '/media/g.jpg', image_type: 'generated' }], product_props: [{ id: 'b1', photos: [{ id: 'm1', url: '/media/v.jpg' }] }] }
  draftLogic.markCreated(copy, created, ['b1'])
  assert.deepEqual(copy.product.savedPhotos, [], 'the product keeps no photos of its own')
  assert.equal(copy.variants[0].id, 'b1')
  assert.deepEqual(copy.variants[0].photos, [])
  assert.equal(draftLogic.productErrors(copy.product).photo, undefined, 'a retry after a failed video upload still has its photos')
  // A server message about one video lands on the owner of that file.
  const placed = draftLogic.placeServerErrors(withMedia, { message: 'too big', code: 'invalid_field', detail: { field: 'video', reason: 'video_size', values: ['clip.mp4'] } }, 'product')
  assert.deepEqual(placed.placed.map(item => [item.scope, item.field, item.key]), [['product', 'video', 'invVideoSize']])
}
// The colour name is editable, but only after a colour was picked with the colour picker.
assert.match(draftStore, /function setColorName\(variant: Variant, name: string\) \{\s*\n\s*if \(!variant\.colorHex\) return/, 'no colour picked: no name is kept')
assert.match(draftStore, /if \(!variant\.colorNameEdited \|\| !variant\.colorName\.trim\(\)\) \{\s*\n\s*variant\.colorName = arabicColorName\(hex\)/, 'picking a colour names it unless the user typed a name')
assert.match(inventoryModal, /:disabled="!variant\.colorHex"/, 'the colour name input is disabled until a colour is picked')
// Every delete asks first: one dialog (app.vue), no browser confirm() left, Cancel only closes it.
assert.match(read('app/app.vue'), /<ConfirmDialog \/>/)
{
  const offenders = []
  const scan = directory => {
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
      const absolute = path.join(directory, entry.name)
      if (entry.isDirectory()) scan(absolute)
      else if (/\.(?:ts|vue)$/.test(entry.name) && /window\.confirm\(/.test(fs.readFileSync(absolute, 'utf8'))) offenders.push(path.relative(projectRoot, absolute))
    }
  }
  scan(path.join(projectRoot, 'app'))
  assert.deepEqual(offenders, [], 'deletes use <ConfirmDialog>, not the browser confirm()')
}
const confirmDialog = read('app/components/ConfirmDialog.vue')
assert.match(confirmDialog, /@click="answerConfirm\(false\)">\{\{ t\('cancel'\) \}\}/, 'Cancel closes the dialog without deleting')
assert.match(confirmDialog, /event\.key === 'Escape'[\s\S]*?event\.stopImmediatePropagation\(\)[\s\S]*?answerConfirm\(false\)/, 'Escape closes only the confirmation, not the dialog under it')
for (const [file, call] of [
  ['app/pages/admin/productInventory.vue', /if \(!await confirm\(\{ message: t\('confirmDeleteProduct'\)[^\n]*\n\s*pageError\.value = ''\n\s*try \{\n\s*await api\.deleteProduct/],
  ['app/pages/assistant.vue', /await confirm\(\{ message: t\('confirmDeleteConversation'\)[\s\S]*?await deleteConversation/],
  ['app/pages/admin/accounting/[id].vue', /confirm\(\{ message: t\('confirmDeleteRow'\) \}\)[\s\S]*?api\.deleteRows/],
  ['app/components/MediaPicker.vue', /confirm\(\{ message: t\(photo \? 'confirmDeletePhoto' : 'confirmDeleteVideo'\) \}\)[\s\S]*?store\.deleteSaved/],
  ['app/components/ProductInventoryModal.vue', /if \(!await confirm\(\{[^\n]*message: t\('confirmDeleteVariant'\)[^\n]*\}\)\) return[\s\S]*?store\.removeVariant/],
]) assert.match(read(file), call, `${file}: the object is deleted only after the user confirms`)
assert.match(read('app/components/ProductInventoryModal.vue'), /class="inv-chip-delete"[\s\S]{0,200}@click="removeVariant\(variant\)"/,
  'a new variant\'s tab has a delete icon that asks before deleting')
assert.match(read('app/components/ProductInventoryModal.vue'), /\.inv-chip-delete \{\s*position: absolute; top: -6px; left: -6px;/,
  'the variant tab\'s delete icon sits on its left corner in Arabic and English')
// Reports & tools live on the Products page: variants ticked in its rows (Admin / Dev), the menu next to the search.
const toolsPage = read('app/pages/admin/products.vue')
assert.match(toolsPage, /<ReportsToolsMenu\s+v-if="canManage"[\s\S]*@prepare="ordering = \[\.\.\.selection\.values\(\)\]" @barcodes="downloadBarcodes"/, 'the menu is on the Products page')
assert.match(toolsPage, /@click\.stop @keydown\.stop @change="tick\(\[item\], !selection\.has\(item\.id\)\)"/, 'a row box ticks the row without opening it')
assert.match(read('app/components/ReportsToolsMenu.vue'), /choose\('prepare'\)[\s\S]*choose\('barcodes'\)/, 'Prepare to stock-out first, then Download barcodes')
assert.doesNotMatch(read('app/pages/admin/productInventory.vue'), /ReportsToolsMenu|StockOutOrderDialog|selection/, 'no longer on Product inventory')
const orderDialog = read('app/components/StockOutOrderDialog.vue')
assert.match(orderDialog, /defineProps<\{ lines: SelectedVariant\[\] \}>/, 'the order holds the selected variants')
assert.match(orderDialog, /return url \? api\.apiUrl\(url\) : null/, 'the order shows each variant photo from the API address')
// Product descriptions live on their own screen.
assert.match(read("app/components/ProductCatalogList.vue"), /show\(.info.\)/)
const foldSource = read('app/components/FoldSection.vue')
assert.match(foldSource, /const shown = computed\(\(\) => open\.value \|\| Boolean\(props\.invalid\)\)/, 'a folded group with a field to fix opens by itself')
const modalSource = read('app/components/ProductInventoryModal.vue')
for (const group of ["'product:details'", "'product:descriptions'", '`${variant.key}:pricing`', '`${variant.key}:look`', '`${variant.key}:descriptions`, false']) {
  assert.ok(modalSource.includes(`foldOpen(${group})`), `the ${group} group folds`)
}
// Amazon's FN SKU only for a variant with an Amazon merchant SKU (or one it already has).
assert.match(modalSource, /<label v-if="showFnSku\(variant\)"/)
assert.match(modalSource, /const showFnSku = \(variant: Variant\) => variant\.skus\.some\(isAmazon\) \|\| Boolean\(optionalText\(variant\.fnSku\)\)/)
// Descriptions are not shouted: regular weight, 14 px (Arabic 15 px).
assert.match(modalSource, /\.inv-field textarea \{ resize: vertical; line-height: 1\.7; font-size: 14px; font-weight: 500;/)
// With sizes, a colour alone does not tell variants apart: every page names a variant "Colour · Style · Size".
for (const file of ['app/pages/admin/stock-in.vue', 'app/pages/admin/stock-out.vue', 'app/pages/admin/products.vue', 'app/pages/admin/receivedFromMerchants.vue',
  'app/pages/admin/withdrawals.vue', 'app/components/StockSearchResults.vue', 'app/components/StockOutOrderDialog.vue']) {
  assert.match(read(file), /variantLabel\(/, `${file} names variants with variantLabel`)
}
// Menu: Products and Product inventory are two plain links, not a group.
const shell = read('app/components/AdminShell.vue')
assert.doesNotMatch(shell, /group\('catalog'/, 'Products is not grouped with Product inventory')
assert.match(shell, /link\('product-inventory', PRODUCT_INVENTORY_PATH, t\('navProductInventory'\)/)
assert.match(read('nuxt.config.ts'), /'\/admin\/addInventory': \{ redirect: '\/admin\/productInventory' \}/, 'the old address still works')


// Numbers and dates are English (Latin digits, English month names) in every language, Arabic included.
assert.match(read('app/i18n/messages.ts'), /localeIntlTags: Record<AppLocale, string> = \{ ar: 'en-US', en: 'en-US' \}/, 'the number/date locale is English for both languages')
{
  const offenders = []
  const scan = directory => {
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
      const absolute = path.join(directory, entry.name)
      if (entry.isDirectory()) { scan(absolute); continue }
      if (!/\.(?:ts|vue)$/.test(entry.name)) continue
      const text = fs.readFileSync(absolute, 'utf8')
      if (/toLocale(?:Date|Time)?String\(\s*\)|'ar-EG'|\u0660|[\u0660-\u0669\u06f0-\u06f9]/.test(text)) offenders.push(path.relative(projectRoot, absolute))
    }
  }
  scan(path.join(projectRoot, 'app'))
  assert.deepEqual(offenders, [], 'no locale-less toLocale*String(), Arabic locale or Arabic-Indic digit in the app')
}
// Albums: one photo stays a plain image; several are grouped; a click opens the album, a photo opens in the lightbox, outside closes it.
const catalogue = read('app/components/ProductCatalogList.vue')
assert.match(catalogue, /batchPhotoItems\(product, batch\)\.length > 1/, 'several variant photos form an album')
assert.match(catalogue, /kind="video" :items="batchVideoItems\(product, batch\)"/, 'variant videos are an album')
// The product has no photos, videos or AI images of its own: its photo is the first photo of its first variant, and the
// AI-generated photos and videos are listed per variant. The variants share a comparison pane.
assert.match(catalogue, /productCover\(item\)/, 'the product photo is its cover (first variant, first photo)')
assert.doesNotMatch(catalogue, /productPhotoItems|productVideoItems|generatedImages\(product\)|detail-media-grid/, 'no product-level media sections')
assert.match(catalogue, /aiPhotoItems\(product, batch\)/, 'AI photos per variant')
assert.match(catalogue, /aiVideoItems\(product, batch\)/, 'AI videos per variant')
assert.match(catalogue, /v-for="v in matches"/, 'all matching variants are visible')
assert.doesNotMatch(catalogue, /variantsOpen|toggleVariants/, 'no nested variant dropdowns')
assert.match(catalogue, /v-else-if="batch\.photo_url[\s\S]*?v-lightbox/, 'a single variant photo is shown as before')
const album = read('app/components/MediaAlbum.vue')
assert.match(album, /lightbox\.open\(props\.items\.map/, 'a photo opened from the album uses the normal lightbox')
assert.match(album, /class="ma-backdrop" @click\.self="closeSheet"/, 'a click outside the album closes it')
assert.match(album, /overflow-y: auto/, 'a big small-album scrolls')
assert.match(album, /if \(lightbox\.state\.value\) return/, 'Escape in the lightbox does not also close the album')


// Products and variants have description_ar and description_en; there is no single `description` to read or send.
{
  const offenders = []
  const scan = directory => {
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
      const absolute = path.join(directory, entry.name)
      if (entry.isDirectory()) { scan(absolute); continue }
      if (!/\.(?:ts|vue)$/.test(entry.name) || /ProductApprovalReviewModal|AdminProductApproval|EntityAutocomplete|SearchSuggest/.test(entry.name)) continue
      if (/\b(?:product|batch|prop|variant|item|detail\.batch)\.description\b(?!_)/.test(fs.readFileSync(absolute, 'utf8'))) offenders.push(path.relative(projectRoot, absolute))
    }
  }
  scan(path.join(projectRoot, 'app'))
  assert.deepEqual(offenders, [], 'the single product/variant description is gone')
}
const descriptions = await import('../app/utils/descriptions.ts')
assert.equal(descriptions.descriptionFor({ description_ar: 'عربي', description_en: 'English' }, 'ar'), 'عربي')
assert.equal(descriptions.descriptionFor({ description_ar: 'عربي', description_en: 'English' }, 'en'), 'English')
assert.equal(descriptions.descriptionFor({ description_ar: '', description_en: 'English' }, 'ar'), 'English', 'the other language fills in')
assert.equal(descriptions.descriptionBoth({ description_ar: 'عربي', description_en: 'English' }), 'عربي\nEnglish')
assert.equal(descriptions.descriptionBoth({}), '')

// Import from a store link: only Amazon / Noon / Jumia links; the imported draft fills the Add product form and
// nothing is saved until the user creates the product there.
{
  const imports = await import('../app/utils/productImport.ts')
  assert.equal(imports.importStore('https://www.amazon.eg/-/en/x/dp/B0H8QVNW89/ref=sr_1_1?th=1'), 'amazon')
  assert.equal(imports.importStore('https://amzn.eu/d/abc'), 'amazon')
  assert.equal(imports.importStore('https://www.noon.com/egypt-en/x/N70386260V/p/?o=1'), 'noon')
  assert.equal(imports.importStore(' https://www.jumia.com.eg/x-133881305.html '), 'jumia')
  for (const bad of ['https://amazon.eg.evil.com/dp/1', 'https://example.com', 'ftp://www.amazon.eg/dp/B0', 'not a link']) assert.equal(imports.importStore(bad), null, bad)
  const listing = {
    source: 'amazon', merchant_name: 'Amazon', url: 'https://www.amazon.eg/dp/B1', merchant: { id: 'm-1', name: 'Amazon' },
    name: 'Box', name_ar: null, brand: 'Homely', description_en: 'Fabric box', description_ar: null,
    photos: ['p1', 'p2'], videos: ['v1'], skipped: ['name_ar', 'description_ar', 'quantity'], notes: [],
    variants: [
      { sku: 'B1', sku_generated: false, color_name: 'Beige', color_name_ar: 'بيج', color_hex: '#d9c3a0', options: 'Large', options_ar: null, price: '299.00', quantity: 3, photos: ['p1'], videos: ['v1'] },
      { sku: 'AMZ-1A2B', sku_generated: true, color_name: 'Mist Blue', color_name_ar: null, color_hex: null, options: null, options_ar: null, price: null, quantity: null, photos: ['p3'], videos: ['v2'] },
    ],
  }
  const plan = imports.mediaPlan(listing)
  // Each variant gets its own photos and videos only: the store's product photos are the linked page's colour, which is
  // not always the first tab's (an Amazon Brown link put Brown photos on the Black first tab).
  assert.deepEqual(plan.product, { photos: [], videos: [] })
  assert.deepEqual(plan.variants.map(item => item.photos), [['p1'], ['p3']])
  assert.deepEqual(plan.variants.map(item => item.videos), [['v1'], ['v2']])
  assert.deepEqual(imports.mediaJobs(plan).map(job => `${job.kind}:${job.url}`), ['photo:p1', 'video:v1', 'photo:p3', 'video:v2'], 'each address is downloaded once')
  const single = imports.mediaPlan({ ...listing, variants: [{ ...listing.variants[0], photos: [], videos: [] }] })
  assert.deepEqual(single.variants[0], { photos: ['p1', 'p2'], videos: ['v1'] }, 'a single variant without its own media takes the product\'s')
  // One store photo at two sizes is one photo.
  const img = id => size => `https://m.media-amazon.com/images/I/${id}._AC_${size}_.jpg`
  const sized = imports.mediaPlan({ ...listing, variants: [{ ...listing.variants[0], photos: [img('71a')('SX679'), img('92c')('SL1500'), img('71a')('SL1500')] }] })
  assert.deepEqual(sized.variants[0].photos, [img('71a')('SX679'), img('92c')('SL1500')])
  assert.equal(imports.photoKey('https://eg.jumia.is/unsafe/fit-in/680x680/filters:fill(white)/product/50/1/1.jpg?42'), 'jumia:/product/50/1/1.jpg')
  assert.equal(imports.mediaName('amazon', 'B0H8/QV?', 1, 'image/jpeg'), 'amazon-B0H8QV-2.jpg')
  const file = name => new File(['x'], name, { type: 'image/jpeg' })
  const draft = imports.importedDraft(listing, { product: { photos: [file('a.jpg')], videos: [] }, variants: [{ photos: [file('b.jpg')], videos: [] }, { photos: [], videos: [] }] })
  assert.equal(draft.product.name, 'Box'); assert.equal(draft.product.nameAr, ''); assert.equal(draft.product.brand, 'Homely')
  assert.deepEqual(draft.product.photos, [], 'the product keeps no photos: they are on its first variant')
  const [beige, blue] = draft.variants
  assert.equal(beige.colorName, 'بيج', 'the Arabic colour name when the store has one: the colour alone')
  assert.equal(beige.label, 'Large', "the store's other choices are the variant's label, never part of its colour name")
  assert.equal(beige.colorHex, '#D9C3A0'); assert.equal(beige.price, '299.00'); assert.equal(beige.quantity, '3')
  assert.deepEqual(beige.skus.map(row => [row.sku, row.merchantId, row.merchantName]), [['B1', 'm-1', 'Amazon']], "the variant's SKU belongs to the store's dealer")
  assert.equal(beige.descriptionEn, 'Fabric box', 'variants follow the product description')
  assert.equal(blue.colorName, 'Mist Blue'); assert.equal(blue.colorHex, ''); assert.equal(blue.colorNameEdited, true, 'the store name stays when a swatch is picked')
  assert.equal(blue.quantity, ''); assert.equal(blue.price, '')
  assert.ok(draft.nextKey > Math.max(...draft.variants.flatMap(v => [v.key, ...v.skus.map(row => row.key)])))
  assert.equal(draftLogic.isDraft(draft), true, 'an imported draft auto-saves like any other')
  assert.deepEqual(Object.keys(draftLogic.variantErrors(blue)).sort(), ['color', 'descriptionAr', 'photo', 'price', 'quantity'], 'what the store did not show is marked for the user')
  const page = read('app/pages/admin/productInventory.vue')
  assert.match(page, /productDraft\.loadImported\(draft, info\)\s*\n\s*inventory\.open\(\{ kind: 'add' \}\)/, 'an import opens Add product; it does not save')
  const dialog = read('app/components/ProductImportDialog.vue')
  assert.doesNotMatch(dialog, /createInventoryProduct|runSave/, 'the import dialog never creates the product')
  assert.match(dialog, /addDraftInUse\(\) && !await confirm\(/, 'an unsaved Add product draft is replaced only after the user confirms')
  assert.match(read('app/stores/productDraft.ts'), /function loadImported\(next: Draft, info: ImportInfo\) \{\s*\n\s*product\.value = null/)
}

// Page access: one rule per page (utils/access.ts) for the menu and AdminShell; pages that load data check it first.
{
  const access = await import('../app/utils/access.ts')
  const keys = ['dashboard', 'products', 'product-inventory', 'stock-in', 'received', 'stock-out', 'withdrawals', 'accounting', 'merchants', 'dealers', 'users']
  assert.deepEqual(access.PAGE_ACCESS.map(page => page.key), keys)
  const allowed = role => keys.filter(key => access.canOpenPage(key, role))
  assert.deepEqual(allowed('admin'), keys)
  assert.deepEqual(allowed('moderator'), ['dashboard', 'products', 'received', 'withdrawals'])
  assert.deepEqual(allowed('normal'), ['products'])
  const shell = read('app/components/AdminShell.vue')
  assert.match(shell, /if \(!canOpenPage\(props\.active, user\.value\?\.role\)\)/, 'AdminShell shows the access card from the same rule')
  assert.match(shell, /const link = \(key: PageKey, to: string, label: string, icon: Component\) => \(canOpenPage\(key, role\)/, 'the menu shows exactly the pages a role may open')
  assert.match(read('app/pages/admin/dashboard.vue'), /if \(!canViewDashboard\(user\?\.role\)\) return\n\s*void merchants\.load\(\)/, 'no dashboard request for a role that cannot see it')
  assert.match(read('app/pages/admin/accounting/index.vue'), /if \(await accountingAllowed\(\)\) await load\(\)/)
}
// Toasts: the app's own toaster; each toast is announced (status, or alert for an error) and closes on a JS timer
// (so it still closes under reduced motion, where CSS animations are switched off).
{
  const toaster = read('app/components/AppToaster.vue')
  assert.match(toaster, /:role="toast\.tone === 'error' \? 'alert' : 'status'"/)
  assert.match(toaster, /timer\.handle = setTimeout\(\(\) => close\(toast\.id\), timer\.left\)/)
  assert.match(toaster, /watch\(paused, now =>/, 'hovering or focusing the toasts pauses them')
  assert.doesNotMatch(read('app/app.vue'), /UToaster/)
  assert.doesNotMatch(read('app/composables/useActionToast.ts'), /useToast\(\)/)
}
// Motion: pointer effects and view transitions stay off under reduced motion.
{
  const motion = read('app/plugins/motion.client.ts')
  assert.equal((motion.match(/if \(reduced\.matches/g) || []).length, 2, 'spotlight and ripple both check reduced motion')
  assert.match(read('app/components/AppPreferencesControl.vue'), /const canAnimate = \(\) => 'startViewTransition' in document && !window\.matchMedia\('\(prefers-reduced-motion: reduce\)'\)\.matches/)
  assert.match(read('app/components/AdminShell.vue'), /prefers-reduced-motion: reduce\)'\)\.matches\) return\n\s*link\.style\.setProperty\('--glide'/)
}
// Accessibility: a tablist holds only tabs, a list keeps its list role, a plain span carries no aria-label.
assert.match(inventoryModal, /<div class="inv-tablist" role="tablist"/)
assert.doesNotMatch(read('app/components/MediaPicker.vue'), /<ul[^>]*role="tabpanel"/)
assert.doesNotMatch(read('app/components/AnimatedNumber.vue'), /aria-label/)

// Plain words: every failure a person sees says what happened and what to do, in the page's language (utils/friendlyError.ts).
{
  globalThis.document = { documentElement: { lang: 'ar' } }
  const { friendlyError } = await import('../app/utils/friendlyError.ts')
  const { messages } = await import('../app/i18n/messages.ts')
  const quiet = console.warn; console.warn = () => {}
  assert.equal(friendlyError(undefined, 'Cannot reach http://x: Failed to fetch'), messages.ar.err_network)
  assert.equal(friendlyError(401, 'Sign in required'), messages.ar.err_signedOut)
  assert.equal(friendlyError(403, 'Unsupported realtime command'), messages.ar.err_forbidden)
  assert.equal(friendlyError(409, 'A merchant with this name already exists.'), messages.ar.srv_merchantNameTaken)
  assert.equal(friendlyError(422, 'Invalid command payload: bad'), messages.ar.err_checkInput)
  assert.equal(friendlyError(500, 'Traceback …'), messages.ar.err_server)
  globalThis.document.documentElement.lang = 'en'
  assert.equal(friendlyError(400, 'Incorrect email or password'), messages.en.srv_wrongLogin)
  console.warn = quiet
  delete globalThis.document
  const jargon = /\b(HTTP|API|SQL|DDL|FIFO|FastAPI|localhost|payload|realtime|captcha|Cloudflare|GPT|batch(es)?)\b/i
  for (const lang of ['ar', 'en']) {
    const technical = Object.entries(messages[lang]).filter(([, text]) => jargon.test(text) && !/https:\/\//.test(text))
    assert.deepEqual(technical, [], `${lang}: texts a person sees use no technical words`)
  }
  assert.doesNotMatch(Object.values(messages.ar).join(' '), /(?<![؀-ۿ])(ال|ب|و|ل)?انواع/, 'أنواع keeps its hamza')
  assert.equal(messages.en.navProductInventory, 'Product inventory')
  for (const page of ['app/pages/login.vue', 'app/pages/register.vue']) assert.doesNotMatch(read(page), /error\.value = '[A-Z]/, `${page}: messages come from the translations`)
}

// Forms: what is wrong is written under its field in the page's language (useFieldErrors), never by the browser's own bubbles,
// and no save button is greyed out for an empty field, which would not say why.
{
  const forms = [
    'pages/login', 'pages/register', 'components/UserAccountDialog', 'pages/admin/merchants/index', 'components/CallRoomsPanel', 'pages/admin/stock-in',
    'pages/admin/stock-out', 'components/StoreImportForm', 'components/ProductImportDialog', 'components/accounting/ColumnMenu',
  ]
  for (const name of forms) {
    const form = read(`app/${name}.vue`)
    assert.match(form, /useFieldErrors\(/, `${name}: field errors`)
    assert.match(form, /<FieldError /, `${name}: the message under the field`)
    for (const [tag] of form.matchAll(/<form\b[^>]*>/g)) assert.match(tag, /novalidate/, `${name}: no browser bubbles`)
    for (const [tag] of form.matchAll(/<button\b[^>]*type="submit"[^>]*>/g)) assert.doesNotMatch(tag, /trim\(\)|\.length|!form\./, `${name}: the save button says what is missing`)
  }
}

// Sign-up and the Users page: +2 and Egypt's flag stand beside the number, outside the input, and are sent with it.
{
  assert.match(read('app/components/EgyptPhoneInput.vue'), /<EgyptFlag [^>]*\/>\{\{ EGYPT_CODE \}\}<\/span>\s*<input v-model="digits"/)
  const [register, account] = [read('app/pages/register.vue'), read('app/components/UserAccountDialog.vue')]
  for (const page of [register, account]) assert.match(page, /<EgyptPhoneInput /)
  assert.match(account, /if \(form\.phone !== savedMobile\) patch\.phone = EGYPT_CODE \+ form\.phone/, 'an untouched number is never rewritten')
  assert.match(register, /phone: EGYPT_CODE \+ phone\.value/)
}

// Import from your browser ("Send to AI Warehouse"): the bookmark reads only the store's own product pages, without the
// person's store cookies first, and talks only to AI Warehouse; AI Warehouse listens only to the three stores.
{
  const { bookmarkletHref, isStoreOrigin, storePageHelper } = await import('../app/utils/browserImport.ts')
  const helper = storePageHelper.toString()
  assert.match(helper, /url\.origin === location\.origin && PATHS\.some/, 'the bookmark fetches only same-site product pages')
  assert.match(helper, /credentials: request\.cookies \? ["']include["'] : ["']omit["']/, 'store cookies only when the API asks for them')
  assert.match(helper, /event\.origin !== APP/, 'the bookmark listens only to AI Warehouse')
  assert.match(helper, /postMessage\([^)]*, APP\)/, 'the bookmark writes only to AI Warehouse')
  assert.doesNotMatch(helper, /postMessage\([^)]*["']\*["']\)/)
  for (const origin of ['https://www.amazon.eg', 'https://www.noon.com', 'https://www.jumia.com.eg']) assert.ok(isStoreOrigin(origin), origin)
  for (const origin of ['http://www.amazon.eg', 'https://amazon.eg.evil.com', 'https://evil.com', 'null']) assert.ok(!isStoreOrigin(origin), origin)
  const href = bookmarkletHref('https://test.homepickeg.com', { connecting: 'a', reading: 'b', noAnswer: 'c' })
  assert.ok(href.startsWith('javascript:void%20') && decodeURIComponent(href).includes('"https://test.homepickeg.com"'))
  new Function(decodeURIComponent(href.slice('javascript:'.length))) // the bookmark is valid on its own
  for (const file of ['app/pages/admin/productInventory.vue', 'app/plugins/browser-import.client.ts']) assert.match(read(file), /isStoreOrigin\(event\.origin\)/, `${file}: only the stores`)
  assert.match(read('app/utils/browserImport.ts'), /event\.origin !== job\.origin \|\| event\.source !== job\.source/, 'pages only from the tab of this import')
  assert.match(read('backend/app/services/product_import/web.py'), /return self\._ask\(key, url, headers, cookies=False\)/)
  for (const name of fs.readdirSync(path.join(projectRoot, 'deploy/nginx'), { recursive: true }).filter(name => /\.(conf|template)$/.test(name))) {
    const file = path.join('deploy/nginx', name)
    assert.doesNotMatch(read(file), /Cross-Origin-Opener-Policy/i, `${file}: that header cuts the link between AI Warehouse and the store tab`)
  }
}

console.log('Frontend regression checks passed: type exports, API/logout behavior, internal-chat guards, read-only products, Add inventory rules (Pinia + pure logic), colour names, auto-save, accounting rules, import from link and from the browser, page access, toasts, motion and plain wording.')

// Add store: the import dialog's two choices; the store pages the bookmark may read; the preview answers the bookmark
// itself; Confirm only when nothing to save is red or yellow (the API decides: can_confirm); badges go when opened.
{
  const dialog = read('app/components/ProductImportDialog.vue')
  assert.match(dialog, /const mode = ref<'product' \| 'store'>\(props\.initialMode \?\? 'product'\)/, 'Add product stays the default choice')
  assert.match(dialog, /<StoreImportForm v-if="mode === 'store'"[\s\S]*<form v-else class="pi-body"/, 'Add product is unchanged under the second choice')
  const { storeLinkKind, fieldState } = await import('../app/utils/storeImport.ts')
  assert.equal(storeLinkKind('https://www.amazon.eg/s?me=A2WWYETF725FVC&language=en'), 'amazon')
  assert.equal(storeLinkKind('https://www.amazon.eg/-/en/s?k=box'), 'amazon')
  assert.equal(storeLinkKind('https://www.amazon.eg/dp/B0H8QVNW89'), null, 'a product is not a store')
  assert.equal(storeLinkKind('https://www.noon.com/egypt-en/p-86264/'), 'noon')
  assert.equal(storeLinkKind('https://www.noon.com/egypt-en/iphone/N70386260V/p/'), null)
  assert.equal(storeLinkKind('https://example.com/s'), null)
  const check = { check: { errors: { 'variants.v1.price': 'price_invalid' }, missing: ['product.name_ar'] } }
  assert.deepEqual(fieldState(check, 'variants.v1.price'), { state: 'error', reason: 'price_invalid' })
  assert.deepEqual(fieldState(check, 'product.name_ar'), { state: 'missing', reason: 'required' })
  assert.deepEqual(fieldState(check, 'product.name'), { state: null, reason: null })
  const helper = read('app/utils/browserImport.ts')
  assert.match(helper, /\/\^\(\\\/-\\\/\[a-z\]\{2\}\)\?\\\/s\\\/\?\$\//, "the bookmark reads Amazon's results pages")
  assert.match(read('app/plugins/browser-import.client.ts'), /path\.startsWith\('\/admin\/merchants\/dealers\/import-products-preview\/'\)\) return/, 'the preview page answers the bookmark itself')
  const preview = read('app/pages/admin/merchants/dealers/import-products-preview/[id].vue')
  assert.match(preview, /:disabled="!record\.can_confirm \|\| confirming"/, 'Confirm waits for the API to allow it')
  assert.match(preview, /<StoreImportBrowser v-if="record\.status === 'needs_browser'"/)
  assert.match(preview, /:src="src\(row\.photo\)"/, "an import's photos are on the API's server (apiUrl)")
  // merchants.vue is the parent of every Merchants page: it must only show the open one (an old Merchants page here hid Dealers).
  assert.match(read('app/pages/admin/merchants.vue'), /<template>\s*<NuxtPage \/>\s*<\/template>/)
  assert.match(read('app/pages/admin/merchants/index.vue'), /<AdminShell active="merchants"/)
  assert.match(read('app/components/StoreImportEditor.vue'), /:src="src\(photo\.src\)"/)
  assert.match(read('app/components/StoreImportEditor.vue'), /emit\('patch', itemId, patch\)/, 'an edit names the product it belongs to')
  assert.match(read('app/components/StoreImportEditor.vue'), /onBeforeUnmount\(\(\) => flushNow\(\)\)/, 'a waiting edit is sent when the editor closes')
  assert.match(read('app/components/StoreImportBrowser.vue'), /const job = shallowRef<BrowserJob \| null>\(null\)/, "the store tab's window is never made reactive")
  assert.match(read('app/components/StoreImportField.vue'), /sf-\$\{status\.state\}/, 'a field is red or yellow by its state')
  assert.match(read('app/components/ProductCatalogList.vue'), /void importBadges\.seen\(id\)/, 'opening a product clears its badges')
  assert.match(read('app/pages/admin/products.vue'), /watch\(detail, item => \{ if \(item\) void importBadges\.seen\(item\.product_id\) \}\)/)
  const shell = read('app/components/AdminShell.vue')
  assert.match(shell, /group\('merchants-group', t\('merchants'\), Store, \[\s*\n\s*\.\.\.link\('merchants'[\s\S]*\.\.\.link\('dealers', '\/admin\/merchants\/dealers'/)
  const { storeImportMessages } = await import('../app/i18n/storeImport.ts')
  assert.deepEqual(Object.keys(storeImportMessages.ar).sort(), Object.keys(storeImportMessages.en).sort(), 'Add store texts in both languages')
}
console.log('Store import checks passed: two import choices, store links, red/yellow fields, the bookmark, Confirm and badges.')

{
  // Phones: the menu starts closed (CSS, so from the first paint) and the menu button opens it; no hidden chart table widens a page.
  const shell = read('app/components/AdminShell.vue')
  assert.match(shell, /'mobile-open': phoneMenuOpen/)
  assert.match(shell, /@media\(max-width:680px\)\{[^\n]*\.admin-shell:not\(\.mobile-open\) \.admin-nav\{display:none\}/)
  assert.match(shell, /:aria-expanded="menuShown"/)
  assert.match(read('app/assets/css/main.css'), /html table\.vc-sr-only \{ table-layout:fixed !important; max-width:1px !important; \}/)
  assert.match(read('app/pages/admin/accounting/new.vue'), /\.ac-col-row \.ac-seg button \{ min-width: 0; padding-block: 4px; white-space: normal;/, 'the two-way choices wrap instead of overflowing')
  assert.match(read('app/assets/css/accounting.css'), /\.ac-seg button \{ flex: 1 1 0; min-width: 0; padding-block: 4px; white-space: normal;/, 'every two-way choice fits a phone')
  // Labels that may wrap sit in boxes that grow (min-height), never in a fixed height they spill out of.
  assert.match(shell, /\.admin-nav-link\{min-height:46px;line-height:1\.25;/)
  assert.match(shell, /html\[data-theme\] \.admin-nav-child\{min-height:40px;/)
  assert.doesNotMatch(shell, /\.admin-nav-link\{height:/)
  assert.match(read('app/pages/admin/dashboard.vue'), /\.analytics-presets\{display:flex;flex-wrap:wrap;[^}]*\}\.analytics-presets button\{min-height:33px;/)
  // Dealer rows: the phone rule hides the variants count (the old :last-of-type never matched, so the row wrapped).
  const dealer = read('app/pages/admin/merchants/dealers/[id].vue')
  assert.match(dealer, /\.dd-product > \.dd-num:nth-child\(3\) \{ display: none; \}/)
  assert.doesNotMatch(dealer, /dd-num:last-of-type/)
}
console.log('Phone layout checks passed: menu closed by default, no page wider than the screen.')

{
  // Store import: while no reader has started, the preview says so (not "Reading page 1"), in both languages.
  const preview = read('app/pages/admin/merchants/dealers/import-products-preview/[id].vue')
  assert.match(preview, /value\.progress\.starting\) return t\('siStarting'\)/)
  assert.equal((read('app/i18n/storeImport.ts').match(/siStarting:/g) || []).length, 2, 'siStarting in Arabic and English')
}
console.log('Store import start checks passed.')

{
  // Store import through the browser: several products at once, one lane each; "wait" while the others have the rest.
  const lanes = read('app/components/StoreImportBrowser.vue')
  assert.match(lanes, /const LANES = 3/)
  assert.match(lanes, /packBundle\(\{ target, pages: \[\.\.\.held\.values\(\)\], lane: name \}\)/)
  assert.match(lanes, /if \(answer\.wait\) \{/)
  assert.match(lanes, /if \(!read && failure === null && signal\.aborted\) return \/\/ the page was left/)
  assert.match(lanes, /read = true \/\/ the store is read: the lanes still waiting for work stop now/)
}
console.log('Store import browser lanes checks passed.')

{
  // Store import preview: the colour picker names the colour (as on Add / Edit product), the variant's store page is a
  // link, something to fix is red (plain while the person changes it), and the variant's fields fold in two groups.
  const editor = read('app/components/StoreImportEditor.vue')
  assert.match(editor, /variant\.color_name = change\.color_name = arabicColorName\(hex\)/)
  assert.match(editor, /@change="setColour\(variant, \(\$event\.target as HTMLInputElement\)\.value, true\)"/)
  assert.match(editor, /@update:model-value="setColourName\(variant, \$event\)"/)
  assert.match(editor, /<a v-if="storeLink\(variant\)" class="sv-link" :href="storeLink\(variant\)" target="_blank" rel="noopener noreferrer"/)
  assert.equal((editor.match(/<FoldSection/g) || []).length, 2, 'two fold groups per variant')
  assert.match(editor, /if \(groupIssues\(variant, group\)\) folds\.value\[foldId\(variant, group\)\] = true/)
  const field = read('app/components/StoreImportField.vue')
  assert.match(field, /@input="editing = true"/)
  assert.match(field, /watch\(\(\) => props\.item\.check, \(\) => \{ editing\.value = false \}\)/)
  assert.match(field, /html\[data-theme\] \.sf \.sf-note \{ font-size: 12px; font-weight: 700; color: var\(--danger\) !important; \}/)
  assert.match(field, /html\[data-theme\] \.sf-missing input, html\[data-theme\] \.sf-missing textarea \{ border-color: var\(--danger\) !important; \}/)
  assert.doesNotMatch(field, /\) :is\(input, textarea\)/, 'a trailing :is() hides the scoped mark')
  // Saved variants show the store page they came from; Reports & tools sends the ticked variants to the website.
  assert.match(read('app/components/ProductCatalogList.vue'), /<div v-if="storeLink\(batch\)">/)
  assert.match(read('app/components/ReportsToolsMenu.vue'), /@click="choose\('website'\)"/)
  assert.match(read('app/pages/admin/products.vue'), /@website="sendToWebsite"/)
}
console.log('Store import preview and Send to website checks passed.')

{
  // A colour name is only a colour: a store's other choices ("2" of "Number of Items") are the variant's label (and its
  // size / style), on Add product (import), the store import preview, and every list that names a variant.
  const imported = read('app/utils/productImport.ts')
  assert.match(imported, /return \(variant\.color_name_ar \|\| variant\.color_name \|\| ''\)\.slice\(0, 80\)/)
  assert.doesNotMatch(imported, /\[colour, options\]/)
  assert.match(imported, /label: \(item\.label \?\? item\.options \?\? ''\)\.slice\(0, 80\)/)
  assert.match(read('app/utils/variantLabel.ts'), /\[item\.color_name, item\.style, item\.size, item\.label\]/)
  assert.match(read('app/components/ProductInventoryModal.vue'), /<input v-model="variant\.label" maxlength="80"/)
  assert.match(read('app/utils/inventoryDraft.ts'), /label: optionalText\(v\.label\) \|\| null,/)
  assert.match(read('app/components/StoreImportEditor.vue'), /:path="`variants\.\$\{variant\.key\}\.label`"/)
}
console.log('Variant label checks passed.')

{
  // One logo: the icon files hold the same shape, are linked, and reach the server image.
  const mark = read('app/components/BrandMark.vue').match(/ d="([^"]+)"/)[1]
  assert.ok(read('public/favicon.svg').includes(` d="${mark}"`), 'the favicon is the logo')
  for (const file of ['favicon.ico', 'favicon.svg', 'apple-touch-icon.png']) {
    assert.ok(fs.existsSync(path.join(projectRoot, 'public', file)), `public/${file}`)
    assert.ok(read('nuxt.config.ts').includes(`href: '/${file}'`), `${file} is linked`)
  }
  assert.match(read('Dockerfile.frontend'), /^COPY public \.\/public$/m)
  assert.match(read('.dockerignore'), /^!public\/$/m)
  for (const file of ['app/components/AdminShell.vue', 'app/pages/assistant.vue', 'app/pages/login.vue', 'app/pages/register.vue']) {
    assert.match(read(file), /<BrandMark( large)? \/>/, `${file} shows the logo`)
  }
  // Product inventory: one view at a time, no tabs, and only an opened product counts as selected.
  const list = read('app/components/ProductCatalogList.vue')
  assert.doesNotMatch(list, /role="tab/)
  assert.match(list, /<Transition name="view-fade" mode="out-in" @enter="onViewEnter">\s*<div v-if="!opened \|\| !product" id="products-panel">/)
  assert.doesNotMatch(list, /\?\? products\.value\[0\]/)
}
console.log('Logo, icons and one-view inventory checks passed.')

{
  // Every main search that finds products has the small list with photos under it, fed by what the page itself finds.
  for (const file of ['components/ProductCatalogList', 'pages/admin/products', 'pages/admin/stock-in', 'pages/admin/stock-out', 'pages/admin/receivedFromMerchants', 'pages/admin/withdrawals', 'pages/admin/merchants/dealers/[id]']) {
    const page = read(`app/${file}.vue`)
    assert.match(page, /<SearchSuggest v-slot="\{ field \}"[^>]* v-model:query="search" :items="suggestions"/, file)
    assert.match(page, /<input v-model="search" v-bind="field"/, file)
    assert.match(page, /const suggestions = computed<EntityAutocompleteItem\[\]>[\s\S]{0,400}? photo: /, file)
  }
}
console.log('Search list checks passed.')

{
  // Nuxt imports these folders by name: a name exported by two files is a warning, and one of the two is ignored.
  const seen = new Map()
  for (const folder of ['app/composables', 'app/utils']) for (const file of fs.readdirSync(path.join(projectRoot, folder)).filter(name => name.endsWith('.ts'))) {
    for (const [, name] of read(`${folder}/${file}`).matchAll(/^export (?:async )?(?:const|let|function|class|enum|type|interface) (\w+)/gm)) {
      assert.ok([undefined, file].includes(seen.get(name)), `${name} is exported by ${seen.get(name)} and ${file}`)
      seen.set(name, file)
    }
  }
}
console.log('One name, one export check passed.')
