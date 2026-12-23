/**
 * Accounting rules shared by the template pages (pure, unit-tested by scripts/check-frontend-regressions.mjs):
 * the type a new column gets from its name, column letters, the new-template draft and its checks, and which columns
 * of a merchant's file hold the sales, the fees, the date …
 * The API applies the same rules (backend/app/services/accounting_values.py).
 */
import { latinDigits } from './digits'

export const COLUMN_TYPES = ['string', 'integer', 'decimal', 'date', 'datetime', 'boolean'] as const
export type ColumnType = typeof COLUMN_TYPES[number]
export const MATCH_ATTRIBUTES = [
  'any_sku', 'merchant_sku', 'asin', 'barcode', 'product_name', 'brand', 'product_description', 'variant_color', 'variant_description',
  'product_id', 'variant_id',
] as const
export type MatchAttribute = typeof MATCH_ATTRIBUTES[number]
export type CostSource = 'stock_in' | 'file'
export type AmountMode = 'unit' | 'total'
/** How fees count: always taken, or with the sign they have in the file (-29.64 taken, 6.67 given back). */
export type FeesMode = 'deduct' | 'signed'
/** What the file pickers offer (the API reads the same). */
export const FILE_TYPES = '.xlsx,.csv,.txt,.tsv,text/csv,text/plain,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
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
  fees: string[]
  fees_mode: FeesMode
  date: string | null
  type: string | null
  total: string | null
  /** % of the net sales. */
  commission: number
  /** % of the net sales less the purchase. */
  tax: number
}
/** The settings that hold one column each (the fees are a list). */
export const COLUMN_ROLES = ['quantity', 'revenue', 'cost', 'date', 'type', 'total'] as const
export type ColumnRole = typeof COLUMN_ROLES[number]

/** A column of a sample file, as POST /columns/from-file describes it. */
export interface FileColumn {
  name: string
  data_type: ColumnType
  required: boolean
  nullable: boolean
  default_value: string | null
  samples: string[]
  selected: boolean
  negative: boolean
}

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

const NOT_DATES = ['update', 'mandate', 'validate', 'candidate', 'accommodate', 'consolidate', 'liquidate']

/** "…date" -> date with today as default, "…datetime" -> datetime with now, anything else -> string.
 *  Arabic names starting with "تاريخ" are dates too. */
