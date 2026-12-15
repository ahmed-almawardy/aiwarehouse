/**
 * The app's toasts (rendered by the single <AppToaster> in app.vue). Each one has a tone, a title, an optional line under
 * it and a lifetime (5 seconds by default) that waits while the pointer or focus is on the toasts or the tab is hidden.
 * Screen readers hear it at once: a success or info toast is a polite status, an error an alert.
 *
 *   const toast = useAppToast()
 *   toast.add({ title: 'Saved', description: 'by sara · 13 Dec, 10:33', tone: 'success' })
 */
export type ToastTone = 'success' | 'error' | 'info'
export interface AppToast { id: number; title: string; description?: string; tone: ToastTone; duration: number }
export interface ToastInput { title: string; description?: string; tone?: ToastTone; duration?: number }

/** More than this many toasts at once: the oldest is dropped. */
const MAX_TOASTS = 5
let nextId = 0

export function useAppToast() {
  const toasts = useState<AppToast[]>('app-toasts', () => [])

  function add(input: ToastInput): number {
    const toast: AppToast = { id: ++nextId, tone: input.tone ?? 'info', duration: input.duration ?? 5000, title: input.title, description: input.description }
    toasts.value = [...toasts.value, toast].slice(-MAX_TOASTS)
    return toast.id
  }

  function dismiss(id: number) {
    toasts.value = toasts.value.filter(toast => toast.id !== id)
  }

  return { toasts, add, dismiss }
}
