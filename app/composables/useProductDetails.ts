import { defaultUnits } from '../utils/dimensions'
import { computed, ref, watch } from 'vue'
import { useAdminApi, type DetailOption, type AdminProduct } from './useAdminApi'
import { useAppPreferences } from './useAppPreferences'
import type { EntityAutocompleteItem } from '~/types/catalog'
import { categoryOf, OTHER_CATEGORY, type Draft } from '~/utils/inventoryDraft'

type Kind = 'manufacturer' | 'subcategory'
const GENERAL = 'General'
const normalize = (value: string) => value.trim().replace(/\s+/g, ' ').toLowerCase()

export function useProductDetails(draft: Draft, original?: AdminProduct | null) {
  const { locale, t } = useAppPreferences()
  const api = useAdminApi()
  const busy = ref<Kind | null>(null)
  const failure = ref<{ kind: Kind; message: string } | null>(null)
  const loading = ref(false)
  const loadFailed = ref(false)
  const units = ref(defaultUnits())
  /** The names of the attributes any product has: suggestions for the attributes' boxes. */
  const attributes = ref<DetailOption[]>([])
  const options = ref<Record<Kind | 'category', DetailOption[]>>({ category: [], manufacturer: [], subcategory: [] })
  const category = computed(() => categoryOf(draft.product))
  const categoryKey = computed(() => normalize(category.value))
  const item = (row: DetailOption, label = row.name): EntityAutocompleteItem => ({ id: row.id, label, photo: row.photo_url ? api.apiUrl(row.photo_url) : null })
  const inputs = computed(() => {
    const manufacturers = options.value.manufacturer.map(row => item(row))
    const subs = options.value.subcategory
      .filter(row => row.category_id === draft.product.categoryId)
      .map(row => item(row, row.name === GENERAL ? t('invGeneral') : row.name))
    // Resolve existing labels while loading, even if the lookup request fails.
    if (original?.manufacturer_id && original.manufacturer_name && !manufacturers.some(row => row.id === original.manufacturer_id))
      manufacturers.push({ id: original.manufacturer_id, label: original.manufacturer_name })
    if (original?.subcategory_id && original.subcategory_name && original.category_id === draft.product.categoryId
        && !subs.some(row => row.id === original.subcategory_id))
      subs.push({ id: original.subcategory_id, label: original.subcategory_name })
    // A brand-new category has no database row until the first selection or product save.
    if (category.value && !subs.some(row => row.label === t('invGeneral')))
      subs.unshift({ id: 'new-general', label: t('invGeneral') })
    const byName = (a: { label: string }, b: { label: string }) => a.label.localeCompare(b.label, locale.value)
    const names = attributes.value.map(row => ({ id: row.id, label: row.name }))
    const categories = options.value.category.map(row => item(row, row.name === OTHER_CATEGORY ? t('invCategoryOther') : row.name))
    return { category: categories.sort(byName), manufacturer: manufacturers.sort(byName), subcategory: subs.sort(byName), attribute: names.sort(byName) }
  })

  async function load() {
    loading.value = true
    loadFailed.value = false
    try {
      const result = await api.getProductCategories()
      units.value = result.units ?? defaultUnits()
      attributes.value = result.attributes ?? []
      options.value = { category: result.items, manufacturer: result.manufacturers ?? [], subcategory: result.subcategories ?? [] }
      findCategory()
    } catch {
      loadFailed.value = true
    } finally {
      loading.value = false
    }
  }

  /** The person writes and searches the category by its name; the product is saved with its id. Names differ by more than
   *  capitals in the table, so a name has one id, or none while it is a new one. */
  function findCategory() {
    const known = options.value.category.find(row => normalize(row.name) === categoryKey.value)
    if (known || options.value.category.length) draft.product.categoryId = known?.id ?? null
  }
  watch([() => draft.product, categoryKey], findCategory) // a restored draft, or an imported product, comes with the name
  /** What was written in the category field: its subcategory goes with a category that is no longer it. */
  function writeCategory(name: string) {
    const before = categoryKey.value
    draft.product.category = name
    if (before === categoryKey.value) return
    draft.product.categoryId = null
    findCategory()
    draft.product.subcategoryId = null
    if (failure.value?.kind === 'subcategory') failure.value = null
  }
  /** A new category, added to the table straight away (as a new subcategory is). */
  async function createCategory(text: string): Promise<EntityAutocompleteItem> {
    const option = await api.createDetailOption('category', text.trim().replace(/\s+/g, ' '))
    if (!options.value.category.some(row => row.id === option.id)) options.value.category.push(option)
    return item(option, option.name === OTHER_CATEGORY ? t('invCategoryOther') : option.name)
  }

  function select(kind: Kind, id?: string | null) {
    failure.value = null
    if (id === 'new-general') return create(kind, GENERAL)
    if (kind === 'manufacturer') draft.product.manufacturerId = id || null
    else draft.product.subcategoryId = id || null
  }

  async function create(kind: Kind, text: string) {
    const name = text.trim().replace(/\s+/g, ' ')
    if (busy.value || !name || (kind === 'subcategory' && !category.value)) return
    const product = draft.product
    const parent = kind === 'subcategory' ? category.value : undefined
    const parentId = draft.product.categoryId
    busy.value = kind
    failure.value = null
    try {
      const option = await api.createDetailOption(kind, name, !parent ? undefined : parentId ? { category_id: parentId } : { category: parent })
      if (option.category_id && !options.value.category.some(row => row.id === option.category_id)) // the first subcategory of a new category added both
        options.value.category.push({ id: option.category_id, name: option.category! })
      if (!options.value[kind].some(row => row.id === option.id)) options.value[kind].push(option)
      if (draft.product === product && (!parent || normalize(parent) === categoryKey.value)) {
        if (parent) findCategory()
        select(kind, option.id)
      }
    } catch (cause) {
      if (draft.product === product && (!parent || normalize(parent) === categoryKey.value))
        failure.value = { kind, message: cause instanceof Error ? cause.message : t('autocompleteCreateFailed') }
    } finally {
      busy.value = null
    }
  }
  return { units, inputs, load, loading, loadFailed, busy, failure, select, create, writeCategory, createCategory, categoryKey }
}
