<script setup lang="ts">
/**
 * Spreadsheet grid of a template's rows: column letters and names on top, row numbers on the side, a bar with the
 * selected cell's reference and value. Click a cell to select it; type, Enter, F2 or double-click to edit; Enter and
 * Tab save and move on; Escape cancels; Delete clears the cell; arrow keys move (mirrored in Arabic). Cells that break
 * their column's rule are red with the reason on hover. Clicking a column header opens its settings.
 */
import { computed, nextTick, ref } from 'vue'
import { AlertTriangle, Calendar, CalendarClock, Hash, Plus, ToggleLeft, Trash2, Type, Sigma } from '@lucide/vue'
import type { AccountingColumn, AccountingRow } from '~/composables/useAccountingApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { columnLetter, type ColumnType } from '~/utils/accounting'

const props = defineProps<{ columns: AccountingColumn[]; rows: AccountingRow[]; busy?: boolean; openColumn?: string | null }>()
const emit = defineEmits<{
  commit: [row: AccountingRow, columnId: string, value: string]
  column: [columnId: string | null, anchor: DOMRect]
  deleteRow: [row: AccountingRow]
}>()
const { t, locale } = useAppPreferences()

const active = ref<{ r: number; c: number } | null>(null)
const editing = ref<'cell' | 'bar' | null>(null)
const draft = ref('')
const root = ref<HTMLElement | null>(null)
const cellEditor = ref<HTMLInputElement | null>(null)
const barEditor = ref<HTMLInputElement | null>(null)
const setCellEditor = (element: unknown) => { cellEditor.value = element as HTMLInputElement | null }

const TYPE_ICONS: Record<ColumnType, unknown> = { string: Type, integer: Hash, decimal: Sigma, date: Calendar, datetime: CalendarClock, boolean: ToggleLeft }
const WIDTHS: Record<ColumnType, number> = { string: 180, integer: 110, decimal: 130, date: 132, datetime: 176, boolean: 104 }
const numeric = (column: AccountingColumn) => column.data_type === 'integer' || column.data_type === 'decimal'

const current = computed(() => {
  if (!active.value) return null
  const row = props.rows[active.value.r]
  const column = props.columns[active.value.c]
  return row && column ? { row, column } : null
})
const cellText = (row: AccountingRow, column: AccountingColumn) => row.cells[column.id] ?? ''
const problemOf = (row: AccountingRow, column: AccountingColumn) => row.problems[column.id]
const problemText = (row: AccountingRow, column: AccountingColumn) => (problemOf(row, column) ? t(`acProblem_${problemOf(row, column)}`) : '')
const reference = computed(() => (current.value ? `${columnLetter(active.value!.c)}${current.value.row.number ?? active.value!.r + 1}` : ''))

function cellAt(r: number, c: number) {
  return root.value?.querySelector<HTMLElement>(`[data-cell="${r}:${c}"]`) ?? null
}

function select(r: number, c: number) {
  if (editing.value) commit()
  if (!props.rows.length || !props.columns.length) return
  active.value = { r: Math.max(0, Math.min(r, props.rows.length - 1)), c: Math.max(0, Math.min(c, props.columns.length - 1)) }
  void nextTick(() => {
    cellAt(active.value!.r, active.value!.c)?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
    if (!editing.value) root.value?.focus({ preventScroll: true })
  })
}

async function startEdit(initial?: string, where: 'cell' | 'bar' = 'cell') {
  if (!current.value || props.busy) return
  editing.value = where
  draft.value = initial ?? cellText(current.value.row, current.value.column)
  await nextTick()
  const input = where === 'cell' ? cellEditor.value : barEditor.value
  input?.focus()
  if (initial === undefined && where === 'cell') input?.select()
}

function commit(move?: [number, number]) {
  if (!editing.value || !current.value) return
  const { row, column } = current.value
  editing.value = null
  if (draft.value !== cellText(row, column)) emit('commit', row, column.id, draft.value)
  if (move) select(active.value!.r + move[0], active.value!.c + move[1])
  else root.value?.focus({ preventScroll: true })
}

