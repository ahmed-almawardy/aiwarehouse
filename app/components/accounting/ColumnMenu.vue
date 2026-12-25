<script setup lang="ts">
/** A column's settings (name, type, required/optional, nullable/not nullable, default, order, delete) under its
 *  header in the sheet; with no column it adds one (its type follows the name until a type is picked). */
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ArrowDown, ArrowUp, Check, LoaderCircle, Trash2, X } from '@lucide/vue'
import type { AccountingColumn, ColumnPatch } from '~/composables/useAccountingApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useFieldErrors } from '~/composables/useFieldErrors'
import { COLUMN_TYPES, DEFAULT_NOW, DEFAULT_TODAY, columnLetter, suggestColumn, type ColumnType } from '~/utils/accounting'

const props = defineProps<{ column: AccountingColumn | null; index: number; count: number; anchor: DOMRect; busy?: boolean; error?: string }>()
const emit = defineEmits<{ close: []; apply: [patch: ColumnPatch & { name: string }]; remove: []; move: [position: number] }>()
const { t, locale } = useAppPreferences()
const form = reactive({
  name: props.column?.name ?? '', data_type: (props.column?.data_type ?? 'string') as ColumnType,
  required: props.column?.required ?? true, nullable: props.column?.nullable ?? true, default_value: props.column?.default_value ?? null as string | null,
})
const typeChosen = ref(Boolean(props.column))
const confirmDelete = ref(false)
const errors = useFieldErrors(() => ({ name: [form.name, t(form.name.trim() ? '' : 'acFieldRequired')] }))
watch(() => props.error, text => { if (text) errors.fail(text, ...(text === t('acColumnRepeated') ? ['name'] : [])) })
const menu = ref<HTMLElement | null>(null)
/** Under the header, or above it when the space below is short; never taller than the room it has. */
const style = computed(() => {
  const width = Math.min(340, window.innerWidth - 16)
  const below = window.innerHeight - props.anchor.bottom - 12
  const above = props.anchor.top - 12
  const vertical = below >= 420 || below >= above
    ? { top: `${props.anchor.bottom + 6}px`, maxHeight: `${Math.max(160, below)}px` }
    : { bottom: `${window.innerHeight - props.anchor.top + 6}px`, maxHeight: `${Math.max(160, above)}px` }
  const side = locale.value === 'ar'
    ? { right: `${Math.max(8, Math.min(window.innerWidth - props.anchor.right, window.innerWidth - width - 8))}px` }
    : { left: `${Math.max(8, Math.min(props.anchor.left, window.innerWidth - width - 8))}px` }
  return { ...vertical, ...side, width: `${width}px` }
})

type DefaultKind = 'none' | 'today' | 'now' | 'text'
const kind = computed<DefaultKind>(() => (form.default_value === null ? 'none' : form.default_value === DEFAULT_TODAY ? 'today' : form.default_value === DEFAULT_NOW ? 'now' : 'text'))
const kinds = computed<DefaultKind[]>(() => (form.data_type === 'date' ? ['none', 'today', 'text'] : form.data_type === 'datetime' ? ['none', 'now', 'text'] : ['none', 'text']))
const setKind = (value: DefaultKind) => { form.default_value = value === 'none' ? null : value === 'today' ? DEFAULT_TODAY : value === 'now' ? DEFAULT_NOW : '' }
function onName(value: string) {
  form.name = value
  if (!typeChosen.value) Object.assign(form, suggestColumn(value))
}
function onType(value: ColumnType) {
  form.data_type = value
  typeChosen.value = true
  if ((form.default_value === DEFAULT_TODAY && value !== 'date') || (form.default_value === DEFAULT_NOW && value !== 'datetime')) form.default_value = null
}

function apply() {
  if (!errors.check()) return
  const defaultValue = form.default_value === '' ? null : form.default_value
  emit('apply', { name: form.name.trim(), data_type: form.data_type, required: form.required, nullable: form.nullable,
    ...(defaultValue === null ? { clear_default: true, default_value: null } : { default_value: defaultValue }) })
}
function remove() {
  if (!confirmDelete.value) { confirmDelete.value = true; return }
  emit('remove')
}

function outside(event: MouseEvent) {
  const target = event.target as HTMLElement
  if (menu.value?.contains(target) || target.closest('.sh-grid thead')) return
  emit('close')
}
onMounted(async () => {
  document.addEventListener('mousedown', outside)
  await nextTick()
  menu.value?.querySelector<HTMLInputElement>('input')?.focus()
})
onBeforeUnmount(() => document.removeEventListener('mousedown', outside))
</script>

