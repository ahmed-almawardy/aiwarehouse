<script setup lang="ts">
/**
 * A template's sheet: its rows (a page of 100 at a time) in a spreadsheet grid. Cells are edited in place and saved at
 * once; a column header opens its settings (name, type, required, nullable, default); "+" adds a column. Upload adds a
 * file's rows (cells that break a rule turn red and their rows are left out of Calc), and asks first when the sheet has
 * some of them already. On the right: Download (the sheet or the Calc result as .xlsx) and Calc: what each product made,
 * for one month or all, with the purchase prices to type and the file's SKUs to link to products.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import {
  AlertTriangle, ArrowLeft, Calculator, ChevronDown, ChevronLeft, ChevronRight, Download, FileSpreadsheet, FileUp, LoaderCircle, Plus,
  Settings2, Store, Trash2, X,
} from '@lucide/vue'
import AdminShell from '../../../components/AdminShell.vue'
import AccountingRulesEditor from '../../../components/accounting/AccountingRulesEditor.vue'
import AccountingSheet from '../../../components/accounting/AccountingSheet.vue'
import CalcPanel from '../../../components/accounting/CalcPanel.vue'
import ColumnMenu from '../../../components/accounting/ColumnMenu.vue'
import LinkSkuModal from '../../../components/accounting/LinkSkuModal.vue'
import MerchantPickerModal from '../../../components/accounting/MerchantPickerModal.vue'
import {
  useAccountingApi, type AccountingRow, type AccountingRowsPage, type AccountingTemplate, type AccountingUploadSummary, type CalcResult, type ColumnPatch,
} from '../../../composables/useAccountingApi'
import { useAppPreferences } from '../../../composables/useAppPreferences'
import { useCurrentUser } from '../../../composables/useCurrentUser'
import { canUseAccounting } from '../../../utils/access'
import { useConfirm } from '../../../composables/useConfirm'
import { useAutosave } from '../../../composables/useAutosave'
import { useFieldErrors } from '../../../composables/useFieldErrors'
import { ACCOUNTING_REASON_KEYS } from '../../../i18n/accounting'
import { ApiError } from '../../../utils/apiError'
import { FILE_TYPES, columnLetter, draftProblems, fillText, type CalcSettings, type MatchRule } from '../../../utils/accounting'

useSeoMeta({ title: 'Accounting sheet · AI Warehouse', description: 'Transactions of an accounting template and profit or loss per product.' })

const PAGE_SIZE = 100
const route = useRoute()
const id = computed(() => String(route.params.id))
const api = useAccountingApi()
const currentUser = useCurrentUser()
const accountingAllowed = () => currentUser.load().then(user => canUseAccounting(user.role), () => false)
const { t, locale, intlLocale } = useAppPreferences()
const { confirm } = useConfirm()
const sharedNotice = useState<string>('accounting.notice', () => '')
/** The file a new template's columns were read from: its rows are added when the sheet opens (new.vue). */
const fileToAdd = useState<{ templateId: string; file: File } | null>('accounting.fileToAdd', () => null)

const template = ref<AccountingTemplate | null>(null)
const rows = ref<AccountingRowsPage | null>(null)
const page = ref(0)
const onlyInvalid = ref(false)
const loading = ref(true)
const error = ref('')
const notice = ref(sharedNotice.value)
sharedNotice.value = ''
const sheet = ref<InstanceType<typeof AccountingSheet> | null>(null)

const uploading = ref(false)
const uploadSummary = ref<AccountingUploadSummary | null>(null)
const repeated = shallowRef<{ file: File; rows: number; total: number } | null>(null) // rows the sheet has already: add them again?
const menu = ref<{ columnId: string | null; anchor: DOMRect } | null>(null)
const columnBusy = ref(false)
const columnError = ref('')
const downloadOpen = ref(false)
const downloading = ref<'export' | 'calc' | null>(null)
const calc = ref<{ open: boolean; loading: boolean; result: CalcResult | null; error: string }>({ open: false, loading: false, result: null, error: '' })
const month = ref<string | null>(null)
const linking = ref(false)

