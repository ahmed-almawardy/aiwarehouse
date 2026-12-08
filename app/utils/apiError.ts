/**
 * An API failure (HTTP or realtime command) that keeps the machine-readable part of structured errors,
 * for example `{ code: 'duplicate_product', product_id }` when a product is added twice.
 */
export class ApiError extends Error {
  readonly status?: number
  readonly code?: string
  readonly detail?: Record<string, unknown>

  constructor(message: string, options: { status?: number; detail?: unknown } = {}) {
    super(message)
    this.name = 'ApiError'
    this.status = options.status
    if (options.detail && typeof options.detail === 'object' && !Array.isArray(options.detail)) {
      this.detail = options.detail as Record<string, unknown>
      this.code = typeof this.detail.code === 'string' ? this.detail.code : undefined
    }
  }
}
