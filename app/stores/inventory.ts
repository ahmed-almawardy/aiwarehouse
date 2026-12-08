/** Add inventory page: which modal is open (and for which product) and the confirmation notice. */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { AdminProduct } from '~/composables/useAdminApi'

export type InventoryPanel = { kind: 'add' } | { kind: 'edit' | 'stock' | 'restock'; product: AdminProduct }

export const useInventoryStore = defineStore('inventory', () => {
  const panel = ref<InventoryPanel | null>(null)
  const notice = ref('')
  let noticeTimer: ReturnType<typeof setTimeout> | undefined

  const open = (next: InventoryPanel) => { panel.value = next }
  const close = () => { panel.value = null }

  /** Reopen the modal that was open before a refresh (auto-save). */
  function restore(saved: unknown) {
    const value = saved as InventoryPanel | null
    if (value && (value.kind === 'add' || ('product' in value && value.product?.id))) panel.value = value
  }

  function announce(text: string) {
    notice.value = text
    clearTimeout(noticeTimer)
    noticeTimer = setTimeout(() => { notice.value = '' }, 6000)
  }

  return { panel, notice, open, close, restore, announce }
})
