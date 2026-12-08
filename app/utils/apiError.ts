/**
 * An API failure (HTTP or realtime command) that keeps the machine-readable part of structured errors,
 * for example `{ code: 'duplicate_product', product_id }` when a product is added twice.
 */
export interface ApiIssue { loc: Array<string | number>; msg: string }

export class ApiError extends Error {
  readonly status?: number
  readonly code?: string
  readonly detail?: Record<string, unknown>
  /** Request validation problems (HTTP 422 list), each with the path of the input it is about. */
  readonly issues?: ApiIssue[]

  constructor(message: string, options: { status?: number; detail?: unknown } = {}) {
    super(message)
    this.name = 'ApiError'
    this.status = options.status
    if (Array.isArray(options.detail)) {
      this.issues = options.detail
        .filter(item => item && typeof item === 'object')
        .map(item => ({ loc: Array.isArray(item.loc) ? item.loc : [], msg: String(item.msg ?? '').replace(/^Value error, /, '') }))
    } else if (options.detail && typeof options.detail === 'object') {
      this.detail = options.detail as Record<string, unknown>
      this.code = typeof this.detail.code === 'string' ? this.detail.code : undefined
    }
  }
}
