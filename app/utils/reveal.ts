import type { Directive } from 'vue'

/**
 * v-reveal: content below the fold rises in once it scrolls into view.
 * Content already on screen is never hidden, and reduced-motion users see everything at once.
 * A block is revealed as soon as its top passes the lower edge of the screen, so jumping past it
 * (End key, anchor links) reveals it too. Styles: `.reveal` / `.is-revealed` in premium.css (section 7).
 */
const pending = new Set<HTMLElement>()
let frame = 0

function revealPassed() {
  frame = 0
  const line = window.innerHeight * 0.92
  for (const el of pending) {
    if (el.getBoundingClientRect().top >= line) continue
    el.classList.add('is-revealed')
    pending.delete(el)
  }
  if (!pending.size) stopListening()
}
const schedule = () => { if (!frame) frame = requestAnimationFrame(revealPassed) }
// Capture phase: the dashboard may scroll inside a container rather than the window.
function startListening() { window.addEventListener('scroll', schedule, { capture: true, passive: true }); window.addEventListener('resize', schedule, { passive: true }) }
function stopListening() { window.removeEventListener('scroll', schedule, { capture: true }); window.removeEventListener('resize', schedule) }

export const vReveal: Directive<HTMLElement> = {
  mounted(el) {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    if (el.getBoundingClientRect().top < window.innerHeight) return
    el.classList.add('reveal')
    if (!pending.size) startListening()
    pending.add(el)
  },
  unmounted(el) {
    pending.delete(el)
    if (!pending.size) stopListening()
  },
}