function cancel() {
  editing.value = null
  root.value?.focus({ preventScroll: true })
}

const rtl = () => locale.value === 'ar'

function onGridKey(event: KeyboardEvent) {
  if (editing.value || !active.value) return
  const { r, c } = active.value
  const side = rtl() ? -1 : 1
  const moves: Record<string, [number, number]> = {
    ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -side], ArrowRight: [0, side],
  }
  if (moves[event.key]) { event.preventDefault(); select(r + moves[event.key]![0], c + moves[event.key]![1]); return }
  if (event.key === 'Tab') { event.preventDefault(); select(r, c + (event.shiftKey ? -1 : 1)); return }
  if (event.key === 'Enter' || event.key === 'F2') { event.preventDefault(); void startEdit(); return }
  if (event.key === 'Delete' || event.key === 'Backspace') {
    event.preventDefault()
    if (current.value && cellText(current.value.row, current.value.column) !== '') emit('commit', current.value.row, current.value.column.id, '')
    return
  }
  if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) { event.preventDefault(); void startEdit(event.key) }
}

function onEditorKey(event: KeyboardEvent) {
  if (event.key === 'Enter') { event.preventDefault(); commit([1, 0]) }
  else if (event.key === 'Tab') { event.preventDefault(); commit([0, event.shiftKey ? -1 : 1]) }
  else if (event.key === 'Escape') { event.preventDefault(); cancel() }
}

const headerClick = (columnId: string | null, event: MouseEvent) => emit('column', columnId, (event.currentTarget as HTMLElement).getBoundingClientRect())

defineExpose({ select, startEdit })
</script>

