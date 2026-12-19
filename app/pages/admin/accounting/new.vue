<script setup lang="ts">
/**
 * New accounting template: its columns (type, required/optional, nullable/not nullable, default), how rows match
 * products, and how Calc works. "Save template" checks everything, then asks for the merchant (required) and opens
 * the new template's sheet. The draft is auto-saved on this device.
 */
import { computed, nextTick, reactive, ref } from 'vue'
import { ArrowDown, ArrowLeft, ArrowUp, FileUp, LoaderCircle, Plus, Save, Trash2 } from '@lucide/vue'
import AdminShell from '../../../components/AdminShell.vue'
import AccountingRulesEditor from '../../../components/accounting/AccountingRulesEditor.vue'
import MerchantPickerModal from '../../../components/accounting/MerchantPickerModal.vue'
import { useAccountingApi } from '../../../composables/useAccountingApi'
import { useAppPreferences } from '../../../composables/useAppPreferences'
import { useAutosave } from '../../../composables/useAutosave'
import { ACCOUNTING_REASON_KEYS } from '../../../i18n/accounting'
import { ApiError } from '../../../utils/apiError'
import {
  COLUMN_TYPES, DEFAULT_NOW, DEFAULT_TODAY, columnLetter, templatePayload, draftProblems, emptyDraft, guessRoles, isTemplateDraft, newColumn,
  renameColumn, type ColumnType, type DraftColumn, type MatchAttribute,
} from '../../../utils/accounting'

useSeoMeta({ title: 'New accounting template · AI Warehouse', description: 'Create an accounting template.' })

const api = useAccountingApi()
const { t } = useAppPreferences()
const createdNotice = useState<string>('accounting.notice', () => '')
const draft = reactive(emptyDraft())
const showErrors = ref(false)
const serverErrors = reactive<Record<string, string>>({})
const reading = ref(false)
const readNotice = ref('')
const readError = ref('')
const picking = ref(false)
const saving = ref(false)
const saveError = ref('')
const confirmDiscard = ref(false)
const form = ref<HTMLElement | null>(null)
const nudging = ref(false)

const autosave = useAutosave('accounting.newTemplate', () => draft, saved => { if (isTemplateDraft(saved)) Object.assign(draft, saved) })

const problems = computed<Record<string, string>>(() => ({ ...(showErrors.value ? draftProblems(draft) : {}), ...serverErrors }))
const columnOptions = computed(() => draft.columns.map((column, index) => ({ key: column.key, label: `${columnLetter(index)} · ${column.name.trim() || '—'}` })))
const problem = (key: string) => (problems.value[key] ? t(problems.value[key]!) : '')

/* ---------------------------------------------------------------- columns */
function addColumn() {
  draft.columns.push(newColumn(draft))
  void nextTick(() => form.value?.querySelector<HTMLInputElement>('.ac-col-row:last-child input')?.focus())
}
const clearServer = (key: string) => { delete serverErrors[key] }
function onName(column: DraftColumn, name: string) {
  renameColumn(column, name)
  clearServer(`column:${column.key}`)
}
function onType(column: DraftColumn, type: ColumnType) {
  column.data_type = type
  column.typeChosen = true
  if ((column.default_value === DEFAULT_TODAY && type !== 'date') || (column.default_value === DEFAULT_NOW && type !== 'datetime')) column.default_value = null
}
type DefaultKind = 'none' | 'today' | 'now' | 'text'
const defaultKind = (column: DraftColumn): DefaultKind => (column.default_value === null ? 'none' : column.default_value === DEFAULT_TODAY ? 'today' : column.default_value === DEFAULT_NOW ? 'now' : 'text')
const defaultChoices = (column: DraftColumn): DefaultKind[] => (column.data_type === 'date' ? ['none', 'today', 'text'] : column.data_type === 'datetime' ? ['none', 'now', 'text'] : ['none', 'text'])
function setDefault(column: DraftColumn, kind: DefaultKind) {
  column.default_value = kind === 'none' ? null : kind === 'today' ? DEFAULT_TODAY : kind === 'now' ? DEFAULT_NOW : ''
}
function move(index: number, step: number) {
  const target = index + step
  if (target < 0 || target >= draft.columns.length) return
  const [column] = draft.columns.splice(index, 1)
  draft.columns.splice(target, 0, column!)
}
function removeColumn(index: number) {
  const [column] = draft.columns.splice(index, 1)
  if (!column) return
  draft.match_rules = draft.match_rules.filter(rule => rule.column !== column.key)
  for (const role of ['quantity', 'revenue', 'cost', 'fees', 'date'] as const) if (draft.calc_settings[role] === column.key) draft.calc_settings[role] = null
}

