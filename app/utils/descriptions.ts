/**
 * Products and variants have two descriptions, `description_ar` and `description_en` (there is no single
 * `description`). Lists show the one in the interface language (the other when it is empty); detail views show both.
 */
export interface Described {
  description_ar?: string | null
  description_en?: string | null
}

/** The description in the interface language, or the other language when that one is empty ('' when both are). */
export function descriptionFor(item: Described | null | undefined, locale: string): string {
  const ar = (item?.description_ar || '').trim()
  const en = (item?.description_en || '').trim()
  return locale === 'ar' ? ar || en : en || ar
}

/** Both descriptions, Arabic first, one per line ('' when there are none). */
export function descriptionBoth(item: Described | null | undefined): string {
  return [item?.description_ar, item?.description_en].map(text => (text || '').trim()).filter(Boolean).join('\n')
}
