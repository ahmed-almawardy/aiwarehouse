/** Sign-up is for Egyptian mobiles: the page always shows +2 before the number and sends it with it. */
export const EGYPT_CODE = '+2'

/**
 * The 11 digits a person writes after the fixed +2 ("01012345678"), from anything typed, pasted or filled in by the
 * browser: "+20 101 234 5678", "0020101…", "101 234 5678" or Arabic digits.
 */
export function egyptianMobile(text: string): string {
  return text
    .replace(/[\u{660}-\u{669}\u{6f0}-\u{6f9}]/gu, digit => String(digit.charCodeAt(0) & 15)) // Arabic and Persian digits end in 0-9
    .replace(/\D/g, '')
    .replace(/^(?:00)?20?(?=0?1)/, '')
    .replace(/^1/, '01')
    .slice(0, 11)
}
/** 010, 011, 012 or 015 and eight more digits. */
export const isEgyptianMobile = (digits: string) => /^01[0125]\d{8}$/.test(digits)