/** A sample file's header row becomes the columns (types from their names); roles and a first rule are guessed. */
async function readColumns(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  reading.value = true
  readError.value = readNotice.value = ''
  try {
    const { columns } = await api.columnsFromFile(file)
    const existing = new Set(draft.columns.map(column => column.name.trim().toLowerCase()))
    for (const item of columns) {
      if (existing.has(item.name.trim().toLowerCase())) continue
      draft.columns.push({ ...newColumn(draft, item.name), data_type: item.data_type, default_value: item.default_value })
    }
    const guessed = guessRoles(draft.columns)
    for (const [role, key] of Object.entries(guessed)) {
      const field = role as keyof typeof guessed
      if (key && !draft.calc_settings[field]) (draft.calc_settings as unknown as Record<string, string>)[field] = key
    }
    if (!draft.match_rules.length) {
      const pick = (pattern: RegExp, attribute: MatchAttribute) => {
        const column = draft.columns.find(item => pattern.test(item.name.toLowerCase()))
        return column ? { column: column.key, attribute } : null
      }
      const rule = pick(/sku/, 'merchant_sku') ?? pick(/barcode|ean|upc|باركود/, 'barcode') ?? pick(/product|item|name|المنتج|الصنف/, 'product_name')
      if (rule) draft.match_rules = [rule]
    }
    readNotice.value = t('acColumnsRead').replace('{count}', String(columns.length)).replace('{name}', file.name)
  } catch (cause) {
    readError.value = errorText(cause)
  } finally {
    reading.value = false
  }
}

/* ---------------------------------------------------------------- save */
function errorText(cause: unknown) {
  if (cause instanceof ApiError) {
    const key = ACCOUNTING_REASON_KEYS[String(cause.detail?.reason ?? '')]
    if (key) return t(key)
  }
  return cause instanceof Error ? cause.message : String(cause)
}

async function focusFirstInvalid() {
  await nextTick()
  const target = form.value?.querySelector<HTMLElement>('[aria-invalid="true"], [data-invalid="true"]')
  target?.focus({ preventScroll: true })
  target?.scrollIntoView({ block: 'center', behavior: 'smooth' })
  nudging.value = false
  await nextTick()
  nudging.value = true
  setTimeout(() => { nudging.value = false }, 450)
}

/** Every field is checked here first; only a complete template asks for its merchant. */
function save() {
  showErrors.value = true
  saveError.value = ''
  if (Object.keys(problems.value).length) return focusFirstInvalid()
  picking.value = true
}

async function create(merchantId: string) {
  saving.value = true
  saveError.value = ''
  try {
    const template = await api.createTemplate(templatePayload(draft, merchantId))
    await autosave.clear()
    createdNotice.value = t('acTemplateCreated').replace('{name}', template.name)
    await navigateTo(`/admin/accounting/${template.id}`)
  } catch (cause) {
    const reason = cause instanceof ApiError ? String(cause.detail?.reason ?? '') : ''
    if (reason === 'template_name_taken' || reason === 'column_repeated') {
      picking.value = false
      if (reason === 'template_name_taken') serverErrors.name = 'acTemplateNameTaken'
      else draft.columns.filter(column => (cause as ApiError).detail?.values instanceof Array && ((cause as ApiError).detail!.values as string[]).includes(column.name))
        .forEach(column => { serverErrors[`column:${column.key}`] = 'acColumnRepeated' })
      await focusFirstInvalid()
    } else {
      saveError.value = errorText(cause)
    }
  } finally {
    saving.value = false
  }
}

async function discard() {
  if (!confirmDiscard.value) { confirmDiscard.value = true; return }
  Object.assign(draft, emptyDraft())
  showErrors.value = false
  confirmDiscard.value = false
  for (const key of Object.keys(serverErrors)) delete serverErrors[key]
  await autosave.clear()
}
</script>