const settings = ref<{ name: string; match_rules: MatchRule[]; calc_settings: CalcSettings } | null>(null)
const settingsShowErrors = ref(false)
const settingsBusy = ref(false)
const settingsError = ref('')
const pickingMerchant = ref(false)
const merchantBusy = ref(false)
const merchantError = ref('')

useAutosave(`accounting.sheet.${id.value}`, () => ({ page: page.value, onlyInvalid: onlyInvalid.value, month: month.value }), saved => {
  if (typeof saved.page === 'number') page.value = saved.page
  if (typeof saved.onlyInvalid === 'boolean') onlyInvalid.value = saved.onlyInvalid
  if (typeof saved.month === 'string') month.value = saved.month
})

const pages = computed(() => Math.max(1, Math.ceil((rows.value?.total ?? 0) / PAGE_SIZE)))
const formatNumber = (value: number) => value.toLocaleString(intlLocale.value)
const fill = (key: string, values: Record<string, string>) => fillText(t(key), values)
const nameList = (names: string[]) => names.join(locale.value === 'ar' ? '، ' : ', ')
const menuColumn = computed(() => (menu.value?.columnId ? template.value?.columns.find(column => column.id === menu.value!.columnId) ?? null : null))
const menuIndex = computed(() => (menuColumn.value ? template.value!.columns.indexOf(menuColumn.value) : template.value?.columns.length ?? 0))
const settingsColumns = computed(() => (template.value?.columns ?? []).map((column, index) => ({ key: column.id, label: `${columnLetter(index)} · ${column.name}` })))
const settingsProblems = computed(() => {
  if (!settings.value || !template.value || !settingsShowErrors.value) return {}
  const columns = template.value.columns.map(column => ({ key: column.id, name: column.name, data_type: column.data_type, required: column.required, nullable: column.nullable, default_value: column.default_value }))
  return draftProblems({ ...settings.value, columns, nextKey: 0 })
})
const rangeText = computed(() => {
  if (!rows.value?.total) return ''
  const first = rows.value.offset + 1
  return `${formatNumber(first)}–${formatNumber(rows.value.offset + rows.value.items.length)} / ${formatNumber(rows.value.total)}`
})

function errorText(cause: unknown) {
  if (cause instanceof ApiError) {
    const key = ACCOUNTING_REASON_KEYS[String(cause.detail?.reason ?? '')]
    if (key) return t(key)
  }
  return cause instanceof Error ? cause.message : String(cause)
}

async function loadTemplate() {
  template.value = await api.getTemplate(id.value)
}

async function loadRows(target = page.value) {
  const result = await api.getRows(id.value, { limit: PAGE_SIZE, offset: target * PAGE_SIZE, onlyInvalid: onlyInvalid.value })
  if (!result.items.length && target > 0 && result.total) return loadRows(Math.max(0, Math.ceil(result.total / PAGE_SIZE) - 1))
  page.value = target
  rows.value = result
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    await loadTemplate()
    await loadRows()
  } catch (cause) {
    error.value = errorText(cause)
  } finally {
    loading.value = false
  }
}

async function goPage(next: number) {
  if (next < 0 || next >= pages.value) return
  try { await loadRows(next) } catch (cause) { error.value = errorText(cause) }
}

async function toggleProblems() {
  onlyInvalid.value = !onlyInvalid.value
  try { await loadRows(0) } catch (cause) { error.value = errorText(cause) }
}

