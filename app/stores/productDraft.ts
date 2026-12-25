/**
 * The Add/Edit product draft (Pinia, reactive): the product tab, its variants, merchant SKU rows, validation,
 * the "added twice" check and saving. Rules and payloads come from utils/inventoryDraft.ts (pure, unit-tested);
 * ProductInventoryModal renders this store and auto-saves `draft` to the device.
 *
 * Saving does not keep the dialog open: validate() checks everything in the browser, detach() takes a copy of the
 * draft (a SaveJob) and the dialog closes; runSave(job) sends it. If the server rejects it, resume(job, cause) puts
 * the copy back with each server message under its input, and the page reopens the dialog.
 */
import { defineStore } from 'pinia'
import { computed, reactive, shallowRef, toRaw } from 'vue'
import { useAdminApi, type AdminProduct } from '~/composables/useAdminApi'
import { ApiError } from '~/utils/apiError'
import { arabicColorName } from '~/utils/arabicColors'
import {
  MAX_PHOTOS, MAX_VARIANTS, MAX_VIDEOS, categoryPayload, detailsPayload, productDetails, cloneDraft, createPayload, emptyPending, fieldValue, initialDraft, isDraft, markCreated, mediaFiles,
  newVariant, normalizeSku, photoProblem, placeServerErrors, productErrors, savedMedia, setProductDescription, skuProblem, variantChanges,
  optionalText, variantErrors, variantPayload, variantValues, videoProblem,
  type DescriptionField, type Draft, type DraftErrors, type MediaKind, type MediaOwner, type SaveProblem, type SavedMedia, type Scope,
  type SkuRow, type Variant,
} from '~/utils/inventoryDraft'
import { newNames, refuseAttributes } from '~/utils/features'
import { useMerchantsStore } from './merchants'

/** A submitted draft being saved after its dialog closed. */
export interface SaveJob {
  id: number
  /** The product being edited; null for a new one. */
  product: AdminProduct | null
  /** A copy of the draft: the dialog can close (or open another product) while this is sent. */
  draft: Draft
  name: string
  /** What was being saved when it failed (edit mode saves the product, then each variant). */
  step: Scope | null
  /** Created with "Send to website": once the product is saved the page sends it to the website. */
  sendToWebsite?: boolean
}
/** Where an imported draft came from and what the store page did not show (Add product opened from a link). */
export interface ImportInfo { store: string; url: string; skipped: string[]; notes: string[]; missingMedia: number }
/** A server message under one input; it disappears once the input's value changes. */
interface ServerError { text?: string; key?: string; value: string; values: string[] }
type ServerErrors = { product: Record<string, ServerError>; variants: Record<number, Record<string, ServerError>> }
const noServerErrors = (): ServerErrors => ({ product: {}, variants: {} })
let jobCount = 0

