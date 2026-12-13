<script setup lang="ts">
/**
 * Asks for the merchant a template belongs to (after "Save template", or to change it). Merchants are shown by name and
 * the id of the chosen one is returned; confirming without choosing one shows an error under the field.
 */
import { computed, nextTick, onMounted, ref } from 'vue'
import { LoaderCircle, Store, X } from '@lucide/vue'
import EntityAutocomplete from '../common/EntityAutocomplete.vue'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useMerchantsStore } from '~/stores/merchants'

const props = defineProps<{ busy?: boolean; error?: string; initialId?: string | null; initialName?: string | null; confirmLabel?: string }>()
const emit = defineEmits<{ close: []; confirm: [merchantId: string] }>()
const { t } = useAppPreferences()
const merchants = useMerchantsStore()
const name = ref(props.initialName ?? '')
const selectedId = ref<string | null>(props.initialId ?? null)
const missing = ref(false)
const field = ref<HTMLElement | null>(null)
const items = computed(() => merchants.items
  .map(merchant => ({ id: String(merchant.id), label: merchant.name }))
  .sort((a, b) => a.label.localeCompare(b.label)))

/** The typed text must be a merchant from the list. */
const chosen = computed(() => {
  const byId = items.value.find(item => item.id === selectedId.value)
  if (byId && byId.label === name.value.trim()) return byId.id
  return items.value.find(item => item.label.toLowerCase() === name.value.trim().toLowerCase())?.id ?? null
})

async function confirm() {
  missing.value = !chosen.value
  if (!chosen.value) {
    await nextTick()
    field.value?.querySelector('input')?.focus()
    return
  }
  emit('confirm', chosen.value)
}

/** Escape closes an open merchant list first, and the window only after that. */
function onEscape(event: KeyboardEvent) {
  if (props.busy || event.defaultPrevented || (event.target as HTMLElement).closest('[aria-expanded="true"]')) return
  emit('close')
}

onMounted(async () => {
  await merchants.load()
  await nextTick()
  field.value?.querySelector('input')?.focus()
})
</script>

<template>
  <div class="ac-backdrop" @click.self="!busy && emit('close')" @keydown.esc="onEscape">
    <section class="ac-modal" role="dialog" aria-modal="true" aria-labelledby="ac-merchant-title">
      <header>
        <div><h2 id="ac-merchant-title">{{ t('acLinkMerchant') }}</h2><p>{{ t('acLinkMerchantHint') }}</p></div>
        <button type="button" class="ac-icon-btn" :aria-label="t('close')" :disabled="busy" @click="emit('close')"><X :size="16" /></button>
      </header>
      <form class="ac-modal-body" novalidate @submit.prevent="confirm">
        <div ref="field" class="ac-field" :class="{ invalid: missing && !chosen }">
          <span><Store :size="14" /> {{ t('merchant') }} *</span>
          <EntityAutocomplete
            v-model="name"
            v-model:selected-id="selectedId"
            :items="items"
            :placeholder="t('acSelectMerchant')"
            :maxlength="160"
            :class="{ 'ac-invalid-wrap': missing && !chosen }"
            @select="missing = false"
          />
          <small v-if="missing && !chosen" class="ac-error" role="alert">{{ t('acMerchantRequired') }}</small>
        </div>
        <p v-if="error" class="ac-alert" role="alert">{{ error }}</p>
        <footer class="ac-modal-actions">
          <button type="button" class="ac-btn" :disabled="busy" @click="emit('close')">{{ t('cancel') }}</button>
          <button type="submit" class="ac-btn primary" :disabled="busy">
            <LoaderCircle v-if="busy" class="ac-spin" :size="15" />{{ busy ? t('acSaving') : confirmLabel || t('acSaveAndOpen') }}
          </button>
        </footer>
      </form>
    </section>
  </div>
</template>

<style>
.ac-modal-actions { display: flex; justify-content: flex-end; gap: 8px; padding: 6px 0 0; }
</style>