/* ---------------------------------------------------------------- cells and rows */
async function commit(row: AccountingRow, columnId: string, value: string) {
  const before = { cells: row.cells, problems: row.problems }
  const wasBad = Object.keys(row.problems).length > 0
  row.cells = { ...row.cells, [columnId]: value }
  try {
    const saved = await api.updateRow(id.value, row.id, { [columnId]: value })
    row.cells = saved.cells
    row.problems = saved.problems
    const isBad = Object.keys(saved.problems).length > 0
    if (rows.value && wasBad !== isBad) rows.value.invalid_total += isBad ? 1 : -1
  } catch (cause) {
    Object.assign(row, before)
    error.value = errorText(cause)
  }
}

async function addRow() {
  try {
    const created = await api.addRow(id.value)
    if (onlyInvalid.value) onlyInvalid.value = false
    await loadRows(Math.floor(((created.number ?? 1) - 1) / PAGE_SIZE))
    await loadTemplate()
    await nextTick()
    const index = rows.value?.items.findIndex(row => row.id === created.id) ?? -1
    if (index >= 0) { sheet.value?.select(index, 0); void sheet.value?.startEdit() }
  } catch (cause) {
    error.value = errorText(cause)
  }
}

async function deleteRow(row: AccountingRow) {
  if (!await confirm({ message: t('confirmDeleteRow') })) return
  try {
    await api.deleteRows(id.value, [row.id])
    await Promise.all([loadRows(), loadTemplate()])
  } catch (cause) {
    error.value = errorText(cause)
  }
}

/* ---------------------------------------------------------------- columns */
function openColumn(columnId: string | null, anchor: DOMRect) {
  if (menu.value && menu.value.columnId === columnId) { menu.value = null; return }
  columnError.value = ''
  menu.value = { columnId, anchor }
}

async function columnChange(action: () => Promise<AccountingTemplate>, close = true) {
  columnBusy.value = true
  columnError.value = ''
  try {
    template.value = await action()
    if (close) menu.value = null
    await loadRows()
  } catch (cause) {
    columnError.value = errorText(cause)
  } finally {
    columnBusy.value = false
  }
}
const applyColumn = (patch: ColumnPatch & { name: string }) => columnChange(() => (menu.value?.columnId
  ? api.updateColumn(id.value, menu.value.columnId, patch)
  : api.addColumn(id.value, { name: patch.name, data_type: patch.data_type!, required: patch.required!, nullable: patch.nullable!, default_value: patch.default_value ?? null })))
const moveColumn = (position: number) => columnChange(() => api.updateColumn(id.value, menu.value!.columnId!, { position }))
async function removeColumn() {
  if (!await confirm({ message: t('confirmDeleteColumn') })) return
  await columnChange(() => api.deleteColumn(id.value, menu.value!.columnId!))
}

/* ---------------------------------------------------------------- upload, calc, download */
function chooseFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file) void upload(file)
}
/** Add a file's rows. Unless told what to do with them, rows the sheet has already are asked about first. */
async function upload(file: File, again: 'ask' | 'add' | 'skip' = 'ask') {
  repeated.value = null
  uploading.value = true
  uploadSummary.value = null
  error.value = ''
  try {
    const before = rows.value?.row_total ?? 0
    uploadSummary.value = await api.upload(id.value, file, again)
    onlyInvalid.value = false
    await loadTemplate()
    await loadRows(uploadSummary.value.imported ? Math.floor(before / PAGE_SIZE) : page.value)
  } catch (cause) {
    const detail = cause instanceof ApiError ? cause.detail : undefined
    if (detail?.reason === 'rows_repeated') {
      const [found = 0, total = 0] = (detail.values as string[]).map(Number)
      repeated.value = { file, rows: found, total }
      void nextTick(() => repeatedDialog.value?.querySelector<HTMLButtonElement>('.primary')?.focus())
    } else {
      error.value = errorText(cause)
    }
  } finally {
    uploading.value = false
  }
}
const repeatedDialog = ref<HTMLElement | null>(null)

