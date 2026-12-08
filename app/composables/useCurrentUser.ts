/**
 * The signed-in user, shared app-wide through Nuxt `useState` (one request per page load instead of one per
 * component). `load()` reuses the cached user or the request already in flight; `load({ force: true })` refreshes
 * it (the shell does this on every navigation so role changes apply). `clear()` on sign-in/sign-out.
 */
import { computed } from 'vue'
import { useAdminApi, type AdminCurrentUser } from './useAdminApi'

let inflight: Promise<AdminCurrentUser> | null = null // browser only: never share a request between SSR users

export function useCurrentUser() {
  const user = useState<AdminCurrentUser | null>('aiwarehouse:current-user', () => null)
  const api = useAdminApi()

  /** The signed-in user; rejects like `getMe()` when nobody is signed in. */
  function load(options: { force?: boolean } = {}): Promise<AdminCurrentUser> {
    if (!options.force && user.value) return Promise.resolve(user.value)
    if (import.meta.client && inflight) return inflight
    const request = api.getMe().then(
      me => { user.value = me; return me },
      cause => { user.value = null; throw cause },
    ).finally(() => { if (inflight === request) inflight = null })
    if (import.meta.client) inflight = request
    return request
  }

  function clear() {
    user.value = null
    inflight = null
  }

  return { user, role: computed(() => user.value?.role ?? null), load, clear }
}
