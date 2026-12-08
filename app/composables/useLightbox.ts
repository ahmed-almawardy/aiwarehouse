/**
 * Photo lightbox shared by the whole app (one viewer, mounted in app.vue).
 * Open it with `v-lightbox` on an <img> (see plugins/lightbox.ts) or call `open()` directly.
 */
export interface LightboxImage { src: string; alt?: string }

export function useLightbox() {
  const state = useState<{ items: LightboxImage[]; index: number } | null>('lightbox', () => null)

  function open(items: LightboxImage[], index = 0) {
    const usable = items.filter(item => item.src)
    if (usable.length) state.value = { items: usable, index: Math.min(Math.max(index, 0), usable.length - 1) }
  }
  const close = () => { state.value = null }
  function step(delta: number) {
    if (!state.value || state.value.items.length < 2) return
    const count = state.value.items.length
    state.value = { ...state.value, index: (state.value.index + delta + count) % count }
  }
  const go = (index: number) => { if (state.value) state.value = { ...state.value, index } }

  return { state, open, close, step, go }
}