let calcRequest = 0
let latestCalc: Promise<boolean> = Promise.resolve(true)
const runCalc = () => (latestCalc = calculate())
/** Work the result out (again): the one shown stays until the new one is there, and only the latest counts. */
async function calculate(): Promise<boolean> {
  const mine = ++calcRequest
  calc.value.open = true
  calc.value.loading = true
  calc.value.error = ''
  try {
    let result = await api.calc(id.value, month.value)
    if (month.value && mine === calcRequest && !result.months.some(item => item.month === month.value)) { // its rows are gone
      month.value = null
      result = await api.calc(id.value)
    }
    if (mine === calcRequest) calc.value.result = result
    return true
  } catch (cause) {
    if (mine !== calcRequest) return false
    if (month.value && cause instanceof ApiError && cause.detail?.reason === 'no_date_column') { month.value = null; return calculate() }
    Object.assign(calc.value, { error: errorText(cause), result: null })
    return false
  } finally {
    if (mine === calcRequest) calc.value.loading = false
  }
}
function openCalc() {
  calc.value.result = null
  linking.value = false
  void runCalc()
}
function chooseMonth(chosen: string | null) {
  month.value = chosen
  void runCalc()
}
/** What a unit costs, typed beside a product: from the month on the page, or always when it shows every month. */
async function savePrice(propIds: string[], price: string | null): Promise<string | null> {
  try {
    await api.setPurchasePrice(propIds, price, month.value)
  } catch (cause) {
    return errorText(cause) // shown under the price
  }
  await runCalc()
  await latestCalc // another price may have been typed meanwhile: its result has both
  return null
}
function closeLinking(changed: boolean) {
  linking.value = false
  if (changed) void runCalc()
}

async function download(kind: 'export' | 'calc') {
  downloadOpen.value = false
  downloading.value = kind
  try {
    await api.download(id.value, kind, locale.value, `${template.value?.name || 'sheet'}.xlsx`, kind === 'calc' ? month.value : null)
  } catch (cause) {
    if (kind === 'calc' && calc.value.open) calc.value.error = errorText(cause)
    else error.value = errorText(cause)
  } finally {
    downloading.value = null
  }
}
const closeDownloads = (event: MouseEvent) => { if (!(event.target as HTMLElement).closest('.sp-download')) downloadOpen.value = false }

/* ---------------------------------------------------------------- settings */
const nameErrors = useFieldErrors(() => ({ name: [settings.value?.name ?? '', t(settings.value?.name.trim() ? '' : 'acFieldRequired')] }))
/** At the bottom: the save's failure, or that there is something red above, until it is fixed. */
const settingsNote = computed(() => settingsError.value || (settingsShowErrors.value && Object.keys(settingsProblems.value).length ? t('acFixErrors') : ''))
const settingsDialog = ref<HTMLElement | null>(null)
let backToCalc = false // opened from the result: closing them shows it again
function openSettings() {
  if (!template.value) return
  backToCalc = calc.value.open
  calc.value.open = false
  void nextTick(() => settingsDialog.value?.querySelector<HTMLInputElement>('input')?.focus())
  settings.value = {
    name: template.value.name, match_rules: template.value.match_rules.map(rule => ({ ...rule })),
    calc_settings: { ...template.value.calc_settings, fees: [...template.value.calc_settings.fees] },
  }
  settingsShowErrors.value = false
  settingsError.value = ''
  nameErrors.reset()
}

function closeSettings() {
  settings.value = null
  if (backToCalc) void runCalc() // the merchant may have been changed: that is saved at once
}
/** Escape closes the settings only: not the merchants over them, nor the result that comes back under them. */
function escapeSettings(event: KeyboardEvent) {
  if (pickingMerchant.value) return
  event.stopPropagation()
  closeSettings()
}

