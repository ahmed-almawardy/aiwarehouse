/**
 * Add inventory page: which modal is open (and for which product), the products being saved in the background
 * (their dialog closed at once); the confirmation is a toast. A save that fails reopens its dialog with the data
 * and errors: at once, or when the dialog open at that moment closes.
 */
import { defineStore } from 'pinia'
import { nextTick, ref } from 'vue'
import type { AdminProduct } from '~/composables/useAdminApi'
import { useProductDraftStore, type SaveJob } from './productDraft'

export type InventoryPanel = { kind: 'add' } | { kind: 'edit'; product: AdminProduct }

export const useInventoryStore = defineStore('inventory', () => {
  const panel = ref<InventoryPanel | null>(null)
  /** Brief success notice; the backend records the corresponding audit entry. */
  const notice = ref('')
  /** Names of the products being saved right now. */
  const saving = ref<Array<{ id: number; name: string }>>([])
  const failures: Array<{ job: SaveJob; cause: unknown }> = []

  const open = (next: InventoryPanel) => { panel.value = next }
  /** Show the result of a completed save; audit details remain recorded server-side. */
  function announce(message: string) { notice.value = message }

  function close() {
    panel.value = null
    if (failures.length) void reopenFailed()
  }

  /** Reopen the modal that was open before a refresh (auto-save). */
  function restore(saved: unknown) {
    const value = saved as InventoryPanel | null
    // Older drafts may hold the removed Restock / Receive-at-merchant windows: only Add and Edit are restored.
    if (value && (value.kind === 'add' || (value.kind === 'edit' && value.product?.id))) panel.value = value
  }

  /** While a save is on its way, closing or reloading the tab asks first (it would cut the save short). */
  const warnBeforeLeaving = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = '' }
  function track(job: SaveJob) {
    if (!saving.value.length) window.addEventListener('beforeunload', warnBeforeLeaving)
    saving.value = [...saving.value, { id: job.id, name: job.name }]
  }
  function untrack(job: SaveJob) {
    saving.value = saving.value.filter(item => item.id !== job.id)
    if (!saving.value.length) window.removeEventListener('beforeunload', warnBeforeLeaving)
  }

  /** A background save failed: its dialog opens again with the data and the errors. */
  function fail(job: SaveJob, cause: unknown) {
    failures.push({ job, cause })
    if (!panel.value) void reopenFailed()
  }

  async function reopenFailed() {
    await nextTick() // the dialog that just closed is gone before the draft store is reused
    const next = panel.value ? undefined : failures.shift()
    if (!next) return
    useProductDraftStore().resume(next.job, next.cause)
    panel.value = next.job.product ? { kind: 'edit', product: next.job.product } : { kind: 'add' }
  }

  return { panel, notice, saving, open, close, restore, track, untrack, fail, announce }
})
