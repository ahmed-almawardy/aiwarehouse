/**
 * Numbers and dates are shown in English digits (0-9) in every language, Arabic included.
 * `latinDigits` rewrites Arabic-Indic / Persian digits (and their decimal and thousands separators) in text written by
 * the AI assistant. It never translates anything and is not used on what people typed themselves.
 * (Written with char codes: the app source itself must hold no Arabic-Indic digit, see check-frontend-regressions.)
 */
const ARABIC_INDIC_ZERO = 0x0660
const PERSIAN_ZERO = 0x06f0
const ARABIC_DECIMAL = 0x066b
const ARABIC_THOUSANDS = 0x066c

function latinChar(char: string): string {
  const code = char.charCodeAt(0)
  if (code === ARABIC_DECIMAL) return '.'
  if (code === ARABIC_THOUSANDS) return ','
  if (code >= ARABIC_INDIC_ZERO && code <= ARABIC_INDIC_ZERO + 9) return String(code - ARABIC_INDIC_ZERO)
  if (code >= PERSIAN_ZERO && code <= PERSIAN_ZERO + 9) return String(code - PERSIAN_ZERO)
  return char
}

export const latinDigits = (text: string | null | undefined): string => (text || '').replace(/[^\x00-\x7f]/g, latinChar)
