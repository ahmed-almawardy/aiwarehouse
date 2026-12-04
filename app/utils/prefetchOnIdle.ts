/**
 * Download a lazily-loaded chunk once the browser is idle, so it is already cached
 * when the user first opens the modal or view that needs it. Page load is not delayed.
 */
export function prefetchOnIdle(load: () => Promise<unknown>) {
  if (import.meta.server) return
  const run = () => { void load().catch(() => {}) }
  if ('requestIdleCallback' in window) window.requestIdleCallback(run, { timeout: 4000 })
  else setTimeout(run, 1500)
}
