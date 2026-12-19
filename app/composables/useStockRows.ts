/**
 * Stock In / Stock Out: the page of variants shown for each product (5 a page). A variant's stock rows, and adding to or
 * withdrawing from them, are in its pop-up (VariantStocksModal).
 */
import { reactive } from 'vue'
import type { ProductPropBatch } from './useAdminApi'

export const VARIANTS_PER_PAGE = 5

type WithVariants = { id: string; product_props: ProductPropBatch[] }

export function useStockRows() {
  const variantPage = reactive<Record<string, number>>({})
  const variantDirection = reactive<Record<string, 'next' | 'prev'>>({})

  const variantPages = (product: { product_props: ProductPropBatch[] }) => Math.max(1, Math.ceil(product.product_props.length / VARIANTS_PER_PAGE))
  /** The variants of a product on its current variant page. */
  function visibleVariants(product: WithVariants): ProductPropBatch[] {
    const page = Math.min(variantPage[product.id] ?? 0, variantPages(product) - 1)
    return product.product_props.slice(page * VARIANTS_PER_PAGE, (page + 1) * VARIANTS_PER_PAGE)
  }
  /** Show another page of a product's variants (the list slides the way the pager went). */
  function showVariantPage(product: WithVariants, page: number) {
    variantDirection[product.id] = page < (variantPage[product.id] ?? 0) ? 'prev' : 'next'
    variantPage[product.id] = page
  }

  return { variantPage, variantDirection, visibleVariants, variantPages, showVariantPage }
}
