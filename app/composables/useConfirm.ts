/**
 * Confirmation before anything is deleted. `confirm()` opens the one ConfirmDialog (mounted in app.vue) and resolves
 * true only when the user presses the confirm button; Cancel, Escape and a click outside resolve false.
 *
 *   if (!await confirm({ message: t('confirmDeleteProduct').replace('{name}', product.name) })) return
 *   await api.deleteProduct(product.id)   // runs only after the user confirmed
 */
import { reactive } from 'vue'

export interface ConfirmOptions {
  message: string
  /** Defaults to the "Confirm delete" title. */
  title?: string
  /** Defaults to "Delete". */
  confirmLabel?: string
}

const state = reactive<{ open: boolean; options: ConfirmOptions }>({ open: false, options: { message: '' } })
let resolver: ((confirmed: boolean) => void) | null = null

/** The dialog's state (read by ConfirmDialog only). */
export const confirmState = state

/** Close the dialog with the user's answer (used by ConfirmDialog only). */
export function answerConfirm(confirmed: boolean) {
  state.open = false
  const resolve = resolver
  resolver = null
  resolve?.(confirmed)
}

export function useConfirm() {
  function confirm(options: ConfirmOptions): Promise<boolean> {
    resolver?.(false) // a new question replaces one that was never answered
    state.options = options
    state.open = true
    return new Promise<boolean>(resolve => { resolver = resolve })
  }
  return { confirm }
}
