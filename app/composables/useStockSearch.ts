/**
 * Stock In / Stock Out search: the stock rows that still hold units and match the search (product, brand, SKU, merchant,
 * colour), shown as standalone results so a stock is found without opening its product and variant. Each result's
 * product is loaded too, so the page can act on it (Add stock / Withdraw) like on the product list.
 */
import { computed, reactive, ref } from 'vue'
import { useAdminApi, type AdminProduct, type MerchantReceipt, type ProductPropBatch } from './useAdminApi'

export const STOCK_HITS_PER_PAGE = 5

export function useStockSearch(options: { order?: 'asc' | 'desc' } = {}) {
  const api = useAdminApi()
  const rows = ref<MerchantReceipt[]>([])
  const total = ref(0)
  const page = ref(0)
  const loading = ref(false)
  const products = reactive<Record<string, AdminProduct>>({})
  let term = ''
  let request = 0

  const pages = computed(() => Math.max(1, Math.ceil(total.value / STOCK_HITS_PER_PAGE)))

  function clear() {
    request++
    term = ''
    rows.value = []
    total.value = 0
    page.value = 0
    loading.value = false
  }

  /** Search the open stock rows (a new term starts on page 1). A search failure just shows no standalone results:
   *  the product list below reports its own errors. */
  async function load(search: string, nextPage = 0): Promise<void> {
    const text = search.trim()
    if (!text) return clear()
    term = text
    const mine = ++request
    loading.value = true
    try {
      const result = await api.getReceipts({ search: text, openOnly: true, order: options.order, limit: STOCK_HITS_PER_PAGE, offset: nextPage * STOCK_HITS_PER_PAGE })
      if (mine !== request) return
      if (!result.items.length && nextPage > 0) return load(text, nextPage - 1) // the last row of this page was withdrawn
      const ids = [...new Set(result.items.map(row => row.product_id).filter((id): id is string => Boolean(id)))]
      const found = ids.length ? (await api.getProducts({ productIds: ids, limit: 100 })).items : []
      if (mine !== request) return
      for (const product of found) products[product.id] = product
      rows.value = result.items
      total.value = result.total
      page.value = nextPage
    } catch {
      if (mine !== request) return
      rows.value = []
      total.value = 0
    } finally {
      if (mine === request) loading.value = false
    }
  }

  /** Load again what is shown now (after a stock-in, a withdrawal or a catalogue change). */
  const reload = () => (term ? load(term, page.value) : Promise.resolve())

  const productById = (id: string): AdminProduct | undefined => products[id]
  const productOf = (row: MerchantReceipt): AdminProduct | undefined => (row.product_id ? productById(row.product_id) : undefined)
  const batchOf = (row: MerchantReceipt): ProductPropBatch | undefined => productOf(row)?.product_props.find(item => item.id === row.product_prop_id)

  return { rows, total, page, pages, loading, load, reload, clear, productById, productOf, batchOf }
}
