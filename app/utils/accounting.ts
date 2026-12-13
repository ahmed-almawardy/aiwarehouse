/**
 * Accounting rules shared by the template pages (pure, unit-tested by scripts/check-frontend-regressions.mjs):
 * the type a new column gets from its name, column letters, the new-template draft and its checks.
 * The API applies the same rules (backend/app/services/accounting_values.py).
 */
export const COLUMN_TYPES = ['string', 'integer', 'decimal', 'date', 'datetime', 'boolean'] as const
export type ColumnType = typeof COLUMN_TYPES[number]
export const MATCH_ATTRIBUTES = [
  'merchant_sku', 'barcode', 'product_name', 'brand', 'product_description', 'variant_color', 'variant_description',
  'any_sku', 'product_id', 'variant_id',
] as const
export type MatchAttribute = typeof MATCH_ATTRIBUTES[number]
export type CostSource = 'stock_in' | 'file'
export type AmountMode = 'unit' | 'total'
export const DEFAULT_TODAY = 'today'
export const DEFAULT_NOW = 'now'

export interface MatchRule { column: string; attribute: MatchAttribute }
export interface CalcSettings {
  cost_source: CostSource
  quantity: string | null
  revenue: string | null
  revenue_mode: AmountMode
  cost: string | null
  cost_mode: AmountMode
  fees: string | null
  date: string | null
}
export const CALC_ROLES = ['quantity', 'revenue', 'cost', 'fees', 'date'] as const

/** A column being written: `key` is a local id until the template is saved (then the column id). */
export interface DraftColumn {
  key: string
  name: string
  data_type: ColumnType
  required: boolean
  nullable: boolean
  default_value: string | null
  /** The user picked the type: typing the name no longer changes it. */
  typeChosen?: boolean
}
export interface TemplateDraft { name: string; columns: DraftColumn[]; match_rules: MatchRule[]; calc_settings: CalcSettings; nextKey: number }

const NOT_DATES = ['update', 'mandate', 'validate', 'candidate', 'accommodate', 'consolidate', 'liquidate', 'sedate']

/** "…date" -> date with today as default, "…datetime" -> datetime with now, anything else -> string.
 *  Arabic names starting with "تاريخ" are dates too. */
export function suggestColumn(name: string): { data_type: ColumnType; default_value: string | null } {
  const compact = (name || '').replace(/[\s_\-.]+/g, '').toLowerCase()
  if (compact.endsWith('datetime') || compact.endsWith('timestamp')) return { data_type: 'datetime', default_value: DEFAULT_NOW }
  if ((compact.endsWith('date') && !NOT_DATES.some(word => compact.endsWith(word))) || (name || '').trim().startsWith('تاريخ')) {
    return { data_type: 'date', default_value: DEFAULT_TODAY }
  }
  return { data_type: 'string', default_value: null }
}

/** A, B, …, Z, AA, AB … like a spreadsheet. */
export function columnLetter(index: number): string {
  let letters = ''
  for (let value = index + 1; value > 0; value = Math.floor((value - 1) / 26)) letters = String.fromCharCode(65 + ((value - 1) % 26)) + letters
  return letters
}

export const emptyCalcSettings = (): CalcSettings => ({
  cost_source: 'stock_in', quantity: null, revenue: null, revenue_mode: 'unit', cost: null, cost_mode: 'unit', fees: null, date: null,
})

export const emptyDraft = (): TemplateDraft => ({ name: '', columns: [], match_rules: [], calc_settings: emptyCalcSettings(), nextKey: 1 })

/** A new column: required and nullable, its type (and default) from its name. */
export function newColumn(draft: TemplateDraft, name = ''): DraftColumn {
  return { key: `c${draft.nextKey++}`, name, required: true, nullable: true, ...suggestColumn(name) }
}

/** Typing a column's name: until the user picks a type, the type follows the name. */
export function renameColumn(column: DraftColumn, name: string) {
  column.name = name
  if (!column.typeChosen) Object.assign(column, suggestColumn(name))
}

const names = (text: string) => text.trim().replace(/\s+/g, ' ').toLowerCase()

/** Column roles guessed from header names, for a template read from a sample file (the user can change them). */
export function guessRoles(columns: Array<{ key: string; name: string; data_type: ColumnType }>): Partial<CalcSettings> {
  const find = (...patterns: RegExp[]) => columns.find(column => patterns.some(pattern => pattern.test(names(column.name))))?.key ?? null
  return {
    quantity: find(/\b(qty|quantity|units?)\b/, /الكمية|كمية/),
    revenue: find(/\b(unit )?price\b/, /\b(total|amount|revenue|sales)\b/, /السعر|سعر|الإيراد|المبلغ/),
    cost: find(/\bcost\b/, /التكلفة|تكلفة/),
    fees: find(/\b(fees?|commission)\b/, /الرسوم|رسوم|عمولة/),
    date: columns.find(column => column.data_type === 'date' || column.data_type === 'datetime')?.key ?? null,
  }
}

/** What is wrong with the draft (i18n keys, by field), before the merchant popup opens. */
export function draftProblems(draft: TemplateDraft): Record<string, string> {
  const problems: Record<string, string> = {}
  if (!draft.name.trim()) problems.name = 'acFieldRequired'
  if (!draft.columns.length) problems.columns = 'acNeedColumn'
  const seen = new Map<string, number>()
  for (const column of draft.columns) seen.set(names(column.name), (seen.get(names(column.name)) ?? 0) + 1)
  for (const column of draft.columns) {
    if (!column.name.trim()) problems[`column:${column.key}`] = 'acFieldRequired'
    else if ((seen.get(names(column.name)) ?? 0) > 1) problems[`column:${column.key}`] = 'acColumnRepeated'
  }
  const keys = new Set(draft.columns.map(column => column.key))
  if (!draft.match_rules.length) problems.match_rules = 'acNeedMatchRule'
  draft.match_rules.forEach((rule, index) => { if (!keys.has(rule.column)) problems[`rule:${index}`] = 'acChooseColumn' })
  const calc = draft.calc_settings
  if (!calc.revenue || !keys.has(calc.revenue)) problems.revenue = 'acChooseColumn'
  if (calc.cost_source === 'file' && (!calc.cost || !keys.has(calc.cost))) problems.cost = 'acChooseColumn'
  for (const role of ['quantity', 'fees', 'date'] as const) if (calc[role] && !keys.has(calc[role]!)) problems[role] = 'acChooseColumn'
  return problems
}

/** The draft as the API's create payload (rules and roles point at column keys). */
export function templatePayload(draft: TemplateDraft, merchantId: string) {
  return {
    name: draft.name.trim(), merchant_id: merchantId,
    columns: draft.columns.map(({ key, name, data_type, required, nullable, default_value }) => ({ key, name: name.trim(), data_type, required, nullable, default_value })),
    match_rules: draft.match_rules, calc_settings: draft.calc_settings,
  }
}

export function isTemplateDraft(value: unknown): value is TemplateDraft {
  const draft = value as TemplateDraft
  return Boolean(draft && typeof draft.name === 'string' && Array.isArray(draft.columns) && Array.isArray(draft.match_rules) && draft.calc_settings)
}