<template>
  <AdminShell active="accounting" :title="t('acNewTemplate')" :subtitle="t('acNewTemplateSubtitle')">
    <NuxtLink to="/admin/accounting" class="ac-back"><ArrowLeft class="flip-rtl" :size="15" />{{ t('acBack') }}</NuxtLink>

    <form ref="form" :class="['ac-new', { nudge: nudging }]" novalidate @submit.prevent="save">
      <section class="ac-card">
        <label class="ac-field ac-name" :class="{ invalid: problem('name') }">
          <span>{{ t('acTemplateName') }} *</span>
          <input v-model="draft.name" maxlength="160" dir="auto" :placeholder="t('acTemplateNameHint')" :aria-invalid="Boolean(problem('name'))" @input="clearServer('name')">
          <small v-if="problem('name')" class="ac-error">{{ problem('name') }}</small>
        </label>
      </section>

      <section class="ac-card">
        <div class="ac-card-head">
          <div><h2>{{ t('acColumns') }}</h2><p>{{ t('acColumnsHint') }}</p></div>
          <div class="ac-card-actions">
            <label class="ac-btn small ac-file-btn" :title="t('acReadFromFileHint')">
              <LoaderCircle v-if="reading" class="ac-spin" :size="15" /><FileUp v-else :size="15" />{{ t('acReadFromFile') }}
              <input type="file" accept=".xlsx,.csv,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" :disabled="reading" @change="readColumns">
            </label>
            <button type="button" class="ac-btn small" @click="addColumn"><Plus :size="15" />{{ t('acAddColumn') }}</button>
          </div>
        </div>
        <Transition name="notice-fade"><p v-if="readNotice" class="ac-notice" role="status">{{ readNotice }}</p></Transition>
        <p v-if="readError" class="ac-alert" role="alert">{{ readError }}</p>

        <div v-if="draft.columns.length" class="ac-col-head" aria-hidden="true">
          <span /><span>{{ t('acColumnName') }}</span><span>{{ t('acType') }}</span><span :title="t('acRequiredHint')">{{ t('acRequired') }} / {{ t('acOptional') }}</span>
          <span :title="t('acNullableHint')">{{ t('acNullable') }} / {{ t('acNotNullable') }}</span><span :title="t('acDefaultHint')">{{ t('acDefault') }}</span><span />
        </div>
        <TransitionGroup tag="ol" name="stock-row" class="ac-cols">
          <li v-for="(column, index) in draft.columns" :key="column.key" class="ac-col-row">
            <span class="ac-col-letter">{{ columnLetter(index) }}</span>
            <label class="ac-field" :class="{ invalid: problem(`column:${column.key}`) }">
              <span class="ac-mobile-label">{{ t('acColumnName') }}</span>
              <input :value="column.name" maxlength="120" dir="auto" :placeholder="t('acColumnName')" :aria-label="`${t('acColumnName')} ${columnLetter(index)}`"
                     :aria-invalid="Boolean(problem(`column:${column.key}`))" @input="onName(column, ($event.target as HTMLInputElement).value)">
              <small v-if="problem(`column:${column.key}`)" class="ac-error">{{ problem(`column:${column.key}`) }}</small>
            </label>
            <label class="ac-field">
              <span class="ac-mobile-label">{{ t('acType') }}</span>
              <select :value="column.data_type" :aria-label="t('acType')" @change="onType(column, ($event.target as HTMLSelectElement).value as ColumnType)">
                <option v-for="type in COLUMN_TYPES" :key="type" :value="type">{{ t(`acType_${type}`) }}</option>
              </select>
            </label>
            <div class="ac-seg" role="group" :aria-label="t('acRequiredHint')">
              <button type="button" :aria-pressed="column.required" @click="column.required = true">{{ t('acRequired') }}</button>
              <button type="button" :aria-pressed="!column.required" @click="column.required = false">{{ t('acOptional') }}</button>
            </div>
            <div class="ac-seg" role="group" :aria-label="t('acNullableHint')">
              <button type="button" :aria-pressed="column.nullable" @click="column.nullable = true">{{ t('acNullable') }}</button>
              <button type="button" :aria-pressed="!column.nullable" @click="column.nullable = false">{{ t('acNotNullable') }}</button>
            </div>
            <div class="ac-default">
              <select :value="defaultKind(column)" :aria-label="t('acDefault')" :title="t('acDefaultHint')" @change="setDefault(column, ($event.target as HTMLSelectElement).value as DefaultKind)">
                <option v-for="kind in defaultChoices(column)" :key="kind" :value="kind">{{ t({ none: 'acDefaultNone', today: 'acDefaultToday', now: 'acDefaultNow', text: 'acDefaultText' }[kind]) }}</option>
              </select>
              <input v-if="defaultKind(column) === 'text'" v-model="column.default_value" maxlength="120" dir="auto" :aria-label="t('acDefaultText')">
            </div>
            <span class="ac-col-actions">
              <button type="button" class="ac-icon-btn" :disabled="index === 0" :aria-label="t('acMoveBefore')" :title="t('acMoveBefore')" @click="move(index, -1)"><ArrowUp :size="15" /></button>
              <button type="button" class="ac-icon-btn" :disabled="index === draft.columns.length - 1" :aria-label="t('acMoveAfter')" :title="t('acMoveAfter')" @click="move(index, 1)"><ArrowDown :size="15" /></button>
              <button type="button" class="ac-icon-btn danger" :aria-label="t('acRemoveColumn')" :title="t('acRemoveColumn')" @click="removeColumn(index)"><Trash2 :size="15" /></button>
            </span>
          </li>
        </TransitionGroup>
        <div v-if="!draft.columns.length" class="ac-empty ac-cols-empty">
          <p :class="{ 'ac-error': problem('columns') }" :data-invalid="Boolean(problem('columns'))" tabindex="-1">{{ problem('columns') || t('acReadFromFileHint') }}</p>
          <button type="button" class="ac-btn small" @click="addColumn"><Plus :size="15" />{{ t('acAddColumn') }}</button>
        </div>
      </section>

      <AccountingRulesEditor v-model:rules="draft.match_rules" v-model:calc="draft.calc_settings" :columns="columnOptions" :problems="problems" />

      <div class="ac-footer">
        <p v-if="showErrors && Object.keys(problems).length" class="ac-error" role="alert">{{ t('acFixErrors') }}</p>
        <button type="button" :class="['ac-btn', { danger: confirmDiscard }]" @click="discard"><Trash2 :size="15" />{{ confirmDiscard ? t('invDiscardConfirm') : t('invDiscard') }}</button>
        <button type="submit" class="ac-btn primary"><Save :size="15" />{{ t('acSaveTemplate') }}</button>
      </div>
    </form>

    <MerchantPickerModal v-if="picking" :busy="saving" :error="saveError" @close="picking = false" @confirm="create" />
  </AdminShell>