async function saveSettings() {
  if (!settings.value) return
  settingsShowErrors.value = true
  settingsError.value = ''
  if (!nameErrors.check() || Object.keys(settingsProblems.value).length) return
  settingsBusy.value = true
  try {
    template.value = await api.updateTemplate(id.value, { name: settings.value.name.trim(), match_rules: settings.value.match_rules, calc_settings: settings.value.calc_settings })
    settings.value = null
    if (backToCalc) openCalc()
    else notice.value = t('acSettingsSaved')
  } catch (cause) {
    const text = errorText(cause)
    if (text === t('acTemplateNameTaken')) nameErrors.fail(text, 'name')
    else settingsError.value = text
  } finally {
    settingsBusy.value = false
  }
}

async function changeMerchant(merchantId: string) {
  merchantBusy.value = true
  merchantError.value = ''
  try {
    template.value = await api.updateTemplate(id.value, { merchant_id: merchantId })
    pickingMerchant.value = false
  } catch (cause) {
    merchantError.value = errorText(cause)
  } finally {
    merchantBusy.value = false
  }
}

async function deleteTemplate() {
  const name = template.value?.name ?? ''
  if (!await confirm({ message: t('confirmDeleteTemplate').replace('{name}', name) })) return
  try {
    await api.deleteTemplate(id.value)
    sharedNotice.value = t('acTemplateDeleted').replace('{name}', name)
    await navigateTo('/admin/accounting')
  } catch (cause) {
    settingsError.value = errorText(cause)
  }
}

let noticeTimer: ReturnType<typeof setTimeout> | undefined
onMounted(() => {
  void accountingAllowed().then(async allowed => { // others see AdminShell's "access restricted" card
    if (!allowed) return
    await load()
    const added = fileToAdd.value
    fileToAdd.value = null
    if (added?.templateId === id.value && template.value) await upload(added.file)
  })
  document.addEventListener('mousedown', closeDownloads)
  if (notice.value) noticeTimer = setTimeout(() => { notice.value = '' }, 6000)
})
onBeforeUnmount(() => { document.removeEventListener('mousedown', closeDownloads); clearTimeout(noticeTimer) })
</script>

