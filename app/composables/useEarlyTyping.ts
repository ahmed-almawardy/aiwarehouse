import { onMounted, type Ref } from 'vue'

/**
 * Keeps what was typed (or filled in by the browser) before the page's scripts arrived. The server's page is on screen by
 * then, and taking it over would empty the fields: v-model starts from ''. `fields`: the input's id and its ref.
 */
export function useEarlyTyping(fields: Record<string, Ref<string>>) {
  if (import.meta.server || !useNuxtApp().isHydrating) return
  const typed = Object.entries(fields).map(([id, field]) => ({ field, value: (document.getElementById(id) as HTMLInputElement | null)?.value }))
  onMounted(() => { for (const { field, value } of typed) if (value) field.value = value })
}