</template>

<style src="../../../assets/css/accounting.css"></style>
<style scoped>
.ac-back { display: inline-flex; align-items: center; gap: 6px; margin: 0 0 14px; color: var(--muted); font-size: 13px; font-weight: 700; text-decoration: none; }
.ac-back:hover { color: var(--accent-text); }
.ac-name { max-width: 520px; }
.ac-file-btn { position: relative; overflow: hidden; }
.ac-file-btn input { position: absolute; inset: 0; opacity: 0; cursor: pointer; }
/* Fixed widths for the two-way choices, so the header lines up with every row (in both languages). */
.ac-col-head, .ac-col-row { display: grid; grid-template-columns: 34px minmax(160px, 1.4fr) minmax(130px, .9fr) 176px 196px minmax(140px, .9fr) 116px; gap: 10px; align-items: start; }
.ac-col-row .ac-seg { width: 100%; }
.ac-col-row .ac-seg button { flex: 1; padding: 0 6px; }
.ac-col-head { padding: 0 10px 6px; color: var(--muted); font-size: 11.5px; font-weight: 800; letter-spacing: .02em; text-transform: uppercase; }
.ac-cols { position: relative; display: block; margin: 0; padding: 0; list-style: none; }
.ac-col-row { padding: 10px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); animation: motion-drop var(--dur-base) var(--ease-out) backwards; }
.ac-col-row + .ac-col-row { margin-top: 8px; }
.ac-col-letter { min-height: 40px; display: grid; place-items: center; border-radius: var(--radius-sm); background: var(--panel); color: var(--muted); font-size: 12px; font-weight: 800; }
.ac-col-row .ac-seg { min-height: 40px; align-items: center; }
.ac-default { display: grid; gap: 6px; }
.ac-default select, .ac-default input { min-height: 40px; padding: 0 10px; border-radius: var(--radius-sm); font: inherit; font-size: 13px; }
.ac-col-actions { display: flex; gap: 4px; min-height: 40px; align-items: center; }
.ac-mobile-label { display: none; }
.ac-cols-empty { padding: 26px 10px; }
.ac-footer { position: sticky; bottom: 0; z-index: 5; display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 10px; margin: 0 -4px; padding: 12px 4px; border-top: 1px solid var(--line); background: color-mix(in srgb, var(--bg, var(--panel)) 92%, transparent); backdrop-filter: blur(6px); }
.ac-footer .ac-error { margin-inline-end: auto; }
.nudge [aria-invalid='true'], .nudge [data-invalid='true'] { animation: motion-nudge .34s var(--ease-out); }
html[dir='rtl'] .flip-rtl { transform: scaleX(-1); }
@media (max-width: 1100px) {
  .ac-col-head { display: none; }
  .ac-col-row { grid-template-columns: 34px minmax(0, 1fr) minmax(0, 1fr); }
  .ac-col-row > :nth-child(n+4) { grid-column: 2 / -1; }
  .ac-mobile-label { display: block; }
  /* The two-way choices fit their column: a long label wraps instead of pushing past the screen. */
  .ac-col-row .ac-seg { min-width: 0; }
  .ac-col-row .ac-seg button { min-width: 0; padding-block: 4px; white-space: normal; line-height: 1.25; }
}
@media (max-width: 560px) {
  /* Phones: each setting of a column on its own line, beside the column's letter. */
  .ac-col-row { grid-template-columns: 34px minmax(0, 1fr); }
  .ac-col-row > :nth-child(n+2) { grid-column: 2; }
}
</style>
