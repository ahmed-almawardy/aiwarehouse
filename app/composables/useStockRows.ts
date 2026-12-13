/**
 * Stock In / Stock Out: each variant's stock rows that still hold units (a row withdrawn or sold to 0 is not listed),
 * newest first (oldest first with `order: 'asc'`), one page at a time; and the page of variants shown for each product.
 */
import { reactive } from 'vue'
import { useAdminApi, type MerchantReceipt, type ProductPropBatch } from './useAdminApi'

export const VARIANTS_PER_PAGE = 5
export const STOCK_ROWS_PER_PAGE = 5

export interface StockRowsPage {
  items: MerchantReceipt[]; total: number; remaining: number; page: number; loading: boolean; failed: boolean
  /** Which way the last page change went (the list slides that way). */
  direction: 'next' | 'prev'
  /** Rows whose remaining quantity just went down (their number flashes). */
  changed: string[]
}

export function useStockRows(options: { order?: 'asc' | 'desc' } = {}) {
  const api = useAdminApi()
  const rows = reactive<Record<string, StockRowsPage>>({})
  const variantPage = reactive<Record<string, number>>({})
  const variantDirection = reactive<Record<string, 'next' | 'prev'>>({})
  /** A variant's stock rows block can be folded away (open by default). */
  const collapsed = reactive<Record<string, boolean>>({})
  const toggleCollapsed = (propId: string) => { collapsed[propId] = !collapsed[propId] }

  /** Load one page of a variant's open stock rows (default: the page shown now). The shown page changes only
   *  once its rows are here, so the list slides from one full page to the next. */
  async function load(propId: string, page = rows[propId]?.page ?? 0): Promise<void> {
    const before = rows[propId]
    rows[propId] = { items: [], total: 0, remaining: 0, page, direction: 'next', changed: [], ...before, loading: true, failed: false }
    try {
      const result = await api.getReceipts({ productPropId: propId, openOnly: true, order: options.order, limit: STOCK_ROWS_PER_PAGE, offset: page * STOCK_ROWS_PER_PAGE })
      if (!result.items.length && page > 0) return load(propId, page - 1) // the last row of this page was withdrawn
      const shown = new Map((before?.page === page ? before.items : []).map(row => [row.id, row.remaining_quantity]))
      rows[propId] = {
        items: result.items, total: result.total, page, loading: false, failed: false,
        remaining: result.totals.reduce((sum, item) => sum + (item.remaining || 0), 0),
        direction: before && page < before.page ? 'prev' : 'next',
        changed: result.items.filter(row => (shown.get(row.id) ?? row.remaining_quantity) > row.remaining_quantity).map(row => row.id),
      }
    } catch {
      rows[propId] = { ...rows[propId]!, loading: false, failed: true }
    }
  }

  const pages = (propId: string) => Math.max(1, Math.ceil((rows[propId]?.total ?? 0) / STOCK_ROWS_PER_PAGE))

  /** The variants of a product on its current variant page. */
  function visibleVariants<T extends { id: string; product_props: ProductPropBatch[] }>(product: T): ProductPropBatch[] {
    const page = Math.min(variantPage[product.id] ?? 0, variantPages(product) - 1)
    return product.product_props.slice(page * VARIANTS_PER_PAGE, (page + 1) * VARIANTS_PER_PAGE)
  }
  const variantPages = (product: { product_props: ProductPropBatch[] }) => Math.max(1, Math.ceil(product.product_props.length / VARIANTS_PER_PAGE))

  /** Load the stock rows of every variant shown for a product. */
  const loadVisible = (product: { id: string; product_props: ProductPropBatch[] }) =>
    Promise.all(visibleVariants(product).map(batch => load(batch.id)))

  async function showVariantPage(product: { id: string; product_props: ProductPropBatch[] }, page: number) {
    variantDirection[product.id] = page < (variantPage[product.id] ?? 0) ? 'prev' : 'next'
    variantPage[product.id] = page
    await loadVisible(product)
  }

  return { rows, collapsed, toggleCollapsed, load, pages, variantPage, variantDirection, visibleVariants, variantPages, loadVisible, showVariantPage }
}