<template>
  <AdminShell active="accounting" :title="template?.name || t('accounting')" :subtitle="t('acSubtitle')">
    <div class="sp-head">
      <div class="sp-info">
        <NuxtLink to="/admin/accounting" class="sp-back"><ArrowLeft class="flip-rtl" :size="15" />{{ t('acBack') }}</NuxtLink>
        <template v-if="template">
          <span class="sp-chip"><Store :size="13" /><bdi>{{ template.merchant.name || '—' }}</bdi></span>
          <span class="sp-chip"><FileSpreadsheet :size="13" />{{ t('acRowsTotal').replace('{count}', formatNumber(rows?.row_total ?? template.row_count)) }}</span>
          <button v-if="rows?.invalid_total || onlyInvalid" type="button" class="sp-chip sp-problems" :aria-pressed="onlyInvalid" :title="t('acOnlyProblems')" @click="toggleProblems">
            <AlertTriangle :size="13" />{{ t('acProblemRows').replace('{count}', formatNumber(rows?.invalid_total ?? 0)) }}<X v-if="onlyInvalid" :size="13" />
          </button>
        </template>
      </div>
      <div v-if="template" class="sp-actions">
        <label class="ac-btn sp-upload" :class="{ busy: uploading }">
          <LoaderCircle v-if="uploading" class="ac-spin" :size="15" /><FileUp v-else :size="15" />{{ uploading ? t('acUploading') : t('acUpload') }}
          <input type="file" :accept="FILE_TYPES" :disabled="uploading" :aria-label="t('acUpload')" @change="chooseFile">
        </label>
        <button type="button" class="ac-btn" @click="openSettings"><Settings2 :size="15" />{{ t('acSettings') }}</button>
        <div class="sp-download">
          <button type="button" class="ac-btn" :aria-expanded="downloadOpen" aria-haspopup="menu" :disabled="Boolean(downloading)" @click="downloadOpen = !downloadOpen">
            <LoaderCircle v-if="downloading" class="ac-spin" :size="15" /><Download v-else :size="15" />{{ t('acDownload') }}<ChevronDown :size="14" />
          </button>
          <CollapseTransition>
          <div v-if="downloadOpen" class="sp-menu" role="menu">
            <button type="button" role="menuitem" @click="download('export')"><FileSpreadsheet :size="15" />{{ t('acDownloadSheet') }}</button>
            <button type="button" role="menuitem" @click="download('calc')"><Calculator :size="15" />{{ t('acDownloadCalc') }}</button>
          </div>
          </CollapseTransition>
        </div>
        <button type="button" class="ac-btn primary sp-calc" :title="t('acCalcHint')" @click="openCalc"><Calculator :size="16" />{{ t('acCalc') }}</button>
      </div>
    </div>

    <Transition name="notice-fade"><p v-if="notice" class="ac-notice" role="status">{{ notice }}</p></Transition>
    <p v-if="error" class="ac-alert" role="alert"><span>{{ error }}</span><button type="button" class="ac-icon-btn sp-dismiss" :aria-label="t('close')" @click="error = ''"><X :size="14" /></button></p>
    <Transition name="notice-fade">
      <div v-if="uploadSummary" class="ac-notice sp-summary" role="status">
        <div>
          <strong>{{ t('acUploaded').replace('{count}', formatNumber(uploadSummary.imported)).replace('{name}', uploadSummary.filename) }}</strong>
          <ul>
            <li v-if="uploadSummary.skipped">{{ fill('acUploadSkipped', { count: formatNumber(uploadSummary.skipped) }) }}</li>
            <li v-if="uploadSummary.invalid_rows" class="sp-bad">{{ t('acUploadInvalid').replace('{count}', formatNumber(uploadSummary.invalid_rows)) }}</li>
            <li v-if="uploadSummary.missing_columns.length" :class="{ 'sp-bad': uploadSummary.missing_required.length }">{{ t('acUploadMissing').replace('{names}', nameList(uploadSummary.missing_columns)) }}</li>
            <li v-if="uploadSummary.extra_columns.length">{{ t('acUploadExtra').replace('{names}', nameList(uploadSummary.extra_columns)) }}</li>
          </ul>
        </div>
        <button type="button" class="ac-icon-btn sp-dismiss" :aria-label="t('close')" @click="uploadSummary = null"><X :size="14" /></button>
      </div>
    </Transition>

    <AppLoader v-if="loading && !template" />
    <template v-else-if="template && rows">
      <AccountingSheet ref="sheet" :columns="template.columns" :rows="rows.items" :open-column="menu ? menu.columnId ?? '' : null" @commit="commit" @column="openColumn" @delete-row="deleteRow" />
      <div v-if="!rows.items.length" class="ac-empty sp-empty">
        <FileSpreadsheet :size="28" />
        <strong>{{ onlyInvalid ? t('acNoProblemRows') : t('acEmptySheet') }}</strong>
      </div>
      <div class="sp-foot">
        <button type="button" class="ac-btn small" @click="addRow"><Plus :size="14" />{{ t('acAddRow') }}</button>
        <nav v-if="rows.total" class="sp-pager" :aria-label="t('acRowNumber')">
          <button type="button" class="ac-icon-btn" :disabled="page === 0" :aria-label="t('acPreviousRows')" @click="goPage(page - 1)"><ChevronLeft class="flip-rtl" :size="15" /></button>
          <span>{{ rangeText }}</span>
          <button type="button" class="ac-icon-btn" :disabled="page + 1 >= pages" :aria-label="t('acNextRows')" @click="goPage(page + 1)"><ChevronRight class="flip-rtl" :size="15" /></button>
        </nav>
      </div>
    </template>

    <CollapseTransition>
    <ColumnMenu
      v-if="menu && template"
      :key="menu.columnId ?? 'new'"
      :column="menuColumn"
      :index="menuIndex"
      :count="template.columns.length"
      :anchor="menu.anchor"
      :busy="columnBusy"
      :error="columnError"
      @close="menu = null"
      @apply="applyColumn"
      @move="moveColumn"
      @remove="removeColumn"
    />
    </CollapseTransition>

    <CalcPanel
      v-if="calc.open"
      :result="calc.result"
      :loading="calc.loading"
      :error="calc.error"
      :downloading="downloading === 'calc'"
      :save-price="savePrice"
      @close="calc.open = false"
      @download="download('calc')"
      @settings="openSettings"
      @problems="calc.open = false; onlyInvalid || toggleProblems()"
      @month="chooseMonth"
      @link="linking = true"
    />
    <LinkSkuModal v-if="linking && calc.result" :template-id="id" :skus="calc.result.unlinked" @close="closeLinking" @refresh="runCalc" />

    <div v-if="repeated" class="ac-backdrop" @click.self="repeated = null" @keydown.esc="repeated = null">
      <section ref="repeatedDialog" class="ac-modal" role="alertdialog" aria-modal="true" aria-labelledby="sp-repeated-title" aria-describedby="sp-repeated-text">
        <header><h2 id="sp-repeated-title">{{ t('acRepeatedTitle') }}</h2>
          <button type="button" class="ac-icon-btn" :aria-label="t('close')" @click="repeated = null"><X :size="16" /></button></header>
        <p id="sp-repeated-text" class="ac-modal-body sp-repeated">{{ fill(repeated.rows === repeated.total ? 'acRepeatedAll' : 'acRepeatedText', { repeated: formatNumber(repeated.rows), count: formatNumber(repeated.total), name: repeated.file.name }) }}</p>
        <footer>
          <button type="button" class="ac-btn" @click="upload(repeated.file, 'add')">{{ t('acRepeatedEvery') }}</button>
          <button v-if="repeated.rows < repeated.total" type="button" class="ac-btn primary" @click="upload(repeated.file, 'skip')">{{ fill('acRepeatedNew', { count: formatNumber(repeated.total - repeated.rows) }) }}</button>
          <button v-else type="button" class="ac-btn primary" @click="repeated = null">{{ t('acRepeatedNone') }}</button>
        </footer>
      </section>
    </div>

    <div v-if="settings && template" class="ac-backdrop" @click.self="closeSettings" @keydown.esc="escapeSettings">
      <section ref="settingsDialog" class="ac-modal wide" role="dialog" aria-modal="true" aria-labelledby="sp-settings-title">
        <header>
          <h2 id="sp-settings-title">{{ t('acSettings') }}</h2>
          <button type="button" class="ac-icon-btn" :aria-label="t('close')" @click="closeSettings"><X :size="16" /></button>
        </header>
        <div class="ac-modal-body">
          <div class="sp-settings-top">
            <label class="ac-field" :class="{ invalid: nameErrors.wrong('name') }">
              <span>{{ t('acTemplateName') }} *</span>
              <input v-model="settings.name" maxlength="160" dir="auto" v-bind="nameErrors.field('name')">
              <FieldError :errors="nameErrors" name="name" />
            </label>
            <div class="ac-field">
              <span>{{ t('acLinkedMerchant') }}</span>
              <div class="sp-merchant"><Store :size="15" /><bdi>{{ template.merchant.name }}</bdi>
                <button type="button" class="ac-btn small" @click="pickingMerchant = true">{{ t('acChangeMerchant') }}</button>
              </div>
            </div>
          </div>
          <AccountingRulesEditor v-model:rules="settings.match_rules" v-model:calc="settings.calc_settings" :columns="settingsColumns" :problems="settingsProblems" />
          <p v-if="settingsNote" class="ac-alert" role="alert">{{ settingsNote }}</p>
        </div>
        <footer>
          <button type="button" class="ac-btn danger sp-delete" @click="deleteTemplate"><Trash2 :size="15" />{{ t('acDeleteTemplate') }}</button>
          <button type="button" class="ac-btn" @click="closeSettings">{{ t('cancel') }}</button>
          <button type="button" class="ac-btn primary" :disabled="settingsBusy" @click="saveSettings"><LoaderCircle v-if="settingsBusy" class="ac-spin" :size="15" />{{ t('acApply') }}</button>
        </footer>
      </section>
    </div>

    <MerchantPickerModal
      v-if="pickingMerchant && template"
      :busy="merchantBusy"
      :error="merchantError"
      :initial-id="template.merchant.id"
      :initial-name="template.merchant.name"
      :confirm-label="t('acApply')"
      @close="pickingMerchant = false"
      @confirm="changeMerchant"
    />
  </AdminShell>
