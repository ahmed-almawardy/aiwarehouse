/**
 * Pointer motion shared by the whole app (styles: premium.css, section 10). One listener each, on the document:
 * - a small cursor glow shares the spotlight's animation frame and never receives input;
 * - spotlight: a card lights up softly under the mouse (the card gets --mx / --my, the light is its ::after);
 * - ripple: a primary button sends a ripple out from the point where it was pressed.
 * All stay off under prefers-reduced-motion.
 */
export const SPOTLIGHT = '.metric-card, .analytics-kpi, .users-stats article, .ac-template, .inventory-value-item'
export const RIPPLE = '.add-product-button, .inv-primary, .pi-import, .so-primary, .so-withdraw, .analytics-apply, .ac-btn-primary'

export default defineNuxtPlugin((nuxtApp) => {
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)')
  const fine = window.matchMedia('(hover: hover) and (pointer: fine) and (not (forced-colors: active))')
  const controller = new AbortController()
  const listen = { passive: true, signal: controller.signal }
  let glow: HTMLDivElement | undefined
  let frame = 0
  let pointer: PointerEvent | null = null

  function hideGlow() {
    if (frame) cancelAnimationFrame(frame)
    frame = 0
    pointer = null
    if (glow && !glow.hidden) glow.hidden = true
  }

  document.addEventListener('pointerleave', hideGlow, listen)
  document.addEventListener('pointercancel', hideGlow, listen)
  document.addEventListener('visibilitychange', hideGlow, listen)
  document.addEventListener('keydown', hideGlow, listen)
  window.addEventListener('blur', hideGlow, listen)
  reduced.addEventListener('change', event => { if (event.matches) hideGlow() }, listen)
  fine.addEventListener('change', event => { if (!event.matches) hideGlow() }, listen)

  document.addEventListener('pointermove', (event) => {
    if (reduced.matches || event.pointerType !== 'mouse' || !fine.matches || event.buttons) return hideGlow()
    pointer = event
    frame ||= requestAnimationFrame(() => {
      frame = 0
      if (!pointer) return
      const { clientX, clientY, target } = pointer
      pointer = null
      const card = target instanceof Element ? target.closest<HTMLElement>(SPOTLIGHT) : null
      if (card) {
        const box = card.getBoundingClientRect()
        card.style.setProperty('--mx', `${clientX - box.left}px`)
        card.style.setProperty('--my', `${clientY - box.top}px`)
      }
      if (!glow) {
        glow = document.createElement('div')
        glow.className = 'motion-cursor'
        glow.setAttribute('aria-hidden', 'true')
        document.body.appendChild(glow)
      }
      glow.style.transform = `translate3d(${clientX}px, ${clientY}px, 0)`
      if (glow.hidden) glow.hidden = false
    })
  }, listen)

  document.addEventListener('pointerdown', (event) => {
    hideGlow()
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
  }, listen)

  function dispose() {
    controller.abort()
    hideGlow()
    glow?.remove()
  }
  nuxtApp.vueApp.onUnmount(dispose)
  import.meta.hot?.dispose(dispose)
})
