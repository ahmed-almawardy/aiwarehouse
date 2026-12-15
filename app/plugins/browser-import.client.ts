/**
 * "Send to AI Warehouse" (utils/browserImport.ts): when the bookmark on a store's product page calls an AI Warehouse tab
 * that shows another admin page, go to Product inventory, whose import dialog answers it.
 */
import { isStoreOrigin } from '~/utils/browserImport'

export default defineNuxtPlugin(() => {
  const router = useRouter()
  let going = 0
  window.addEventListener('message', event => {
    const path = router.currentRoute.value.path
    if (event.data?.type !== 'aiwh:hello' || !isStoreOrigin(event.origin) || !path.startsWith('/admin/') || path === '/admin/productInventory') return
    if (Date.now() - going < 5000) return
    going = Date.now()
    void router.push('/admin/productInventory')
  })
})
