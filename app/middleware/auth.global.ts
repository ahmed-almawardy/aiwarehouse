export default defineNuxtRouteMiddleware(async (to) => {
  if (to.path === '/login' || to.path === '/register') return

  // The root workspace is intentionally client-rendered during the SSR memory
  // investigation. Let the browser perform its normal cookie-authenticated
  // check after hydration instead of doing a second network hop during SSR.
  if (import.meta.server && to.path === '/') return

  const config = useRuntimeConfig()
  const base = import.meta.server
    ? String(config.apiInternalBase ?? '').replace(/\/$/, '')
    : String(config.public.apiBase ?? '').replace(/\/$/, '')

  try {
    await $fetch(`${base}/api/v1/auth/me`, {
      credentials: 'include',
      timeout: 8000,
      headers: import.meta.server ? useRequestHeaders(['cookie']) : undefined,
    })
  } catch {
    return navigateTo({ path: '/login', query: { next: to.fullPath } })
  }
})
