<script setup lang="ts">
/**
 * One field of an imported product on the preview page. Something to fix is red: the message (in red) and the field's
 * border; a wrong value is filled light red, an empty required field light yellow. While the person changes the field
 * it is plain; the check that comes back with the edit makes it red again if it is still not right. For a product AI
 * Warehouse has, it also shows what it has now when the import changes it.
 */
import { computed, ref, useId, watch } from 'vue'
import { useAppPreferences } from '~/composables/useAppPreferences'
import type { StoreImportItem } from '~/composables/useStoreImportApi'
import { fieldState } from '~/utils/storeImport'

const props = withDefaults(defineProps<{
  label: string; path: string; item: Pick<StoreImportItem, 'check'>; multiline?: boolean; dir?: 'ltr' | 'rtl' | 'auto'
  required?: boolean; now?: string | null; disabled?: boolean; inputmode?: 'text' | 'decimal' | 'numeric'; maxlength?: number; placeholder?: string
}>(), { multiline: false, dir: 'auto', required: false, now: null, disabled: false, inputmode: 'text', maxlength: 5000, placeholder: '' })
const model = defineModel<string>({ required: true })
const emit = defineEmits<{ commit: [] }>()
const { t } = useAppPreferences()
const id = useId()

/** The person is changing the field: not red until the check of the edit comes back. */
const editing = ref(false)
watch(() => props.item.check, () => { editing.value = false })
const checked = computed(() => fieldState(props.item, props.path))
const status = computed(() => (editing.value ? { state: null, reason: null } : checked.value))
const message = computed(() => (status.value.state === 'error' ? t(`siErr_${status.value.reason}`) : status.value.state === 'missing' ? t('siRequired') : ''))
const invalid = computed(() => Boolean(status.value.state))
/** The import changes what AI Warehouse has: show it (an empty field keeps it). */
const changed = computed(() => props.now !== null && Boolean(model.value.trim()) && model.value.trim() !== (props.now ?? '').trim())
</script>

<template>
  <label :for="id" :class="['sf', status.state && `sf-${status.state}`, { 'sf-changed': changed }]">
    <span class="sf-label">{{ label }}<template v-if="required"> *</template><em v-if="changed" class="sf-chip">{{ t('siChanged') }}</em></span>
    <textarea
      v-if="multiline" :id="id" v-model="model" :dir="dir" rows="4" :maxlength="maxlength" :disabled="disabled" :placeholder="placeholder"
      :aria-invalid="invalid" :aria-describedby="message ? `${id}-note` : undefined" @input="editing = true" @blur="emit('commit')"
    />
    <input
      v-else :id="id" v-model="model" :dir="dir" :inputmode="inputmode" :maxlength="maxlength" :disabled="disabled" :placeholder="placeholder"
      autocomplete="off" :aria-invalid="invalid" :aria-describedby="message ? `${id}-note` : undefined" @input="editing = true" @blur="emit('commit')"
    >
    <small v-if="message" :id="`${id}-note`" class="sf-note">{{ message }}</small>
    <small v-if="changed" class="sf-now"><span>{{ t('siNow') }}:</span> <bdi>{{ now || '—' }}</bdi></small>
  </label>
</template>

<style scoped>
.sf { display: grid; gap: 5px; min-width: 0; font-size: 12.5px; font-weight: 700; color: var(--muted); }
.sf-label { display: flex; align-items: center; gap: 6px; }
.sf-chip { padding: 0 7px; border-radius: 99px; background: color-mix(in srgb, var(--info, #3b82f6) 16%, transparent); color: var(--info, #3b82f6); font-size: 11px; font-style: normal; font-weight: 750; }
.sf input, .sf textarea {
  width: 100%; min-width: 0; padding: 0 11px; border: 1px solid var(--line-strong); border-radius: var(--radius-sm); background: var(--panel);
  color: var(--text); font: inherit; font-size: 14px; font-weight: 500; transition: border-color var(--dur-fast), box-shadow var(--dur-fast), background var(--dur-fast);
}
.sf input { height: 40px; }
.sf textarea { min-height: 96px; padding: 9px 11px; line-height: 1.65; resize: vertical; }
.sf input:focus, .sf textarea:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 20%, transparent); }
.sf input:disabled, .sf textarea:disabled { opacity: .6; cursor: not-allowed; }
/* Something to fix is red (border and message): a wrong value filled light red, an empty required field light yellow.
   html[data-theme] + !important: the theme styles every input, and every small text of a page, with !important too.
   (Plain selectors: Vue's scoped styles mark the last element of each, which a trailing :is() would hide.) */
html[data-theme] .sf-error input, html[data-theme] .sf-error textarea,
html[data-theme] .sf-missing input, html[data-theme] .sf-missing textarea { border-color: var(--danger) !important; }
html[data-theme] .sf-error input, html[data-theme] .sf-error textarea { background: color-mix(in srgb, var(--danger) 7%, var(--input-bg, var(--panel))) !important; }
html[data-theme] .sf-missing input, html[data-theme] .sf-missing textarea { background: color-mix(in srgb, var(--warning) 13%, var(--input-bg, var(--panel))) !important; }
html[data-theme] .sf-error input:focus, html[data-theme] .sf-error textarea:focus,
html[data-theme] .sf-missing input:focus, html[data-theme] .sf-missing textarea:focus { box-shadow: 0 0 0 3px color-mix(in srgb, var(--danger) 18%, transparent) !important; }
html[data-theme] .sf .sf-note { font-size: 12px; font-weight: 700; color: var(--danger) !important; }
.sf-now { color: var(--muted); font-size: 12px; font-weight: 500; overflow-wrap: anywhere; }
.sf-now span { font-weight: 700; }
</style>
