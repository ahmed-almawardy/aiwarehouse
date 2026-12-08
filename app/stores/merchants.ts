/** Active merchants, loaded once and shared by every merchant picker; reloaded when merchants change elsewhere. */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import { useAdminApi, type AdminMerchant } from '~/composables/useAdminApi'

export const useMerchantsStore = defineStore('merchants', () => {
  const api = useAdminApi()
  const items = ref<AdminMerchant[]>([])
  const error = ref('')
  let loading: Promise<void> | null = null
  let listening = false

  function load(force = false): Promise<void> {
    if (force) loading = null
    loading ??= api.getMerchants().then(
      result => {
        items.value = result.items.filter(item => item.is_active)
        error.value = ''
      },
      cause => {
        loading = null // let the next call retry
        error.value = cause instanceof Error ? cause.message : String(cause)
      },
    )
    if (import.meta.client && !listening) {
      listening = true
      window.addEventListener('aiwarehouse:merchants-changed', () => void load(true))
    }
    return loading
  }

  const byId = (id: string | null | undefined) => items.value.find(item => String(item.id) === id) ?? null

  /** Add a merchant from a picker (e.g. a variant SKU row) and make it selectable at once. */
  async function create(name: string): Promise<AdminMerchant> {
    const { merchant } = await api.createMerchant({ name: name.trim(), merchant_type: 'dealer' })
    if (!items.value.some(item => item.id === merchant.id)) items.value = [...items.value, merchant]
    if (import.meta.client) window.dispatchEvent(new CustomEvent('aiwarehouse:merchants-changed'))
    return merchant
  }

  return { items, error, load, byId, create }
})
