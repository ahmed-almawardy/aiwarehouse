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
  MAX_VARIANTS, cloneDraft, createPayload, emptyPending, fieldValue, initialDraft, isDraft, newVariant, normalizeSku,
  photoProblem, placeServerErrors, productErrors, skuProblem, variantChanges, variantErrors, variantPayload, variantValues,
  type Draft, type FieldErrors, type SaveProblem, type Scope, type SkuRow, type Variant,
} from '~/utils/inventoryDraft'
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
}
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
  })

  const isEdit = computed(() => product.value !== null)
  const draftKey = computed(() => (product.value ? `inventory.edit.${product.value.id}` : 'inventory.add'))
  const activeVariant = computed(() =>
    draft.active === 'product' ? null : draft.variants.find(v => v.key === draft.active) ?? null)
  const errors = computed(() => ({
    product: productErrors(draft.product),
    variants: Object.fromEntries(draft.variants.map(v => [v.key, variantErrors(v)])) as Record<number, FieldErrors>,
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
    return Boolean(variant && ui.showErrors && !isComplete(variant))
  }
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
    Object.assign(ui, { showErrors: false, skuErrors: {}, photoErrors: {}, duplicate: null, server: noServerErrors(), resumed: false })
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
    Object.assign(draft, saved)
  }

  /** Add a variant, or (product or a variant still incomplete) show what to finish first and return false. */
  function addVariant(): boolean {
    if (draft.variants.length >= MAX_VARIANTS) return false
    const blocker = addVariantBlocker.value
    if (blocker) {
      ui.showErrors = true
      const incomplete = draft.variants.find(v => !isComplete(v) || hasServerError(v.key))
      return fail(blocker, blocker === 'invAddVariantLocked' || !incomplete ? 'product' : incomplete.key)
    }
    // The variant being edited stays in the list as a draft chip; a fresh one opens.
    const variant = newVariant(draft.nextKey++)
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

  function setColor(variant: Variant, hex: string) {
    variant.colorHex = hex.toUpperCase()
    variant.colorName = arabicColorName(hex)
  }

  /** Accept a photo (returns the replaced file so its preview can be released) or record why it was rejected. */
  function setPhoto(target: { photo: File | null }, file: File, errorKey: string): File | null {
    const problem = photoProblem(file)
    ui.photoErrors[errorKey] = problem
    if (problem) return null
    const previous = target.photo
    target.photo = file
    return previous
  }

  let identityRequest = 0
  /** Ask the API whether another product already uses this name + brand (the server enforces it on save too). */
  async function checkDuplicate() {
    const name = draft.product.name.trim()
    const brand = draft.product.brand.trim()
    const request = ++identityRequest
    if (!name || !brand) {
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

  /** Check every field in the browser; on a problem show the errors on the first tab that has one. */
  function validate(): boolean {
    ui.showErrors = true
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

  /** The validated draft as a save job: from now on the dialog can close while the job is sent. */
  function detach(): SaveJob {
    ui.server = noServerErrors()
    return { id: ++jobCount, product: product.value, draft: cloneDraft(toRaw(draft)), name: draft.product.name.trim(), step: null }
  }

  /** Create the product (one transaction) or apply the edits. Throws on failure; the job keeps what was saved. */
  async function runSave(job: SaveJob): Promise<{ product: AdminProduct; created: boolean }> {
    const saved = job.product ? await saveEdits(job, job.product.id) : await createProduct(job.draft)
    return { product: saved, created: !job.product }
  }

  async function createProduct(draft: Draft) {
    const result = await api.createInventoryProduct(createPayload(draft), draft.product.photo!, draft.variants.map(v => v.photo!))
    return result.product
  }

  /** Product fields, changed variants, new variants, then photos. A created variant keeps its id at once, so a
   *  retry after a partial failure updates it instead of creating it twice. */
  async function saveEdits(job: SaveJob, productId: string) {
    const draft = job.draft
    job.step = 'product'
    let latest = (await api.updateProduct(productId, {
      name: draft.product.name.trim(), brand: draft.product.brand.trim(), description: draft.product.description.trim(),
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
      if (variant.photo) {
        await api.uploadProductBatchImage(productId, variant.id, variant.photo)
        variant.photo = null
      }
    }
    job.step = 'product'
    if (draft.product.photo) {
      await api.uploadProductImage(productId, draft.product.photo)
      draft.product.photo = null
    }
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
    draft, product, ui, isEdit, draftKey, activeVariant, errors, productComplete, isComplete, serverError, scopeInvalid,
    addVariantBlocker, start, takeResumed, replace, addVariant, removeVariant, confirmSku, openSkuRow, removeSku,
    cancelPending, setColor, setPhoto, checkDuplicate, validate, detach, runSave, resume,
  }
})
