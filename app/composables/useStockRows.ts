/**
 * Stock In / Stock Out: the page of variants shown for each product, and (with ``counts``, Stock out) how many open stock
 * rows each shown variant has: a variant with none (older stock) is withdrawn as a whole from its row. The stock rows
 * themselves are shown in the variant's pop-up (VariantStocksModal).
 */
import { reactive } from 'vue'
import { useAdminApi, type ProductPropBatch } from './useAdminApi'

export const VARIANTS_PER_PAGE = 5

export interface StockRowsCount { total: number; loading: boolean; failed: boolean }

export function useStockRows(options: { order?: 'asc' | 'desc'; counts?: boolean } = {}) {
  const api = useAdminApi()
  const rows = reactive<Record<string, StockRowsCount>>({})
  const variantPage = reactive<Record<string, number>>({})
  const variantDirection = reactive<Record<string, 'next' | 'prev'>>({})

  /** Count a variant's open stock rows (one row is enough to know). */
  async function load(propId: string): Promise<void> {
    rows[propId] = { total: 0, ...rows[propId], loading: true, failed: false }
    try {
      const result = await api.getReceipts({ productPropId: propId, openOnly: true, order: options.order, limit: 1, offset: 0 })
      rows[propId] = { total: result.total, loading: false, failed: false }
    } catch {
      rows[propId] = { ...rows[propId]!, loading: false, failed: true }
    }
  }

  /** The variants of a product on its current variant page. */
  function visibleVariants<T extends { id: string; product_props: ProductPropBatch[] }>(product: T): ProductPropBatch[] {
    const page = Math.min(variantPage[product.id] ?? 0, variantPages(product) - 1)
    return product.product_props.slice(page * VARIANTS_PER_PAGE, (page + 1) * VARIANTS_PER_PAGE)
  }
  const variantPages = (product: { product_props: ProductPropBatch[] }) => Math.max(1, Math.ceil(product.product_props.length / VARIANTS_PER_PAGE))

  /** Count the stock rows of every variant shown for a product (nothing to do without ``counts``). */
  const loadVisible = async (product: { id: string; product_props: ProductPropBatch[] }) => {
    if (options.counts) await Promise.all(visibleVariants(product).map(batch => load(batch.id)))
  }

  async function showVariantPage(product: { id: string; product_props: ProductPropBatch[] }, page: number) {
    variantDirection[product.id] = page < (variantPage[product.id] ?? 0) ? 'prev' : 'next'
    variantPage[product.id] = page
    await loadVisible(product)
  }

  return { rows, load, variantPage, variantDirection, visibleVariants, variantPages, loadVisible, showVariantPage }
}
