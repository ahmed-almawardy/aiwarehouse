/**
 * "Send to AI Warehouse" (utils/browserImport.ts): when the bookmark on a store's product page calls an AI Warehouse tab
 * that shows another admin page, go to Product inventory, whose import dialog answers it (an Add store preview page answers
 * it itself).
 */
import { isStoreOrigin } from '~/utils/browserImport'

export default defineNuxtPlugin(() => {
  const router = useRouter()
  let going = 0
  window.addEventListener('message', event => {
    const path = router.currentRoute.value.path
    // Product inventory answers it, and so does an import's preview page (Add store reads the store through it).
    if (event.data?.type !== 'aiwh:hello' || !isStoreOrigin(event.origin) || !path.startsWith('/admin/') || path === '/admin/productInventory'
      || path.startsWith('/admin/merchants/dealers/import-products-preview/')) return
    if (Date.now() - going < 5000) return
    going = Date.now()
    void router.push('/admin/productInventory')
  })
})
