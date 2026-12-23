/** Accounting API (Admin and Dev): templates, their sheet of rows, uploads, Calc, linking a file's SKUs to variants,
 *  purchase prices, and the Excel downloads. */
import { ApiError } from '../utils/apiError'
import type { CalcSettings, ColumnType, FileColumn, MatchRule } from '../utils/accounting'
import { useAdminApi } from './useAdminApi'
import { friendlyError } from '../utils/friendlyError'

export interface AccountingColumn {
  id: string
  name: string
  data_type: ColumnType
  position: number
  required: boolean
  nullable: boolean
  default_value: string | null
}
export interface AccountingTemplate {
  id: string
  name: string
  merchant: { id: string; name: string | null; is_active: boolean }
  columns: AccountingColumn[]
  match_rules: MatchRule[]
  calc_settings: CalcSettings
  row_count: number
  upload_count: number
  created_at: string | null
  updated_at: string | null
}
export type CellProblem = 'missing_column' | 'value_required' | 'invalid_integer' | 'invalid_decimal' | 'invalid_date' | 'invalid_datetime' | 'invalid_boolean'
export interface AccountingRow { id: string; number: number | null; cells: Record<string, string>; problems: Record<string, CellProblem> }
export interface AccountingRowsPage {
  items: AccountingRow[]
  total: number
  row_total: number
  invalid_total: number
  limit: number
  offset: number
  has_more: boolean
}
export interface AccountingUploadSummary {
  upload_id: string
  filename: string
  imported: number
  skipped: number
  invalid_rows: number
  missing_columns: string[]
  missing_required: string[]
  extra_columns: string[]
}
/** What was sold and what is left of it: amounts are text with two decimals, and each row's arithmetic holds exactly. */
export interface CalcAmounts {
  units: number
  revenue: string
  fees: string
  net_sales: string
  /** What the units cost us (the total purchase), and one unit of them. */
  cost: string
  unit_cost: string | null
  commission: string
  tax: string
  net_after: string
  profit: string
  /** The profit as % of the purchase, and of the sales. */
  profit_rate: string | null
  margin: string | null
  estimated_units: number
}
/** The purchase price beside a product or one of its variants. price_check: why to look at it; price_locked: why it cannot
 *  be typed here: it is the file's, it changed over the months shown, or the product's SKUs have different ones. */
export interface CalcPrice {
  price_source: 'typed' | 'stock_in' | 'mixed' | 'file'
  price_check: 'missing' | 'store' | 'high' | null
  price_locked: 'file' | 'months' | 'skus' | null
}
export interface CalcLine extends CalcAmounts, CalcPrice { prop_ids: string[]; variant: string; skus: string[]; rows: number }
export interface CalcProduct extends CalcAmounts, CalcPrice {
  product_id: string
  name: string
  name_ar: string | null
  brand: string | null
  category: string | null
  variants: string[]
  skus: string[]
  rows: number
  lines: CalcLine[]
}
export interface UnlinkedSku { sku: string; label: string; rows: number; units: number; revenue: string; fees: string; net_sales: string }
export interface CalcResult {
  template: string
  merchant: string
  cost_source: 'stock_in' | 'file'
  currency: string
  generated_at: string
  month: string | null
  months: Array<{ month: string; rows: number }>
  commission_rate: number
  tax_rate: number
  totals: CalcAmounts & { rows_used: number }
  products: CalcProduct[]
  fee_columns: Array<{ name: string; amount: string }>
  file_total: { name: string; amount: string; difference: string } | null
  charges: Array<{ label: string; rows: number; amount: string }>
  charges_total: string
  profit_after_charges: string
  transfers: { rows: number; amount: string }
  /** SKUs of the file that no product has (the largest sales first, at most 500 of `unlinked_total`), with their rows. */
  unlinked: UnlinkedSku[]
  unlinked_total: number
  unlinked_rows: number
  unlinked_net: string
  can_link: boolean
  /** The column rows are matched by (the SKU); `excluded.empty_rows` have nothing in it. */
  item_column: string
  excluded: {
    invalid_rows: number; unmatched_rows: number; empty_rows: number; ambiguous_rows: number; undated_rows: number; other_rows: number; total: number
    rows: Array<{ number: number; reason: string }>
  }
}
/** A variant a SKU of the file could be. */
export interface LinkOption {
  prop_id: string
  product_id: string
  name: string
  name_ar: string | null
  variant: string
  color_hex: string | null
  photo_url: string | null
  source_url: string | null
  asin: string | null
  skus: string[]
  match: number
}
export interface LinkedSku { sku: string; prop_id: string; name: string; name_ar: string | null; variant: string }
export interface ListingsResult {
  listings: number
  linked: number
  already: number
  unknown: Array<{ sku: string; asin: string; label: string }>
  unknown_total: number
  conflicts: Array<{ sku: string; asin: string; label: string }>
  conflicts_total: number
}
export type ColumnPatch = Partial<Pick<AccountingColumn, 'name' | 'data_type' | 'required' | 'nullable' | 'default_value' | 'position'>> & { clear_default?: boolean }