</template>

<style src="../../../assets/css/accounting.css"></style>
<style scoped>
.sp-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; margin: 0 0 14px; }
.sp-info { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.sp-back { display: inline-flex; align-items: center; gap: 6px; margin-inline-end: 6px; color: var(--muted); font-size: 13px; font-weight: 700; text-decoration: none; }
.sp-back:hover { color: var(--accent-text); }
.sp-chip { display: inline-flex; align-items: center; gap: 6px; min-height: 30px; padding: 0 11px; border: 1px solid var(--line); border-radius: 99px; background: var(--panel); color: var(--muted); font: inherit; font-size: 12.5px; font-weight: 700; }
.sp-problems { border-color: var(--danger); background: var(--danger-soft); color: var(--danger); cursor: pointer; }
.sp-problems[aria-pressed='true'] { box-shadow: 0 0 0 3px color-mix(in srgb, var(--danger) 20%, transparent); }
.sp-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-inline-start: auto; }
.sp-upload { position: relative; overflow: hidden; }
.sp-upload input { position: absolute; inset: 0; opacity: 0; cursor: pointer; }
.sp-upload.busy { pointer-events: none; opacity: .7; }
.sp-download { position: relative; }
.sp-menu { position: absolute; top: calc(100% + 6px); inset-inline-end: 0; z-index: 30; min-width: 230px; display: grid; padding: 6px; border: 1px solid var(--line-strong); border-radius: var(--radius-md); background: var(--panel); box-shadow: 0 18px 50px rgb(0 0 0 / .25); }
.sp-menu button { display: flex; align-items: center; gap: 9px; min-height: 38px; padding: 0 11px; border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--text); font: inherit; font-size: 13.5px; font-weight: 650; text-align: start; cursor: pointer; }
.sp-menu button:hover, .sp-menu button:focus-visible { background: var(--accent-soft); color: var(--accent-text); }
.sp-calc { min-width: 104px; }
.ac-alert { align-items: center; justify-content: space-between; }
.sp-dismiss { width: 26px; height: 26px; flex: none; }
.sp-summary { justify-content: space-between; }
.sp-summary ul { font-weight: 550; }
.sp-bad { color: var(--danger); }
.sp-repeated { margin: 0; line-height: 1.7; }
.sp-empty { margin-top: -1px; border: 1px solid var(--line); border-top: 0; border-radius: 0 0 var(--radius-md) var(--radius-md); background: var(--panel); }
.sp-foot { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; margin-top: 10px; }
.sp-pager { display: flex; align-items: center; gap: 10px; color: var(--muted); font-size: 13px; font-weight: 650; font-variant-numeric: tabular-nums; }
.sp-settings-top { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 14px; }
.sp-merchant { display: flex; align-items: center; gap: 8px; min-height: 40px; color: var(--text); font-weight: 700; }
.sp-merchant .ac-btn { margin-inline-start: auto; }
.sp-delete { margin-inline-end: auto; }
html[dir='rtl'] .flip-rtl { transform: scaleX(-1); }
@media (max-width: 760px) {
  .sp-actions { width: 100%; margin-inline-start: 0; }
  .sp-actions > * { flex: 1 1 auto; }
  .sp-settings-top { grid-template-columns: minmax(0, 1fr); }
}
</style>
