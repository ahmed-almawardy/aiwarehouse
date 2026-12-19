/**
 * The "New" / "Updated" badges of products saved by a store import, for the signed-in person: loaded for the products
 * a page shows, and cleared for that person when they open a product (the API remembers when).
 */
import { ref } from 'vue'
import { useStoreImportApi, type BadgeKind, type ProductBadges } from './useStoreImportApi'

export function useImportBadges() {
  const api = useStoreImportApi()
  const badges = ref<ProductBadges>({})
  /** Products opened on this page: a badge answer still on its way never brings theirs back. */
  const opened = new Set<string>()
  let asked = ''

  async function load(productIds: string[]) {
    const ids = [...new Set(productIds)].filter(Boolean)
    asked = ids.join(',')
    if (!ids.length) { badges.value = {}; return }
    try {
      const found = await api.badges(ids)
      for (const id of opened) delete found[id]
      if (asked === ids.join(',')) badges.value = found
    } catch { /* no badges: never in the way of the page */ }
  }
  /** The person opened the product: its badges go (for them). Told to the API every time, as a product can be opened
   *  (a link to it) before its badges have loaded. */
  async function seen(productId: string) {
    opened.add(productId)
    if (badges.value[productId]) {
      const { [productId]: _gone, ...rest } = badges.value
      badges.value = rest
    }
    try { await api.seen(productId) } catch { /* shown again next time */ }
  }
  const productBadge = (productId: string): BadgeKind | null => badges.value[productId]?.kind ?? null
  const variantBadge = (productId: string, variantId: string): BadgeKind | null => badges.value[productId]?.variants[variantId] ?? null
  return { badges, load, seen, productBadge, variantBadge }
}