<template>
  <div class="sh">
    <div class="sh-bar" :class="{ editing: editing === 'bar' }">
      <span class="sh-ref" :aria-label="t('acCellRef')">{{ reference || '—' }}</span>
      <span class="sh-fx" aria-hidden="true">fx</span>
      <input
        ref="barEditor"
        class="sh-bar-input"
        :value="editing ? draft : current ? cellText(current.row, current.column) : ''"
        :disabled="!current || busy"
        :aria-label="t('acCellValue')"
        dir="auto"
        @focus="editing !== 'bar' && startEdit(undefined, 'bar')"
        @input="draft = ($event.target as HTMLInputElement).value"
        @keydown="onEditorKey"
        @blur="editing === 'bar' && commit()"
      >
      <span v-if="current && problemOf(current.row, current.column)" class="sh-bar-problem"><AlertTriangle :size="13" />{{ problemText(current.row, current.column) }}</span>
    </div>

    <div ref="root" class="sh-wrap" tabindex="0" role="grid" :aria-rowcount="rows.length + 1" :aria-colcount="columns.length + 1" :aria-busy="busy" @keydown="onGridKey">
      <table class="sh-grid">
        <colgroup>
          <col class="sh-col-num">
          <col v-for="column in columns" :key="column.id" :style="{ width: `${WIDTHS[column.data_type]}px` }">
          <col class="sh-col-add">
        </colgroup>
        <thead>
          <tr class="sh-letters">
            <th class="sh-corner" />
            <th v-for="(column, c) in columns" :key="column.id" :class="{ on: active?.c === c, open: openColumn === column.id }">
              <button type="button" :aria-label="`${t('acColumnSettings')}: ${column.name}`" @click="headerClick(column.id, $event)">{{ columnLetter(c) }}</button>
            </th>
            <th class="sh-add" rowspan="2">
              <button type="button" :class="{ open: openColumn === '' }" :aria-label="t('acAddColumn')" :title="t('acAddColumn')" @click="headerClick(null, $event)"><Plus :size="15" /></button>
            </th>
          </tr>
          <tr class="sh-names">
            <th class="sh-corner">#</th>
            <th v-for="(column, c) in columns" :key="column.id" :class="{ on: active?.c === c, num: numeric(column) }" role="columnheader">
              <button type="button" :title="`${t(`acType_${column.data_type}`)} · ${column.required ? t('acRequired') : t('acOptional')} · ${column.nullable ? t('acNullable') : t('acNotNullable')}`" @click="headerClick(column.id, $event)">
                <component :is="TYPE_ICONS[column.data_type]" :size="13" class="sh-type" />
                <bdi class="sh-name">{{ column.name }}</bdi>
                <span class="sh-flags">
                  <i :class="column.required ? 'req' : 'opt'">{{ column.required ? t('acRequired')[0] : t('acOptional')[0] }}</i>
                  <i v-if="!column.nullable" class="nn" :title="t('acNotNullable')">*</i>
                </span>
              </button>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, r) in rows" :key="row.id" :class="{ bad: Object.keys(row.problems).length, on: active?.r === r }">
            <th class="sh-num" scope="row">
              <span>{{ row.number ?? r + 1 }}</span>
              <button type="button" class="sh-del" :aria-label="`${t('acDeleteRow')} ${row.number ?? r + 1}`" :title="t('acDeleteRow')" @click="emit('deleteRow', row)"><Trash2 :size="12" /></button>
            </th>
            <td
              v-for="(column, c) in columns"
              :key="column.id"
              role="gridcell"
              :data-cell="`${r}:${c}`"
              :class="{ sel: active?.r === r && active?.c === c, bad: problemOf(row, column), num: numeric(column), missing: !(column.id in row.cells) }"
              :aria-invalid="Boolean(problemOf(row, column))"
              :aria-selected="active?.r === r && active?.c === c"
              :title="problemText(row, column) || undefined"
              @mousedown="select(r, c)"
              @dblclick="startEdit()"
            >
              <input
                v-if="editing === 'cell' && active?.r === r && active?.c === c"
                :ref="setCellEditor"
                v-model="draft"
                class="sh-editor"
                dir="auto"
                @keydown.stop="onEditorKey"
                @blur="editing === 'cell' && commit()"
                @mousedown.stop
              >
              <bdi v-else class="sh-text">{{ cellText(row, column) }}</bdi>
            </td>
            <td class="sh-filler" />
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style>
.sh { display: grid; gap: 0; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel); overflow: hidden; }
.sh-bar { display: flex; align-items: center; gap: 0; min-height: 38px; border-bottom: 1px solid var(--line); background: var(--panel); }
.sh-ref { min-width: 74px; padding: 0 12px; border-inline-end: 1px solid var(--line); color: var(--text); font-size: 12.5px; font-weight: 800; font-variant-numeric: tabular-nums; text-align: center; }
.sh-fx { padding: 0 10px; color: var(--muted-2); font-style: italic; font-weight: 700; font-size: 13px; border-inline-end: 1px solid var(--line); }
.sh-bar-input { flex: 1; min-width: 0; height: 36px; padding: 0 10px; border: 0 !important; border-radius: 0 !important; background: transparent !important; box-shadow: none !important; color: var(--text); font: inherit; font-size: 13px; outline: none; }
.sh-bar.editing { box-shadow: inset 0 -2px 0 var(--accent); }
.sh-bar-problem { display: inline-flex; align-items: center; gap: 5px; margin-inline-end: 10px; padding: 3px 9px; border-radius: 99px; background: var(--danger-soft); color: var(--danger); font-size: 12px; font-weight: 700; white-space: nowrap; }

