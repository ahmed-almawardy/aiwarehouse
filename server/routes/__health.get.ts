/**
 * Lightweight Nitro liveness endpoint.
 * Deliberately avoids rendering the Nuxt application or calling the API.
 */
export default defineEventHandler(() => ({
  status: 'ok',
  service: 'frontend',
}))
