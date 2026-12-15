/**
 * Pointer motion shared by the whole app (styles: premium.css, section 10). One listener each, on the document:
 * - spotlight: a card lights up softly under the mouse (the card gets --mx / --my, the light is its ::after);
 * - ripple: a primary button sends a ripple out from the point where it was pressed.
 * Both stay off under prefers-reduced-motion.
 */
export const SPOTLIGHT = '.metric-card, .analytics-kpi, .users-stats article, .ac-template, .inventory-value-item'
export const RIPPLE = '.add-product-button, .inv-primary, .pi-import, .so-primary, .so-withdraw, .analytics-apply, .ac-btn-primary'

export default defineNuxtPlugin(() => {
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)')
  let frame = 0
  let pointer: PointerEvent | null = null

  document.addEventListener('pointermove', (event) => {
    if (reduced.matches || event.pointerType !== 'mouse') return
    pointer = event
    frame ||= requestAnimationFrame(() => {
      frame = 0
      const card = (pointer?.target as Element | null)?.closest?.(SPOTLIGHT) as HTMLElement | null
      if (!card || !pointer) return
      const box = card.getBoundingClientRect()
      card.style.setProperty('--mx', `${pointer.clientX - box.left}px`)
      card.style.setProperty('--my', `${pointer.clientY - box.top}px`)
    })
  }, { passive: true })

  document.addEventListener('pointerdown', (event) => {
    if (reduced.matches || event.button !== 0) return
    const button = (event.target as Element | null)?.closest?.(RIPPLE) as HTMLElement | null
    if (!button || button.matches(':disabled, [aria-disabled="true"]')) return
    const box = button.getBoundingClientRect()
    const size = Math.hypot(box.width, box.height) * 2
    const ripple = document.createElement('span')
    ripple.className = 'motion-ripple'
    ripple.setAttribute('aria-hidden', 'true')
    Object.assign(ripple.style, {
      width: `${size}px`, height: `${size}px`,
      left: `${event.clientX - box.left - size / 2}px`, top: `${event.clientY - box.top - size / 2}px`,
    })
    button.appendChild(ripple)
    const remove = () => ripple.remove()
    ripple.addEventListener('animationend', remove, { once: true })
    setTimeout(remove, 900) // in case the animation never ends (tab hidden)
  }, { passive: true })
})
