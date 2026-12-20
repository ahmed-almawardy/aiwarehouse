export const groups = ['product', 'packaging'] as const
export const axes = ['length', 'width', 'height', 'weight'] as const
export const packagingTypes = ['Carton Box', 'Plastic Bag', 'Gift Box', 'Shrink Wrap', 'Other'] as const
export type Group = typeof groups[number]
export type Measure = `${Group}_${typeof axes[number]}`
export type UnitOptions = Record<'length' | 'weight', string[]>
export const measurements = groups.flatMap(group => axes.map(axis => `${group}_${axis}` as Measure))
export const unitKey = (field: Measure) => `${field}_unit` as const
export const unitKind = (field: Measure) => field.endsWith('_weight') ? 'weight' : 'length'
export const defaultUnits = (): UnitOptions => ({ length: ['cm', 'meter'], weight: ['grams', 'kilos'] })
export const dimensionKeys = [...measurements.flatMap(k => [k, unitKey(k)]), 'units_per_carton', 'packaging_type', 'fragile'] as const
export type Dimensions = Partial<Record<Measure | ReturnType<typeof unitKey>, string | null>> & {
  units_per_carton?: number | null
  packaging_type?: typeof packagingTypes[number] | null
  fragile?: boolean | null
}
export type DimensionDraft = Omit<Dimensions, 'units_per_carton'> & { units_per_carton?: string }

export function readDimensions(data?: Dimensions | null): DimensionDraft {
  const fields: DimensionDraft = {}
  for (const k of measurements) {
    if (data?.[k] != null) {
      fields[k] = String(data[k])
      fields[unitKey(k)] = data[unitKey(k)]
    }
  }
  if (data?.units_per_carton != null) fields.units_per_carton = String(data.units_per_carton)
  if (data?.packaging_type != null) fields.packaging_type = data.packaging_type
  if (data?.fragile != null) fields.fragile = data.fragile
  return fields
}

export function writeDimensions(fields: DimensionDraft): Dimensions {
  const result: Dimensions = {}
  for (const k of measurements) {
    if (fields[k] === undefined) continue
    result[k] = fields[k]?.trim() || null
    result[unitKey(k)] = result[k] ? fields[unitKey(k)]?.trim() || null : null
  }
  if (fields.units_per_carton !== undefined) result.units_per_carton = fields.units_per_carton ? Number(fields.units_per_carton) : null
  if (fields.packaging_type !== undefined) result.packaging_type = fields.packaging_type || null
  if (fields.fragile !== undefined) result.fragile = fields.fragile
  return result
}

export const isMeasurement = (value: string) => /^(?:\d{1,12}(?:\.\d{1,6})?|\.\d{1,6})$/.test(value) && Number(value) > 0
export function dimensionErrors(fields: DimensionDraft) {
  const errors: Record<string, string> = {}
  for (const k of measurements) {
    const value = fields[k]?.trim()
    if (!value) continue
    if (!isMeasurement(value)) errors[k] = 'dimPositive'
    else if (!fields[unitKey(k)]?.trim()) errors[unitKey(k)] = 'dimChooseUnit'
  }
  const count = fields.units_per_carton
  if (count && (!/^\d+$/.test(count) || Number(count) <= 0 || Number(count) > 2147483647)) errors.units_per_carton = 'dimWhole'
  return errors
}