.sh-wrap { position: relative; max-height: calc(100dvh - 330px); min-height: 260px; overflow: auto; outline: none; }
.sh-wrap:focus-visible { box-shadow: inset 0 0 0 2px var(--accent-border); }
.sh-grid { border-collapse: separate; border-spacing: 0; table-layout: fixed; min-width: 100%; width: max-content; font-size: 13px; }
.sh-col-num { width: 56px; }
.sh-col-add { width: 44px; }
.sh-grid th, .sh-grid td { height: 30px; padding: 0; border-inline-end: 1px solid var(--line); border-bottom: 1px solid var(--line); }
.sh-grid thead th { position: sticky; z-index: 2; background: var(--panel-2); color: var(--muted); font-weight: 700; }
.sh-letters th { top: 0; height: 24px; font-size: 11.5px; }
.sh-names th { top: 24px; height: 34px; }
.sh-grid thead th button { width: 100%; height: 100%; display: flex; align-items: center; justify-content: center; gap: 6px; padding: 0 8px; border: 0; background: transparent; color: inherit; font: inherit; cursor: pointer; }
.sh-names th button { justify-content: flex-start; color: var(--text); }
.sh-grid thead th:hover:not(.sh-corner), .sh-grid thead th.open { background: var(--accent-soft); color: var(--accent-text); }
.sh-grid thead th.on { background: color-mix(in srgb, var(--accent) 16%, var(--panel-2)); color: var(--accent-text); }
.sh-corner { inset-inline-start: 0; z-index: 3 !important; font-size: 11.5px; }
.sh-type { flex: none; color: var(--muted); }
.sh-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sh-flags { display: inline-flex; gap: 3px; margin-inline-start: auto; }
.sh-flags i { display: grid; place-items: center; min-width: 17px; height: 17px; padding: 0 3px; border-radius: 5px; font-style: normal; font-size: 10.5px; font-weight: 800; line-height: 1; }
.sh-flags .req { background: var(--accent-soft); color: var(--accent-text); }
.sh-flags .opt { background: var(--panel); color: var(--muted); border: 1px solid var(--line); }
.sh-flags .nn { background: var(--danger-soft); color: var(--danger); }
.sh-add { vertical-align: middle; }
.sh-add button { border-radius: 0 !important; }
.sh-add button.open { background: var(--accent-soft); color: var(--accent-text); }

.sh-num { position: sticky; inset-inline-start: 0; z-index: 1; background: var(--panel-2); color: var(--muted); font-size: 11.5px; font-weight: 700; font-variant-numeric: tabular-nums; text-align: center; }
.sh-num span { display: inline-block; }
.sh-del { position: absolute; inset: 3px; display: none; place-items: center; border: 1px solid var(--danger); border-radius: 6px; background: var(--danger-soft); color: var(--danger); cursor: pointer; }
.sh-grid tr:hover .sh-del { display: grid; }
.sh-grid tbody tr.bad .sh-num { background: var(--danger-soft); color: var(--danger); box-shadow: inset 3px 0 0 var(--danger); }
html[dir='rtl'] .sh-grid tbody tr.bad .sh-num { box-shadow: inset -3px 0 0 var(--danger); }
.sh-grid tbody tr.on .sh-num { color: var(--accent-text); }
.sh-grid td { position: relative; padding: 0 8px; background: var(--panel); color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; cursor: cell; }
.sh-grid td.num { text-align: end; font-variant-numeric: tabular-nums; }
.sh-text { display: block; overflow: hidden; text-overflow: ellipsis; }
.sh-grid td.bad { background: color-mix(in srgb, var(--danger-soft) 70%, var(--panel)); }
.sh-grid td.bad::after { content: ''; position: absolute; top: 0; inset-inline-end: 0; border-style: solid; border-width: 0 7px 7px 0; border-color: transparent var(--danger) transparent transparent; }
html[dir='rtl'] .sh-grid td.bad::after { border-width: 0 0 7px 7px; border-color: transparent transparent transparent var(--danger); }
.sh-grid td.missing.bad { background-image: repeating-linear-gradient(135deg, transparent 0 6px, color-mix(in srgb, var(--danger) 10%, transparent) 6px 8px); }
.sh-grid td.sel { box-shadow: inset 0 0 0 2px var(--accent); z-index: 1; }
.sh-grid td.sel.bad { box-shadow: inset 0 0 0 2px var(--danger); }
.sh-editor { position: absolute; inset: 0; width: 100%; height: 100%; padding: 0 8px; border: 0 !important; border-radius: 0 !important; background: var(--panel) !important; box-shadow: inset 0 0 0 2px var(--accent) !important; color: var(--text); font: inherit; outline: none; }
.sh-filler { background: var(--panel); }
.sh-grid tbody tr { animation: motion-drop var(--dur-base) var(--ease-out) backwards; }
</style>
