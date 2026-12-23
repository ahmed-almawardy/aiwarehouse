/**
 * The bullets under a product's Arabic or English description (Add / Edit product), in the order they are shown. Pure
 * functions, used by DescriptionBullets.vue and the draft, unit-tested by scripts/check-frontend-regressions.mjs.
 */

/** A bullet is read-only in its place (`typing` null). While its input is open `typing` is what is in it; a new one has no `text` yet. */
export interface Bullet { key: number; text: string; typing: string | null }

/** The API's limits (backend: schemas/product.py). */
export const MAX_BULLETS = 200
export const MAX_BULLET_LENGTH = 1000

const tidy = (text: string) => text.split(/\s+/).filter(Boolean).join(' ')

export const readBullets = (texts?: string[] | null): Bullet[] =>
  (texts ?? []).map((text, index) => ({ key: index + 1, text, typing: null }))

/** What is saved. A bullet whose input is still open counts as typed; an empty one is left out. */
export const writeBullets = (bullets: Bullet[]): string[] =>
  bullets.map(bullet => tidy(bullet.typing ?? bullet.text)).filter(Boolean)

/** ✓: the typed text takes its place in the list. False when nothing was typed. */
export function confirmBullet(bullet: Bullet): boolean {
  const text = tidy(bullet.typing ?? '')
  if (text) Object.assign(bullet, { text, typing: null })
  return Boolean(text)
}

export const removeBullet = (bullets: Bullet[], bullet: Bullet) => { bullets.splice(bullets.indexOf(bullet), 1) }

/** Leave the input without ✓: the bullet is what it was before (a new one goes away). */
export function cancelBullet(bullets: Bullet[], bullet: Bullet) {
  if (bullet.text) bullet.typing = null
  else removeBullet(bullets, bullet)
}

/** "Add a bullet": an open input is settled first (✓ when it has text), then a new one opens at the end of the list. */
export function addBullet(bullets: Bullet[]) {
  for (const bullet of bullets.filter(item => item.typing !== null)) if (!confirmBullet(bullet)) cancelBullet(bullets, bullet)
  if (bullets.length < MAX_BULLETS) bullets.push({ key: Math.max(0, ...bullets.map(item => item.key)) + 1, text: '', typing: '' })
}