export function useAccountingApi() {
  const api = useAdminApi()
  const base = '/api/v1/accounting'
  const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) })
  const file = (upload: File) => { const form = new FormData(); form.append('file', upload); return { method: 'POST', body: form } }

  return {
    listTemplates: (params: { search?: string; limit?: number; offset?: number }) => {
      const query = new URLSearchParams({ limit: String(params.limit ?? 12), offset: String(params.offset ?? 0), ...(params.search ? { search: params.search } : {}) })
      return api.request<{ items: AccountingTemplate[]; total: number; limit: number; offset: number; has_more: boolean }>(`${base}/templates?${query}`)
    },
    createTemplate: (payload: unknown) => api.request<AccountingTemplate>(`${base}/templates`, json('POST', payload)),
    columnsFromFile: (upload: File) => api.request<{ columns: FileColumn[]; rows: number }>(`${base}/columns/from-file`, file(upload)),
    getTemplate: (id: string) => api.request<AccountingTemplate>(`${base}/templates/${id}`),
    updateTemplate: (id: string, payload: { name?: string; merchant_id?: string; match_rules?: MatchRule[]; calc_settings?: CalcSettings }) =>
      api.request<AccountingTemplate>(`${base}/templates/${id}`, json('PATCH', payload)),
    deleteTemplate: (id: string) => api.request<unknown>(`${base}/templates/${id}`, { method: 'DELETE' }),
    addColumn: (id: string, column: { name: string; data_type: ColumnType; required: boolean; nullable: boolean; default_value: string | null }) =>
      api.request<AccountingTemplate>(`${base}/templates/${id}/columns`, json('POST', column)),
    updateColumn: (id: string, columnId: string, patch: ColumnPatch) => api.request<AccountingTemplate>(`${base}/templates/${id}/columns/${columnId}`, json('PATCH', patch)),
    deleteColumn: (id: string, columnId: string) => api.request<AccountingTemplate>(`${base}/templates/${id}/columns/${columnId}`, { method: 'DELETE' }),
    getRows: (id: string, params: { limit: number; offset: number; onlyInvalid?: boolean }) =>
      api.request<AccountingRowsPage>(`${base}/templates/${id}/rows?limit=${params.limit}&offset=${params.offset}${params.onlyInvalid ? '&only_invalid=true' : ''}`),
    addRow: (id: string) => api.request<AccountingRow>(`${base}/templates/${id}/rows`, { method: 'POST' }),
    updateRow: (id: string, rowId: string, cells: Record<string, string>) => api.request<AccountingRow>(`${base}/templates/${id}/rows/${rowId}`, json('PATCH', { cells })),
    deleteRows: (id: string, ids: string[]) => api.request<{ deleted: number }>(`${base}/templates/${id}/rows/delete`, json('POST', { ids })),
    /** Add a file's rows. `ask`: fails with the reason `rows_repeated` when the sheet has some of them already. */
    upload: (id: string, upload: File, repeated: 'ask' | 'add' | 'skip') =>
      api.request<AccountingUploadSummary>(`${base}/templates/${id}/uploads?repeated=${repeated}`, file(upload)),
    calc: (id: string, month: string | null = null) => api.request<CalcResult>(`${base}/templates/${id}/calc${month ? `?month=${month}` : ''}`, { method: 'POST' }),
    linkOptions: (id: string, params: { sku: string; label: string; search?: string }) =>
      api.request<{ items: LinkOption[] }>(`${base}/templates/${id}/link-options?${new URLSearchParams({ sku: params.sku.slice(0, 100), label: params.label.slice(0, 300), ...(params.search ? { search: params.search } : {}) })}`),
    linkSku: (id: string, sku: string, propId: string) => api.request<LinkedSku>(`${base}/templates/${id}/links`, json('POST', { sku, prop_id: propId })),
    unlinkSku: (id: string, sku: string) => api.request<unknown>(`${base}/templates/${id}/links?${new URLSearchParams({ sku })}`, { method: 'DELETE' }),
    linkListings: (id: string, upload: File) => api.request<ListingsResult>(`${base}/templates/${id}/links/from-file`, file(upload)),
    /** What one unit of these variants costs us: from that month on, or always (no month). Null: the Stock In price again. */
    setPurchasePrice: (propIds: string[], price: string | null, month: string | null) =>
      api.request<unknown>(`${base}/purchase-prices`, json('POST', { prop_ids: propIds, price, month })),
    /** Download the sheet (`export`) or the Calc result (`calc`, of one month or all) as an .xlsx file. */
    async download(id: string, kind: 'export' | 'calc', lang: string, fallbackName: string, month: string | null = null) {
      const response = await fetch(api.apiUrl(`${base}/templates/${id}/${kind}.xlsx?lang=${lang}${month ? `&month=${month}` : ''}`), { credentials: 'include', cache: 'no-store' })
      if (!response.ok) {
        const body = await response.json().catch(() => ({}))
        const detail = body?.detail
        throw new ApiError(friendlyError(response.status, typeof detail === 'string' ? detail : detail?.message || `Download failed (${response.status})`), { status: response.status, detail })
      }
      const name = decodeURIComponent(/filename\*=UTF-8''([^;]+)/.exec(response.headers.get('content-disposition') || '')?.[1] || fallbackName)
      const url = URL.createObjectURL(await response.blob())
      const link = Object.assign(document.createElement('a'), { href: url, download: name })
      document.body.append(link)
      link.click()
      link.remove()
      setTimeout(() => URL.revokeObjectURL(url), 10_000)
    },
  }
}
