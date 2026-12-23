import { defaultUnits } from '../utils/dimensions'
import { computed, ref } from 'vue'
import { useAdminApi, type DetailOption, type AdminProduct } from './useAdminApi'
import { useAppPreferences } from './useAppPreferences'
import { categoryOf, type Draft } from '~/utils/inventoryDraft'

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
  const options = ref<Record<Kind, DetailOption[]>>({ manufacturer: [], subcategory: [] })
  const category = computed(() => categoryOf(draft.product))
  const categoryKey = computed(() => normalize(category.value))
  const inputs = computed(() => {
    const manufacturers = options.value.manufacturer.map(row => ({ id: row.id, label: row.name }))
    const subs = options.value.subcategory
      .filter(row => normalize(row.category || '') === categoryKey.value)
      .map(row => ({ id: row.id, label: row.name === GENERAL ? t('invGeneral') : row.name }))
    // Resolve existing labels while loading, even if the lookup request fails.
    if (original?.manufacturer_id && original.manufacturer_name && !manufacturers.some(row => row.id === original.manufacturer_id))
      manufacturers.push({ id: original.manufacturer_id, label: original.manufacturer_name })
    if (original?.subcategory_id && original.subcategory_name && normalize(original.category || '') === categoryKey.value
        && !subs.some(row => row.id === original.subcategory_id))
      subs.push({ id: original.subcategory_id, label: original.subcategory_name })
    // A brand-new category has no database row until the first selection or product save.
    if (category.value && !subs.some(row => row.label === t('invGeneral')))
      subs.unshift({ id: 'new-general', label: t('invGeneral') })
    const byName = (a: { label: string }, b: { label: string }) => a.label.localeCompare(b.label, locale.value)
    const names = attributes.value.map(row => ({ id: row.id, label: row.name }))
    return { manufacturer: manufacturers.sort(byName), subcategory: subs.sort(byName), attribute: names.sort(byName) }
  })

  async function load() {
    loading.value = true
    loadFailed.value = false
    try {
      const result = await api.getProductCategories()
      units.value = result.units ?? defaultUnits()
      attributes.value = result.attributes ?? []
      options.value = { manufacturer: result.manufacturers ?? [], subcategory: result.subcategories ?? [] }
      return result.items.map(row => row.name)
    } catch {
      loadFailed.value = true
      return []
    } finally {
      loading.value = false
    }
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
    busy.value = kind
    failure.value = null
    try {
      const option = await api.createDetailOption(kind, name, parent)
      if (!options.value[kind].some(row => row.id === option.id)) options.value[kind].push(option)
      if (draft.product === product && (!parent || normalize(parent) === categoryKey.value)) select(kind, option.id)
    } catch (cause) {
      if (draft.product === product && (!parent || normalize(parent) === categoryKey.value))
        failure.value = { kind, message: cause instanceof Error ? cause.message : t('autocompleteCreateFailed') }
    } finally {
      busy.value = null
    }
  }
  return { units, inputs, load, loading, loadFailed, busy, failure, select, create, categoryKey }
}
