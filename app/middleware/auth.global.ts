import { ASSISTANT_PATH, PRODUCTS_PATH, canUseAssistant, landingPathFor, onlySeesProducts } from '../utils/access'

export default defineNuxtRouteMiddleware(async (to) => {
  if (to.path === '/login' || to.path === '/register') return

  // The assistant workspace is intentionally client-rendered during the SSR memory
  // investigation. Let the browser perform its normal cookie-authenticated
  // check after hydration instead of doing a second network hop during SSR.
  if (import.meta.server && to.path === ASSISTANT_PATH) return

  const config = useRuntimeConfig()
  const base = import.meta.server
    ? String(config.apiInternalBase ?? '').replace(/\/$/, '')
    : String(config.public.apiBase ?? '').replace(/\/$/, '')

  let me: { role?: string } | null = null
  try {
    me = await $fetch<{ role?: string }>(`${base}/api/v1/auth/me`, {
      credentials: 'include',
      timeout: 8000,
      headers: import.meta.server ? useRequestHeaders(['cookie']) : undefined,
    })
  } catch {
    return navigateTo({ path: '/login', query: { next: to.fullPath } })
  }

  if (onlySeesProducts(me?.role)) return to.path.replace(/\/$/, '') === PRODUCTS_PATH ? undefined : navigateTo(PRODUCTS_PATH, { replace: true })

  // "/" is the landing page: the dashboard (or the catalog for read-only roles).
  // Old assistant links ("/?conversation_id=…") keep working for roles that can use it.
  if (to.path === '/') {
    const conversationId = to.query.conversation_id
    if (typeof conversationId === 'string' && conversationId && canUseAssistant(me?.role)) {
      return navigateTo({ path: ASSISTANT_PATH, query: { conversation_id: conversationId } }, { replace: true })
    }
    return navigateTo(landingPathFor(me?.role), { replace: true })
  }
})
