<script setup lang="ts">
/**
 * The columns of a merchant's file, to pick a template's from: each with its type and some of its values. The ones worth
 * calculating with are ticked (a marketplace's report also has the order's city, its postal code …). The file's rows can
 * come along: they are added once the template is saved.
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { X } from '@lucide/vue'
import { useAppPreferences } from '~/composables/useAppPreferences'
import type { FileColumn } from '~/utils/accounting'

const props = defineProps<{ name: string; columns: FileColumn[]; rows: number; existing: string[] }>()
const emit = defineEmits<{ close: []; confirm: [columns: FileColumn[], withRows: boolean] }>()
const { t, intlLocale } = useAppPreferences()

const key = (name: string) => name.trim().replace(/\s+/g, ' ').toLowerCase()
const taken = computed(() => new Set(props.existing.map(key)))
const free = computed(() => props.columns.filter(column => !taken.value.has(key(column.name))))
const picked = ref(new Set(free.value.filter(column => column.selected).map(column => column.name)))
const withRows = ref(true)
const list = ref<HTMLElement | null>(null)

const number = (value: number) => value.toLocaleString(intlLocale.value)
const chosen = computed(() => free.value.filter(column => picked.value.has(column.name)))
const hint = computed(() => t('acPickColumnsHint').replace('{name}', props.name).replace('{columns}', number(props.columns.length)).replace('{rows}', number(props.rows)))
function pick(columns: FileColumn[]) { picked.value = new Set(columns.map(column => column.name)) }
function toggle(name: string) {
  const next = new Set(picked.value)
  if (!next.delete(name)) next.add(name)
  picked.value = next
}

const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') emit('close') }
onMounted(() => {
  window.addEventListener('keydown', onKey)
  list.value?.querySelector<HTMLInputElement>('input:not(:disabled)')?.focus({ preventScroll: true })
})
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <div class="ac-backdrop" @click.self="emit('close')">
    <form class="ac-modal wide cp" role="dialog" aria-modal="true" aria-labelledby="cp-title" aria-describedby="cp-hint" @submit.prevent="chosen.length && emit('confirm', chosen, withRows && rows > 0)">
      <header>
        <div><h2 id="cp-title">{{ t('acPickColumns') }}</h2><p id="cp-hint">{{ hint }}</p></div>
        <button type="button" class="ac-icon-btn" :aria-label="t('close')" @click="emit('close')"><X :size="16" /></button>
      </header>
      <div class="cp-tools">
        <button type="button" class="ac-btn small" @click="pick(free.filter(column => column.selected))">{{ t('acPickSuggested') }}</button>
        <button type="button" class="ac-btn small" @click="pick(free)">{{ t('acPickAll') }}</button>
        <button type="button" class="ac-btn small" @click="pick([])">{{ t('acPickNone') }}</button>
      </div>
      <ul ref="list" class="cp-list">
        <li v-for="column in columns" :key="column.name">
          <label :class="['cp-row', { on: picked.has(column.name), off: taken.has(key(column.name)) }]">
            <input type="checkbox" :checked="picked.has(column.name) || taken.has(key(column.name))" :disabled="taken.has(key(column.name))" @change="toggle(column.name)">
            <span class="cp-name"><bdi>{{ column.name }}</bdi><small>{{ taken.has(key(column.name)) ? t('acPickAlready') : t(`acType_${column.data_type}`) }}</small></span>
            <span class="cp-samples">
              <bdi v-for="sample in column.samples" :key="sample">{{ sample }}</bdi>
              <i v-if="!column.samples.length">{{ t('acPickEmpty') }}</i>
            </span>
          </label>
        </li>
      </ul>
      <footer>
        <label v-if="rows" class="cp-rows"><input v-model="withRows" type="checkbox">{{ t('acPickRows').replace('{count}', number(rows)) }}</label>
        <button type="button" class="ac-btn" @click="emit('close')">{{ t('cancel') }}</button>
        <button type="submit" class="ac-btn primary" :disabled="!chosen.length">{{ t('acPickAdd').replace('{count}', number(chosen.length)) }}</button>
      </footer>
    </form>
  </div>
</template>

<style scoped>
/* The head, the tools and the buttons stay in view; only the columns scroll. */
.ac-modal.cp { display: grid; grid-template-rows: auto auto minmax(0, 1fr) auto; overflow: hidden; }
.cp-tools { display: flex; flex-wrap: wrap; gap: 8px; padding: 12px 22px; }
.cp-list { min-height: 0; margin: 0; padding: 0 22px 6px; overflow: auto; list-style: none; }
.cp-list li + li { border-top: 1px solid var(--line); }
.cp-row { display: grid; grid-template-columns: 20px minmax(150px, 240px) minmax(0, 1fr); align-items: center; gap: 4px 14px; min-height: 46px; padding: 6px 10px; border-radius: var(--radius-sm); cursor: pointer; }
.cp-row:hover { background: var(--panel-2); }
.cp-row.off { cursor: default; opacity: .6; }
.cp-row input, .cp-rows input { width: 18px; height: 18px; margin: 0; flex: none; accent-color: var(--accent); cursor: inherit; }
.cp-name { display: grid; gap: 1px; min-width: 0; color: var(--muted); font-size: 13.5px; font-weight: 700; }
.cp-row.on .cp-name { color: var(--text); }
.cp-name bdi { justify-self: start; overflow-wrap: anywhere; }
.cp-name small { color: var(--muted); font-size: 11.5px; font-weight: 600; }
.cp-samples { display: flex; gap: 6px; min-width: 0; overflow: hidden; color: var(--muted); font-size: 12.5px; }
.cp-samples bdi { max-width: 30ch; overflow: hidden; padding: 2px 8px; border-radius: 6px; background: var(--panel-2); text-overflow: ellipsis; white-space: nowrap; flex: 0 1 auto; }
.cp-row:hover .cp-samples bdi { background: var(--panel); }
.cp-samples i { font-style: normal; color: var(--muted-2, var(--muted)); }
.cp-rows { display: inline-flex; align-items: center; gap: 9px; min-height: 40px; margin-inline-end: auto; color: var(--text); font-size: 13px; font-weight: 650; cursor: pointer; }
@media (max-width: 640px) {
  .cp-tools, .cp-list { padding-inline: 14px; }
  .cp-row { grid-template-columns: 20px minmax(0, 1fr); padding-inline: 6px; }
  .cp-samples { grid-column: 2; }
  .cp-rows { width: 100%; }
  .cp footer .ac-btn { flex: 1; }
}
</style>
