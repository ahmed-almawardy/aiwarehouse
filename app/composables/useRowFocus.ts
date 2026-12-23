import { nextTick, type Ref } from 'vue'

/**
 * Where the focus goes next in a list whose rows open and close in place (a product's bullets and attributes). `root` holds
 * the rows (`<li data-key>`) and the button that adds one (`.add`).
 */
export function useRowFocus(root: Ref<HTMLElement | null>) {
  /** Move the window just enough to show the whole row, at its new height (at once: typing cancels a smooth scroll). */
  async function show(element?: Element | null) {
    await nextTick()
    element?.closest('li, .add')?.scrollIntoView({ block: 'nearest', behavior: 'instant' })
  }
  /** Focus this part of a row, or the button that adds one when there is no such row (any more). */
  async function focus(key?: number, part = '*') {
    await nextTick()
    const target = root.value?.querySelector<HTMLElement>(`[data-key="${key}"] ${part}`) ?? root.value?.querySelector<HTMLElement>('.add')
    target?.focus({ preventScroll: true })
    void show(target)
  }
  return { show, focus }
}
