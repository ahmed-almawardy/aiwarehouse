/** Accounting API (Admin and Dev): templates, their sheet of rows, uploads, Calc and the Excel downloads. */
import { ApiError } from '../utils/apiError'
import type { CalcSettings, ColumnType, MatchRule } from '../utils/accounting'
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
  invalid_rows: number
  missing_columns: string[]
  missing_required: string[]
  extra_columns: string[]
}
export interface CalcProduct {
  product_id: string
  name: string
  brand: string | null
  variants: string[]
  rows: number
  units: number
  revenue: string
  cost: string
  fees: string
  profit: string
  margin: string | null
  estimated_units: number
}
export interface CalcResult {
  template: string
  merchant: string
  cost_source: 'stock_in' | 'file'
  currency: string
  generated_at: string
  totals: { rows_used: number; units: number; revenue: string; cost: string; fees: string; profit: string; margin: string | null; estimated_units: number }
  products: CalcProduct[]
  excluded: { invalid_rows: number; unmatched_rows: number; ambiguous_rows: number; other_rows: number; total: number; rows: Array<{ number: number; reason: string }> }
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
    columnsFromFile: (upload: File) => api.request<{ columns: Array<Omit<AccountingColumn, 'id' | 'position'>> }>(`${base}/columns/from-file`, file(upload)),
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
    upload: (id: string, upload: File) => api.request<AccountingUploadSummary>(`${base}/templates/${id}/uploads`, file(upload)),
    calc: (id: string) => api.request<CalcResult>(`${base}/templates/${id}/calc`, { method: 'POST' }),
    /** Download the sheet (`export`) or the Calc result (`calc`) as an .xlsx file. */
    async download(id: string, kind: 'export' | 'calc', lang: string, fallbackName: string) {
      const response = await fetch(api.apiUrl(`${base}/templates/${id}/${kind}.xlsx?lang=${lang}`), { credentials: 'include', cache: 'no-store' })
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
