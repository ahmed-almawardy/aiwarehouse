/**
 * The Add/Edit product draft (Pinia, reactive): the product tab, its variants, merchant SKU rows, validation,
 * the "added twice" check and saving. Rules and payloads come from utils/inventoryDraft.ts (pure, unit-tested);
 * ProductInventoryModal renders this store and auto-saves `draft` to the device.
 */
import { defineStore } from 'pinia'
import { computed, reactive, shallowRef } from 'vue'
import { useAdminApi, type AdminProduct } from '~/composables/useAdminApi'
import { ApiError } from '~/utils/apiError'
import { arabicColorName } from '~/utils/arabicColors'
import {
  MAX_VARIANTS, createPayload, emptyPending, initialDraft, isDraft, newVariant, normalizeSku, photoProblem,
  productErrors, skuProblem, variantChanges, variantErrors, variantPayload, variantValues,
  type Draft, type FieldErrors, type SkuRow, type Variant,
} from '~/utils/inventoryDraft'
import { useMerchantsStore } from './merchants'

export const useProductDraftStore = defineStore('productDraft', () => {
  const api = useAdminApi()
  const merchants = useMerchantsStore()

  const draft = reactive<Draft>(initialDraft(null))
  /** The product being edited; null while adding a new one. */
  const product = shallowRef<AdminProduct | null>(null)
  const ui = reactive({
    showErrors: false,
    saving: false,
    /** i18n key, or a server message in `submitText`. */
    submitKey: '',
    submitText: '',
    skuErrors: {} as Record<number, string>,
    photoErrors: {} as Record<string, string>,
    /** Another product with the same name + brand: this one cannot be added twice. */
    duplicate: null as AdminProduct | null,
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

  function setSubmitError(key = '', text = '') {
    ui.submitKey = key
    ui.submitText = text
  }

  /** Start adding (null) or editing a product: a fresh draft and a clean form state. */
  function start(target: AdminProduct | null) {
    product.value = target
    Object.assign(draft, initialDraft(target))
    Object.assign(ui, { showErrors: false, saving: false, skuErrors: {}, photoErrors: {}, duplicate: null })
    setSubmitError()
  }

  /** Put back a draft restored from the device (throws for an incompatible one so auto-save drops it). */
  function replace(saved: unknown) {
    if (!isDraft(saved)) throw new Error('incompatible draft')
    Object.assign(draft, saved)
  }

  function addVariant() {
    if (draft.variants.length >= MAX_VARIANTS) return
    // The variant being edited stays in the list as a draft chip; a fresh one opens.
    const variant = newVariant(draft.nextKey++)
    draft.variants.push(variant)
    draft.active = variant.key
    ui.showErrors = false // a new, untouched variant is not "wrong" yet; errors show again on the next submit
    setSubmitError()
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

  /** Validate, then create (one transaction) or apply the edits. Returns the saved product, or null on failure. */
  async function submit(): Promise<{ product: AdminProduct; created: boolean } | null> {
    if (ui.saving) return null
    ui.showErrors = true
    setSubmitError()
    if (!draft.variants.length) return fail('invNeedVariant')
    if (ui.duplicate) return fail('invDuplicate', 'product')
    if (!productComplete.value) return fail('invFixErrors', 'product')
    const incomplete = draft.variants.find(v => !isComplete(v))
    if (incomplete) return fail('invFixErrors', incomplete.key)

    ui.saving = true
    try {
      const saved = isEdit.value ? await saveEdits() : await createProduct()
      return { product: saved, created: !isEdit.value }
    } catch (cause) {
      if (cause instanceof ApiError && cause.code === 'duplicate_product') {
        await checkDuplicate()
        return fail('invDuplicate', 'product')
      }
      setSubmitError('invSaveFailed', cause instanceof Error ? cause.message : '')
      return null
    } finally {
      ui.saving = false
    }
  }

  function fail(key: string, tab?: 'product' | number) {
    if (tab !== undefined) draft.active = tab
    setSubmitError(key)
    return null
  }

  async function createProduct() {
    const result = await api.createInventoryProduct(createPayload(draft), draft.product.photo!, draft.variants.map(v => v.photo!))
    return result.product
  }

  /** Product fields, changed variants, new variants, then photos. A created variant keeps its id at once, so a
   *  retry after a partial failure updates it instead of creating it twice. */
  async function saveEdits() {
    const productId = product.value!.id
    let latest = (await api.updateProduct(productId, {
      name: draft.product.name.trim(), brand: draft.product.brand.trim(), description: draft.product.description.trim(),
    })).product
    for (const variant of draft.variants) {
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
    if (draft.product.photo) {
      await api.uploadProductImage(productId, draft.product.photo)
      draft.product.photo = null
    }
    return latest
  }

  return {
    draft, product, ui, isEdit, draftKey, activeVariant, errors, productComplete, isComplete,
    start, replace, addVariant, removeVariant, confirmSku, openSkuRow, removeSku, cancelPending, setColor, setPhoto,
    checkDuplicate, submit,
  }
})