<template>
  <section ref="menu" class="ac-colmenu" :style="style" role="dialog" :aria-label="column ? t('acColumnSettings') : t('acAddColumn')" @keydown.esc="emit('close')">
    <header>
      <strong>{{ column ? `${columnLetter(index)} · ${t('acColumnSettings')}` : t('acAddColumn') }}</strong>
      <button type="button" class="ac-icon-btn" :aria-label="t('close')" @click="emit('close')"><X :size="15" /></button>
    </header>
    <form class="ac-colmenu-body" novalidate @submit.prevent="apply">
      <label class="ac-field" :class="{ invalid: errors.wrong('name') }">
        <span>{{ t('acColumnName') }} *</span>
        <input :value="form.name" maxlength="120" dir="auto" v-bind="errors.field('name')" @input="onName(($event.target as HTMLInputElement).value)">
        <FieldError :errors="errors" name="name" />
      </label>
      <label class="ac-field">
        <span>{{ t('acType') }}</span>
        <select :value="form.data_type" @change="onType(($event.target as HTMLSelectElement).value as ColumnType)">
          <option v-for="type in COLUMN_TYPES" :key="type" :value="type">{{ t(`acType_${type}`) }}</option>
        </select>
      </label>
      <div class="ac-field">
        <span :title="t('acRequiredHint')">{{ t('acRequired') }} / {{ t('acOptional') }}</span>
        <div class="ac-seg" role="group" :aria-label="t('acRequiredHint')">
          <button type="button" :aria-pressed="form.required" @click="form.required = true">{{ t('acRequired') }}</button>
          <button type="button" :aria-pressed="!form.required" @click="form.required = false">{{ t('acOptional') }}</button>
        </div>
      </div>
      <div class="ac-field">
        <span :title="t('acNullableHint')">{{ t('acNullable') }} / {{ t('acNotNullable') }}</span>
        <div class="ac-seg" role="group" :aria-label="t('acNullableHint')">
          <button type="button" :aria-pressed="form.nullable" @click="form.nullable = true">{{ t('acNullable') }}</button>
          <button type="button" :aria-pressed="!form.nullable" @click="form.nullable = false">{{ t('acNotNullable') }}</button>
        </div>
      </div>
      <label class="ac-field">
        <span>{{ t('acDefault') }}</span>
        <select :value="kind" @change="setKind(($event.target as HTMLSelectElement).value as DefaultKind)">
          <option v-for="item in kinds" :key="item" :value="item">{{ t({ none: 'acDefaultNone', today: 'acDefaultToday', now: 'acDefaultNow', text: 'acDefaultText' }[item]) }}</option>
        </select>
        <input v-if="kind === 'text'" v-model="form.default_value" maxlength="120" dir="auto" :aria-label="t('acDefaultText')">
        <small class="ac-hint">{{ t('acDefaultHint') }}</small>
      </label>
      <p v-if="errors.rest()" class="ac-alert" role="alert">{{ errors.rest() }}</p>
      <footer>
        <template v-if="column">
          <button type="button" class="ac-icon-btn" :disabled="busy || index === 0" :aria-label="t('acMoveBefore')" :title="t('acMoveBefore')" @click="emit('move', index - 1)"><ArrowUp :size="15" class="ac-turn" /></button>
          <button type="button" class="ac-icon-btn" :disabled="busy || index >= count - 1" :aria-label="t('acMoveAfter')" :title="t('acMoveAfter')" @click="emit('move', index + 1)"><ArrowDown :size="15" class="ac-turn" /></button>
          <button type="button" :class="['ac-btn', 'small', { danger: confirmDelete }]" :disabled="busy || count <= 1" :title="count <= 1 ? t('acLastColumn') : ''" @click="remove">
            <Trash2 :size="14" />{{ confirmDelete ? t('acDeleteColumnConfirm') : t('acDeleteColumn') }}
          </button>
        </template>
        <button type="submit" class="ac-btn small primary" :disabled="busy"><LoaderCircle v-if="busy" class="ac-spin" :size="14" /><Check v-else :size="14" />{{ column ? t('acApply') : t('acAddColumn') }}</button>
      </footer>
    </form>
  </section>
</template>

<style>
.ac-colmenu { position: fixed; z-index: 70; overflow: auto; border: 1px solid var(--line-strong); border-radius: var(--radius-md); background: var(--panel); box-shadow: 0 22px 60px rgb(0 0 0 / .28); }
.ac-colmenu header { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 10px 12px; border-bottom: 1px solid var(--line); font-size: 13.5px; }
.ac-colmenu-body { display: grid; gap: 12px; padding: 12px; }
.ac-colmenu-body .ac-seg { width: 100%; }
.ac-colmenu-body .ac-seg button { flex: 1; }
.ac-colmenu footer { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding-top: 4px; }
.ac-colmenu footer .primary { margin-inline-start: auto; }
.ac-turn { transform: rotate(-90deg); }
html[dir='rtl'] .ac-turn { transform: rotate(90deg); }
</style>