export const useProductDraftStore = defineStore('productDraft', () => {
  const api = useAdminApi()
  const merchants = useMerchantsStore()

  const draft = reactive<Draft>(initialDraft(null))
  /** The product being edited; null while adding a new one. */
  const product = shallowRef<AdminProduct | null>(null)
  const ui = reactive({
    showErrors: false,
    /** i18n key, or a server message in `submitText`. */
    submitKey: '',
    submitText: '',
    skuErrors: {} as Record<number, string>,
    photoErrors: {} as Record<string, string>,
    /** Another product with the same name + brand: this one cannot be added twice. */
    duplicate: null as AdminProduct | null,
    server: noServerErrors(),
    /** Set by resume(): the dialog opening next shows this draft as it is (no fresh start, no device restore). */
    resumed: false,
    /** Counts photos/videos deleted from the server while editing, so the page can refresh its list. */
    mediaChanged: 0,
    /** Set when the draft was imported from a store link (shown as a note at the top of the dialog). */
    imported: null as ImportInfo | null,
  })

  const isEdit = computed(() => product.value !== null)
  const draftKey = computed(() => (product.value ? `inventory.edit.${product.value.id}` : 'inventory.add'))
  const activeVariant = computed(() =>
    draft.active === 'product' ? null : draft.variants.find(v => v.key === draft.active) ?? null)
  const errors = computed(() => ({
    product: productErrors(draft.product),
    variants: Object.fromEntries(draft.variants.map(v => [v.key, variantErrors(v)])) as Record<number, DraftErrors>,
  }))
  const productComplete = computed(() => Object.keys(errors.value.product).length === 0)
  const isComplete = (v: Variant) => Object.keys(errors.value.variants[v.key] ?? {}).length === 0

  /** The server's message for an input, while the input still holds the value it was about. */
  function serverError(scope: Scope, field: string): ServerError | null {
    const entry = scope === 'product' ? ui.server.product[field] : ui.server.variants[scope]?.[field]
    return entry && entry.value === fieldValue(draft, scope, field) ? entry : null
  }
  const hasServerError = (scope: Scope) =>
    Object.keys(scope === 'product' ? ui.server.product : ui.server.variants[scope] ?? {}).some(field => serverError(scope, field))
  /** The tab needs attention: shown errors, a server error, or (product) a name + brand that already exists. */
  function scopeInvalid(scope: Scope) {
    if (hasServerError(scope)) return true
    if (scope === 'product') return Boolean(ui.duplicate) || (ui.showErrors && !productComplete.value)
    const variant = draft.variants.find(v => v.key === scope)
    // A variant left incomplete on another tab (an import, a restored draft) is always marked: it is what keeps
    // "Add variant" locked. The open one is marked once the user tries to save or add.
    return Boolean(variant && !isComplete(variant) && (ui.showErrors || variant.key !== draft.active))
  }
  /** The variants keeping "Add variant" locked: incomplete or with a server error, in tab order. */
  const blockingVariants = computed(() => draft.variants.filter(v => !isComplete(v) || hasServerError(v.key)))
  /** Why no variant can be added yet (i18n key): the product, then every variant, must be complete first. */
  const addVariantBlocker = computed(() => {
    if (ui.duplicate || !productComplete.value || hasServerError('product')) return 'invAddVariantLocked'
    if (draft.variants.some(v => !isComplete(v) || hasServerError(v.key))) return 'invAddVariantFinish'
    return ''
  })

  function setSubmitError(key = '', text = '') {
    ui.submitKey = key
    ui.submitText = text
  }

  /** Start adding (null) or editing a product: a fresh draft and a clean form state. */
  function start(target: AdminProduct | null) {
    product.value = target
    Object.assign(draft, initialDraft(target))
    // A saved colour name that is not the colour's own name was typed by a user: changing the colour keeps it.
    for (const variant of draft.variants) variant.colorNameEdited = Boolean(variant.colorName) && variant.colorName !== arabicColorName(variant.colorHex)
    Object.assign(ui, { showErrors: false, skuErrors: {}, photoErrors: {}, duplicate: null, server: noServerErrors(), resumed: false, imported: null })
    setSubmitError()
  }

  /** Open Add product with a draft imported from a store link: nothing is saved until the user creates it. What the
   *  store did not show is marked at once, so the user sees what is left to fill in. */
  function loadImported(next: Draft, info: ImportInfo) {
    product.value = null
    Object.assign(draft, next)
    Object.assign(ui, { showErrors: true, skuErrors: {}, photoErrors: {}, duplicate: null, server: noServerErrors(), resumed: true, imported: info })
    setSubmitError()
  }

  /** True once after resume(): the dialog keeps the resumed draft instead of starting fresh. */
  function takeResumed() {
    const resumed = ui.resumed
    ui.resumed = false
    return resumed
  }

  /** Put back a draft restored from the device (throws for an incompatible one so auto-save drops it). */
  function replace(saved: unknown) {
    if (!isDraft(saved)) throw new Error('incompatible draft')
    // Drafts created before Product Details must preserve any saved product values.
    Object.assign(draft, saved, { product: { ...productDetails(product.value), ...saved.product } })
  }

  /** Add a variant, or (product or a variant still incomplete) show what to finish first and return false. */
  function addVariant(): boolean {
    if (draft.variants.length >= MAX_VARIANTS) return false
    const blocker = addVariantBlocker.value
    if (blocker) {
      showWrong()
      const incomplete = draft.variants.find(v => !isComplete(v) || hasServerError(v.key))
      return fail(blocker, blocker === 'invAddVariantLocked' || !incomplete ? 'product' : incomplete.key)
    }
    // The variant being edited stays in the list as a draft chip; a new one opens, copied from the previous variant
    // (everything but its colour and merchants).
    const variant = newVariant(draft.nextKey++, draft.product, draft.variants.at(-1))
    draft.variants.push(variant)
    draft.active = variant.key
    ui.showErrors = false // a new, untouched variant is not "wrong" yet; errors show again on the next submit
    setSubmitError()
    return true
  }

  function removeVariant(variant: Variant) {
    if (variant.id) return // existing variants stay: the API has no variant delete
    const index = draft.variants.indexOf(variant)
    draft.variants.splice(index, 1)
    delete ui.skuErrors[variant.key]
    if (draft.active !== variant.key) return // another tab was open: it stays open
    const neighbour = draft.variants[Math.min(index, draft.variants.length - 1)]
    draft.active = neighbour ? neighbour.key : 'product'
  }

  function confirmSku(variant: Variant) {
    const pending = variant.pending
    if (!pending) return
    const merchant = merchants.byId(pending.merchantId)
    const problem = skuProblem(draft, pending, merchant !== null)
    if (problem || !merchant) {
      ui.skuErrors[variant.key] = problem
      return
    }
    variant.skus.push({ key: draft.nextKey++, sku: normalizeSku(pending.sku), merchantId: String(merchant.id), merchantName: merchant.name })
    variant.pending = null
    delete ui.skuErrors[variant.key]
  }

  const openSkuRow = (variant: Variant) => { variant.pending = emptyPending() }

  function removeSku(variant: Variant, row: SkuRow) {
    variant.skus.splice(variant.skus.indexOf(row), 1)
    if (!variant.skus.length) variant.pending ??= emptyPending()
  }

  function cancelPending(variant: Variant) {
    if (!variant.skus.length) return
    variant.pending = null
    delete ui.skuErrors[variant.key]
  }

  /** Choosing a colour with the colour picker names it (Arabic) unless the user typed a name of their own. */
  function setColor(variant: Variant, hex: string) {
    variant.colorHex = hex.toUpperCase()
    if (!variant.colorNameEdited || !variant.colorName.trim()) {
      variant.colorName = arabicColorName(hex)
      variant.colorNameEdited = false
    }
  }

  /** The colour name is editable, but only once a colour was picked: no colour, no name is kept with the variant. */
  function setColorName(variant: Variant, name: string) {
    if (!variant.colorHex) return
    variant.colorName = name
    variant.colorNameEdited = true
  }

  const ownerOf = (scope: Scope): MediaOwner | null =>
    scope === 'product' ? draft.product : draft.variants.find(v => v.key === scope) ?? null

  /** Add chosen photos or videos; a rejected one (type, size, too many) is skipped and its reason recorded under the input. */
  function addMedia(scope: Scope, kind: MediaKind, files: File[]): void {
    const owner = ownerOf(scope)
    if (!owner) return
    const list = mediaFiles(owner, kind)
    const limit = kind === 'photo' ? MAX_PHOTOS : MAX_VIDEOS
    let problem = ''
    for (const file of files) {
      const issue = kind === 'photo' ? photoProblem(file) : videoProblem(file)
      if (issue) { problem ||= issue; continue }
      if (list.some(item => item.name === file.name && item.size === file.size && item.lastModified === file.lastModified)) continue
      if (list.length + savedMedia(owner, kind).length >= limit) { problem ||= kind === 'photo' ? 'invPhotoLimit' : 'invVideoLimit'; break }
      list.push(file)
    }
    ui.photoErrors[`${scope}:${kind}`] = problem
  }

  /** Drop a chosen file that is not saved yet (returns it so its preview can be released). */
  function removePending(scope: Scope, kind: MediaKind, file: File): File | null {
    const list = ownerOf(scope) && mediaFiles(ownerOf(scope)!, kind)
    const index = list ? list.indexOf(file) : -1
    if (!list || index < 0) return null
    list.splice(index, 1)
    delete ui.photoErrors[`${scope}:${kind}`]
    return file
  }

  /** Delete a photo or video that is already saved (the caller asked the user to confirm first). */
  async function deleteSaved(scope: Scope, kind: MediaKind, media: SavedMedia): Promise<void> {
    const owner = ownerOf(scope)
    if (!owner || !product.value) return
    if (scope === 'product' && kind === 'photo') await api.deleteProductImage(product.value.id, media.id)
    else await api.deleteProductMedia(product.value.id, media.id)
    const list = savedMedia(owner, kind)
    list.splice(list.findIndex(item => item.id === media.id), 1)
    delete ui.photoErrors[`${scope}:${kind}`]
    ui.mediaChanged++
  }

  let identityRequest = 0
  /** A product description typed in one language, copied as it is typed to the variants that follow it. */
  const setDescription = (field: DescriptionField, text: string) => setProductDescription(draft, field, text)

  /** Ask the API whether another product already uses this name + brand (the server enforces it on save too). */
  async function checkDuplicate() {
    const name = draft.product.name.trim()
    const brand = draft.product.brand.trim() // optional: no brand matches products without one
    const request = ++identityRequest
    if (!name) {
      ui.duplicate = null
      return
    }
    try {
      const result = await api.findProductIdentity(name, brand, product.value?.id)
      if (request === identityRequest) ui.duplicate = result.product
    } catch {
      // offline or no permission: the save request still rejects a duplicate
    }
  }

  /** From now on every field says what is wrong with it (an attribute's box too, which waits for ✓ or this). */
  function showWrong() {
    ui.showErrors = true
    refuseAttributes(draft.product.attributes)
  }

  /** Check every field in the browser; on a problem show the errors on the first tab that has one. */
  function validate(): boolean {
    showWrong()
    setSubmitError()
    if (ui.duplicate) return fail('invDuplicate', 'product')
    if (!productComplete.value) return fail('invFixErrors', 'product')
    const incomplete = draft.variants.find(v => !isComplete(v))
    if (incomplete) return fail('invFixErrors', incomplete.key)
    if (!draft.variants.length) return fail('invNeedVariant', 'product')
    return true
  }

  function fail(key: string, tab?: Scope) {
    if (tab !== undefined) draft.active = tab
    setSubmitError(key)
    return false
  }

  /** "Send to website" (Add product only): there is a variant and nothing in the form is wrong, now or from the server. */
  const canSendToWebsite = computed(() => !isEdit.value
    && draft.variants.length > 0
    && productComplete.value
    && !ui.duplicate
    && !hasServerError('product')
    && draft.variants.every(v => isComplete(v) && !hasServerError(v.key)))
  /** Why "Send to website" is off (i18n key), or '' when it is on. */
  const sendToWebsiteBlocker = computed(() => {
    if (canSendToWebsite.value) return ''
    return draft.variants.length ? 'invSendFixErrors' : 'invSendNeedVariant'
  })

  /** The validated draft as a save job: from now on the dialog can close while the job is sent. */
  function detach(sendToWebsite = false): SaveJob {
    ui.server = noServerErrors()
    return { id: ++jobCount, product: product.value, draft: cloneDraft(toRaw(draft)), name: draft.product.name.trim(), step: null, ...(sendToWebsite ? { sendToWebsite } : {}) }
  }

  /** Create the product (one transaction) or apply the edits. Throws on failure; the job keeps what was saved. */
  async function runSave(job: SaveJob): Promise<{ product: AdminProduct; created: boolean }> {
    const created = !job.product // createProduct() turns the job into an edit once the product exists
    // Attributes are sent by id: a name typed for the first time is added to the list of names to get one.
    await Promise.all(newNames(job.draft.product.attributes).map(async text => { text.id = (await api.createDetailOption('attribute', text.name)).id }))
    const saved = job.product ? await saveEdits(job, job.product.id) : await createProduct(job)
    return { product: saved, created }
  }

  /** One request creates the product, its variants and every photo. Videos (optional) follow, one request each: once
   *  the product exists the job becomes an edit, so a failed video upload resumes without creating it twice. */
  async function createProduct(job: SaveJob) {
    const draft = job.draft
    const result = await api.createInventoryProduct(createPayload(draft), draft.variants.flatMap(v => v.photos))
    job.product = result.product
    markCreated(draft, result.product, result.created_batch_ids)
    return await sendVideos(job, result.product.id, result.product)
  }

  /** Upload the pending photos and videos of one owner (the product, or a variant with its id), one request each. A
   *  file leaves the draft only once it is saved, so a failure keeps exactly what is still to send. */
  async function sendMedia(job: SaveJob, productId: string, scope: Scope, owner: MediaOwner, batchId: string | undefined, latest: AdminProduct) {
    job.step = scope
    while (owner.photos.length) {
      const file = owner.photos[0]!
      if (batchId) {
        const sent = await api.uploadProductBatchImage(productId, batchId, file)
        if (sent.media) owner.savedPhotos.push({ id: sent.media.id, url: sent.media.url })
        if (sent.product) latest = sent.product
      } else {
        const sent = await api.uploadProductImage(productId, file)
        owner.savedPhotos.push({ id: sent.image_id, url: sent.url })
        if (sent.product) latest = sent.product
      }
      owner.photos.shift()
    }
    while (owner.videos.length) {
      const file = owner.videos[0]!
      const sent = batchId ? await api.uploadProductBatchVideo(productId, batchId, file) : await api.uploadProductVideo(productId, file)
      if (sent.media) owner.savedVideos.push({ id: sent.media.id, url: sent.media.url })
      if (sent.product) latest = sent.product
      owner.videos.shift()
    }
    return latest
  }

  /** The pending videos of every variant and then of the product. */
  async function sendVideos(job: SaveJob, productId: string, latest: AdminProduct) {
    for (const variant of job.draft.variants) {
      if (variant.videos.length) latest = await sendMedia(job, productId, variant.key, variant, variant.id, latest)
    }
    return latest // the product has no videos of its own: they belong to its variants
  }

  /** Product fields, changed variants, new variants, then photos. A created variant keeps its id at once, so a
   *  retry after a partial failure updates it instead of creating it twice. */
  async function saveEdits(job: SaveJob, productId: string) {
    const draft = job.draft
    job.step = 'product'
    let latest = (await api.updateProduct(productId, {
      name: draft.product.name.trim(), name_ar: draft.product.nameAr.trim(), brand: draft.product.brand.trim(),
      ...detailsPayload(draft.product), ...categoryPayload(draft.product), fn_sku: optionalText(draft.product.fnSku) || null,
      description_ar: draft.product.descriptionAr.trim(), description_en: draft.product.descriptionEn.trim(),
      ...(draft.product.status ? { status: draft.product.status } : {}),
    })).product
    for (const variant of draft.variants) {
      job.step = variant.key
      if (variant.id) {
        const changes = variantChanges(variant)
        if (Object.keys(changes).length) latest = (await api.updateProductProp(productId, variant.id, changes)).product
      } else {
        const created = await api.createProductProp(productId, variantPayload(variant))
        latest = created.product
        variant.id = created.product_prop.id
      }
      variant.original = variantValues(variant)
      if (variant.photos.length || variant.videos.length) latest = await sendMedia(job, productId, variant.key, variant, variant.id, latest)
    }
    job.step = 'product'
    return latest
  }

  /** A save failed: show the job's draft again with every server message under its input (or in the banner). */
  function resume(job: SaveJob, cause: unknown) {
    product.value = job.product
    Object.assign(draft, cloneDraft(job.draft))
    Object.assign(ui, { showErrors: true, skuErrors: {}, photoErrors: {}, duplicate: null, server: noServerErrors(), resumed: true })
    const problem: SaveProblem = cause instanceof ApiError
      ? { message: cause.message, code: cause.code, detail: cause.detail, issues: cause.issues }
      : { message: cause instanceof Error ? cause.message : String(cause ?? '') }
    const record = (scope: Scope, field: string, entry: Omit<ServerError, 'value'>) => {
      const target = scope === 'product' ? ui.server.product : (ui.server.variants[scope] ??= {})
      target[field] = { ...entry, value: fieldValue(draft, scope, field) }
    }
    if (problem.code === 'duplicate_product') {
      for (const field of ['name', 'brand']) record('product', field, { key: 'invDuplicateField', values: [] })
      void checkDuplicate() // fills ui.duplicate: the banner with a link to the existing product
      return fail('invDuplicate', 'product')
    }
    const { placed, banner } = placeServerErrors(draft, problem, job.step)
    for (const error of placed) record(error.scope, error.field, { text: error.text, key: error.key, values: error.values })
    draft.active = placed[0]?.scope ?? job.step ?? 'product'
    if (banner.length) setSubmitError('invSaveFailed', banner.join(' · '))
    else setSubmitError('invServerFixErrors')
    return false
  }

  return {
    draft, product, ui, isEdit, draftKey, activeVariant, errors, productComplete, isComplete, serverError, scopeInvalid, blockingVariants,
    addVariantBlocker, canSendToWebsite, sendToWebsiteBlocker, start, loadImported, takeResumed, replace, addVariant, removeVariant, confirmSku, openSkuRow, removeSku,
    cancelPending, setColor, setColorName, addMedia, removePending, deleteSaved, setDescription, checkDuplicate, validate, detach, runSave, resume,
  }
})