export function suggestColumn(name: string): { data_type: ColumnType; default_value: string | null } {
  const words = (name || '').split(/[\s_\-./]+|(?<=[a-z])(?=[A-Z])/).filter(Boolean).map(word => word.toLowerCase())
  const compact = words.join('')
  if (compact.endsWith('datetime') || compact.endsWith('timestamp')) return { data_type: 'datetime', default_value: DEFAULT_NOW }
  const last = words.at(-1) ?? '' // "Pickup date" and "Purchase date" are dates, "Last update" is not
  if ((last.endsWith('date') && !NOT_DATES.some(word => last.endsWith(word))) || (name || '').trim().startsWith('تاريخ')) {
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
  cost_source: 'stock_in', quantity: null, revenue: null, revenue_mode: 'unit', cost: null, cost_mode: 'unit', fees: [], fees_mode: 'deduct',
  date: null, type: null, total: null, commission: 0, tax: 0,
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

/** A name as plain words, for the guesses below: "product-sales" reads like "Product sales". */
const words = (text: string) => names(text.replace(/[_\-./]+/g, ' '))
const FEES = /\b(fees?|commissions?)\b|رسوم|عمولة/
/** Beside the fees, what else a report adds to or takes from a sale: credits, rebates, shipping, tax … (numbers only). */
const ADJUSTMENTS = /\b(credits?|rebates?|charges?|discounts?|promotions?|promotional|shipping|tax|vat|other|withheld)\b|خصم|شحن|ضريبة/

/** "{count} rows of {name}" with its values put in, as they are (a name can hold a "$"). */
export const fillText = (text: string, values: Record<string, string>) => text.replace(/\{(\w+)\}/g, (whole, name: string) => values[name] ?? whole)

/** A typed price as the API takes it: "1,250.5" and "EGP 1250,5" are "1250.5". Null when nothing is typed, undefined when
 *  it is no price. */
export function parsePrice(text: string): string | null | undefined {
  const value = latinDigits(text).replace(/\s|EGP|LE|جنيه|ج\.?م\.?/gi, '')
  if (!value) return null
  const plain = (value.includes('.') ? value : value.replace(/,(\d{1,2})$/, '.$1')).replace(/,/g, '').replace(/\.$/, '')
  return /^\d{1,10}(\.\d{1,2})?$/.test(plain) ? plain : undefined
}

/** Column roles guessed from header names (and from a file's amounts: `negative`), for a template read from a sample
 *  file. The user can change them. Earlier patterns win: "product sales" before "price", "total" last. */
export function guessRoles(columns: Array<{ key: string; name: string; data_type: ColumnType; negative?: boolean }>): Partial<CalcSettings> {
  const amounts = columns.filter(column => !['date', 'datetime', 'boolean'].includes(column.data_type))
  const find = (from: typeof columns, ...patterns: RegExp[]) => {
    for (const pattern of patterns) { const found = from.find(column => pattern.test(words(column.name))); if (found) return found }
    return null
  }
  const quantity = find(amounts, /\b(qty|quantity)\b|كمية/, /^(?!.*\b(price|cost|amount|value|sales|revenue|fees?)\b).*\bunits?\b/) // "Unit price" is none
  const revenue = find(amounts.filter(column => column !== quantity), /\bproduct sales\b/, /\bprice\b|سعر/, /\b(sales|revenue)\b|إيراد|مبيعات/, /\b(amount|total)\b|المبلغ|إجمالي/)
  const cost = find(amounts, /\bcost\b/, /تكلفة/)
  const total = find(amounts.filter(column => column !== revenue), /^(total|net|net (total|proceeds|amount))$/, /^(ال)?(إجمالي|اجمالي|صافي)$/)
  const fees = amounts.filter(column => ![quantity, revenue, cost, total].includes(column)
    && (FEES.test(words(column.name)) || (['integer', 'decimal'].includes(column.data_type) && ADJUSTMENTS.test(words(column.name)))))
  return {
    quantity: quantity?.key ?? null,
    revenue: revenue?.key ?? null,
    revenue_mode: revenue && !/\bprice\b|سعر/.test(words(revenue.name)) ? 'total' : 'unit',
    cost: cost?.key ?? null,
    fees: fees.map(column => column.key),
    fees_mode: fees.some(column => column.negative) ? 'signed' : 'deduct',
    date: columns.find(column => column.data_type === 'date' || column.data_type === 'datetime')?.key ?? null,
    type: find(columns.filter(column => column.data_type === 'string'), /^(transaction )?type$/, /^نوع( العملية| المعاملة)?$/)?.key ?? null,
    total: fees.length ? total?.key ?? null : null,
  }
}

/** Fill the roles still empty from the guess (a mode only with the column it belongs to). */
export function applyGuess(calc: CalcSettings, guessed: Partial<CalcSettings>): CalcSettings {
  const filled = { ...calc }
  if (!calc.revenue && guessed.revenue) filled.revenue_mode = guessed.revenue_mode ?? calc.revenue_mode
  if (!calc.fees.length && guessed.fees?.length) Object.assign(filled, { fees: guessed.fees, fees_mode: guessed.fees_mode ?? calc.fees_mode })
  for (const role of COLUMN_ROLES) filled[role] = calc[role] || guessed[role] || null
  return filled
}

/** The first matching rule of a template read from a file: its SKU, else its ASIN, barcode or product name. */
export function guessRule(columns: Array<{ key: string; name: string }>): MatchRule | null {
  const rules: Array<[RegExp, MatchAttribute]> = [[/\b(sku|msku)\b/, 'any_sku'], [/\basin\d?\b/, 'asin'], [/\b(barcode|ean|upc|gtin)\b|باركود/, 'barcode'],
    [/\b(product|item)( name)?$|^(name|title)$|المنتج|الصنف/, 'product_name']]
  for (const [pattern, attribute] of rules) {
    const column = columns.find(item => pattern.test(words(item.name)))
    if (column) return { column: column.key, attribute }
  }
  return null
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
  for (const role of ['quantity', 'date', 'type', 'total'] as const) if (calc[role] && !keys.has(calc[role]!)) problems[role] = 'acChooseColumn'
  const used = [calc.quantity, calc.revenue, calc.total, calc.cost_source === 'file' ? calc.cost : null]
  if (calc.fees.some(key => !keys.has(key))) problems.fees = 'acChooseColumn'
  else if (calc.fees.some(key => used.includes(key))) problems.fees = 'acFeeRepeated' // it would count twice
  for (const rate of ['commission', 'tax'] as const) if (!(calc[rate] >= 0 && calc[rate] <= 100)) problems[rate] = 'acPercentRange'
  return problems
}

/** A column is gone: its matching rules and roles go with it. */
export function forgetColumn(draft: Pick<TemplateDraft, 'match_rules' | 'calc_settings'>, key: string) {
  draft.match_rules = draft.match_rules.filter(rule => rule.column !== key)
  const calc = draft.calc_settings
  calc.fees = calc.fees.filter(fee => fee !== key)
  for (const role of COLUMN_ROLES) if (calc[role] === key) calc[role] = null
}

/** The draft as the API's create payload (rules and roles point at column keys). */
export function templatePayload(draft: TemplateDraft, merchantId: string) {
  return {
    name: draft.name.trim(), merchant_id: merchantId,
    columns: draft.columns.map(({ key, name, data_type, required, nullable, default_value }) => ({ key, name: name.trim(), data_type, required, nullable, default_value })),
    match_rules: draft.match_rules, calc_settings: draft.calc_settings,
  }
}

/** A draft kept on this device, with the settings added since it was saved (there used to be one fees column); null when
 *  it is no draft. */
export function restoredDraft(value: unknown): TemplateDraft | null {
  const draft = value as TemplateDraft | null
  if (!draft || typeof draft.name !== 'string' || !Array.isArray(draft.columns) || !Array.isArray(draft.match_rules) || !draft.calc_settings) return null
  const fees = draft.calc_settings.fees as unknown
  return { ...draft, calc_settings: { ...emptyCalcSettings(), ...draft.calc_settings, fees: Array.isArray(fees) ? fees : fees ? [String(fees)] : [] } }
}
