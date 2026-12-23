<script setup lang="ts">
/**
 * Merchants › Dealers › <dealer> › Import preview (Add store): the products read from the store pages, as they are read.
 * Tabs sort them (needs attention, new, updated, unchanged, skipped, saved); the list beside the editor shows each one's
 * state (red: something is wrong, yellow: a required field is empty). Confirm saves them once nothing to save is red or
 * yellow (products and variants can be left out). While the store refuses our server, its pages are read through the
 * person's browser (StoreImportBrowser); photos our server could not download are fetched by the browser too.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  ArrowLeft, Ban, CircleCheck, ImageOff, LoaderCircle, PackageCheck, RefreshCw, Search, Store, Trash2, TriangleAlert,
} from '@lucide/vue'
import AdminShell from '../../../../../components/AdminShell.vue'
import StoreImportBrowser from '../../../../../components/StoreImportBrowser.vue'
import StoreImportEditor from '../../../../../components/StoreImportEditor.vue'
import { useAdminApi } from '../../../../../composables/useAdminApi'
import { useAppPreferences } from '../../../../../composables/useAppPreferences'
import { useConfirm } from '../../../../../composables/useConfirm'
import { useCurrentUser } from '../../../../../composables/useCurrentUser'
import {
  dealerPath, importPreviewPath, useStoreImportApi, type ImportTab, type ItemPatch, type StoreImport, type StoreImportItem, type StoreImportRow,
} from '../../../../../composables/useStoreImportApi'
import { canManageMerchants } from '../../../../../utils/access'
import { ApiError } from '../../../../../utils/apiError'

useSeoMeta({ title: 'Import preview · AI Warehouse', description: 'Check the products imported from a store before they are saved.' })

type Tab = 'all' | ImportTab
const TABS: Tab[] = ['all', 'attention', 'new', 'updated', 'unchanged', 'skipped', 'saved']
const ACTIVE = ['running', 'needs_browser', 'saving']

const route = useRoute()
const router = useRouter()
const api = useStoreImportApi()
const { apiUrl } = useAdminApi()
/** A photo kept with the import is on the API's server; a store's photo is a full address. */
const src = (value: string) => (value.startsWith('/') ? apiUrl(value) : value)
const { t, locale, intlLocale } = useAppPreferences()
const { confirm } = useConfirm()
const currentUser = useCurrentUser()

const importId = computed(() => String(route.params.id))
const record = ref<StoreImport | null>(null)
const loading = ref(true)
const error = ref('')
const allowed = ref(true)
const tab = ref<Tab>('all')
const search = ref('')
const selectedId = ref<string | null>(typeof route.query.item === 'string' ? route.query.item : null)
const item = ref<StoreImportItem | null>(null)
const itemLoading = ref(false)
const savingEdits = ref(false)
const retrying = ref(false)
const confirming = ref(false)
const showList = ref(true) // phones: the list, or the selected product
const editor = ref<InstanceType<typeof StoreImportEditor> | null>(null)
let poller: ReturnType<typeof setTimeout> | undefined

const rows = computed(() => record.value?.items ?? [])
const active = computed(() => ACTIVE.includes(record.value?.status ?? ''))
const editable = computed(() => ['ready', 'running', 'needs_browser'].includes(record.value?.status ?? ''))
const countOf = (key: Tab) => (key === 'all' ? record.value?.total ?? 0 : record.value?.counts[key] ?? 0)
const visibleTabs = computed(() => TABS.filter(key => key === 'all' || countOf(key) > 0 || key === tab.value))
const nameOf = (row: Pick<StoreImportRow, 'name' | 'name_ar'>) => (locale.value === 'ar' && row.name_ar) || row.name || row.name_ar || t('siUnnamed')
const shown = computed(() => {
  const text = search.value.trim().toLowerCase()
  return rows.value.filter(row => (tab.value === 'all' || row.tab === tab.value)
    && (!text || `${row.name} ${row.name_ar} ${row.brand} ${row.source_url}`.toLowerCase().includes(text)))
})
const progressValue = computed(() => {
  const progress = record.value?.progress
  if (!progress?.found) return null
  return Math.min(100, Math.round((progress.read / progress.found) * 100))
})
const date = (value?: string | null) => (value ? new Intl.DateTimeFormat(intlLocale.value, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value)) : '—')
const host = (url: string) => { try { return new URL(url).hostname.replace(/^www\./, '') } catch { return url } }

/* ------------------------------------------------------------------ loading */
async function load(quiet = false) {
  if (!quiet) loading.value = true
  try {
    record.value = await api.get(importId.value)
    error.value = ''
    if (!selectedId.value || !rows.value.some(row => row.id === selectedId.value)) {
      const first = rows.value.find(row => row.tab === 'attention') ?? rows.value[0]
      if (first && !quiet) void select(first.id, false)
    }
    void fetchMissingPhotos()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('tryAgain')
  } finally {
    loading.value = false
    schedule()
  }
}
/** Every 2 s while the store is read or saved; every 15 s otherwise (another person may edit it). */
function schedule() {
  clearTimeout(poller)
  poller = setTimeout(async () => {
    const wasActive = active.value
    await load(true)
    if (selectedId.value && (wasActive || !active.value)) void refreshItem()
  }, active.value ? 2000 : 15000)
}

/** Open a product in the editor (``picked``: the person chose it, so a phone shows it and the page scrolls to it). */
async function select(id: string, picked = true) {
  editor.value?.flush()
  selectedId.value = id
  if (picked) showList.value = false
  void router.replace({ query: { ...route.query, item: id } })
  itemLoading.value = true
  try {
    item.value = await api.item(importId.value, id)
  } catch {
    item.value = null
  } finally {
    itemLoading.value = false
  }
  if (picked) await nextTick(() => document.querySelector('.ip-editor')?.scrollIntoView({ block: 'start', behavior: 'smooth' }))
}
async function refreshItem() {
  if (!selectedId.value || savingEdits.value) return
  try { item.value = await api.item(importId.value, selectedId.value) } catch { /* removed meanwhile */ }
}

/* ------------------------------------------------------------------ editing */
let saving: Promise<unknown> = Promise.resolve()
function patch(id: string, change: ItemPatch) {
  savingEdits.value = true
  saving = saving.then(async () => {
    try {
      const fresh = await api.edit(importId.value, id, change)
      if (selectedId.value === id) item.value = fresh
      updateRow(fresh)
    } catch (cause) {
      error.value = cause instanceof Error ? cause.message : t('siEditFailed')
    } finally {
      savingEdits.value = false
    }
  })
}
function updateRow(fresh: StoreImportItem) {
  if (!record.value?.items) return
  const index = record.value.items.findIndex(row => row.id === fresh.id)
  if (index >= 0) record.value.items.splice(index, 1, { ...record.value.items[index]!, ...pickRow(fresh) })
  void load(true) // counts and Confirm follow
}
const pickRow = (fresh: StoreImportItem): StoreImportRow => {
  const { product: _p, variants: _v, current: _c, changes: _ch, check: _k, notes: _n, source: _s, ...row } = fresh
  return row
}
async function addPhoto(key: string, file: File) {
  if (!selectedId.value) return
  savingEdits.value = true
  try {
    const fresh = await api.variantPhoto(importId.value, selectedId.value, key, file)
    item.value = fresh
    updateRow(fresh)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('siEditFailed')
  } finally {
    savingEdits.value = false
  }
}
async function retry() {
  if (!selectedId.value) return
  retrying.value = true
  try {
    const fresh = await api.retry(importId.value, selectedId.value)
    item.value = fresh
    updateRow(fresh)
  } catch (cause) {
    error.value = cause instanceof ApiError && (cause.detail as { reason?: string })?.reason && t(`importError_${(cause.detail as { reason: string }).reason}`) !== `importError_${(cause.detail as { reason: string }).reason}`
      ? t(`importError_${(cause.detail as { reason: string }).reason}`) : cause instanceof Error ? cause.message : t('siEditFailed')
  } finally {
    retrying.value = false
  }
}

/* Photos our server could not download: the person's browser fetches them from the store's image host. */
const triedPhotos = new Set<string>()
let fetchingPhotos = false
const photosBusy = ref(0)
async function fetchMissingPhotos() {
  const urls = (record.value?.photos_missing ?? []).filter(url => !triedPhotos.has(url))
  if (fetchingPhotos || !urls.length || !editable.value) return
  fetchingPhotos = true
  photosBusy.value = urls.length
  const queue = [...urls]
  let got = 0
  await Promise.all(Array.from({ length: 4 }, async () => {
    for (let url = queue.shift(); url; url = queue.shift()) {
      triedPhotos.add(url)
      try {
        const response = await fetch(url, { mode: 'cors', credentials: 'omit' })
        const blob = response.ok ? await response.blob() : null
        if (blob?.size && blob.type.startsWith('image/')) {
          await api.photo(importId.value, url, blob)
          got++
        }
      } catch { /* the image host refused this browser too: the photo stays missing (yellow) */ }
      photosBusy.value = queue.length
    }
  }))
  fetchingPhotos = false
  photosBusy.value = 0
  if (got) {
    await load(true)
    await refreshItem()
  }
}

/* ------------------------------------------------------------------ the import */
async function confirmImport() {
  if (!record.value?.can_confirm || confirming.value) return
  editor.value?.flush()
  await saving
  const ok = await confirm({
    title: t('siConfirmTitle'), confirmLabel: t('siConfirm'),
    message: t('siConfirmMessage').replace('{count}', String(record.value.to_save)).replace('{dealer}', record.value.merchant.name ?? ''),
  })
  if (!ok) return
  confirming.value = true
  error.value = ''
  try {
    record.value = await api.confirm(importId.value)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('siConfirmFailed')
    await load(true)
  } finally {
    confirming.value = false
    schedule()
  }
}
async function stop() {
  if (!await confirm({ title: t('siStopTitle'), message: t('siStopMessage'), confirmLabel: t('siStop') })) return
  record.value = await api.cancel(importId.value)
}
async function discard() {
  if (!await confirm({ title: t('siDiscardTitle'), message: t('siDiscardMessage'), confirmLabel: t('siDiscard') })) return
  await api.discard(importId.value)
  await router.push(record.value ? dealerPath(record.value.merchant.id) : '/admin/merchants/dealers')
}

const statusText = computed(() => {
  const value = record.value
  if (!value) return ''
  if (value.status === 'running' && value.progress.starting) return t('siStarting')
  if (value.status === 'running') return value.progress.step === 'listing'
    ? t('siReadingPages').replace('{pages}', String(value.progress.pages + 1)).replace('{found}', String(value.progress.found))
    : t('siReadingProducts').replace('{read}', String(value.progress.read)).replace('{found}', String(value.progress.found))
  return t(`siStatus_${value.status}`)
})

watch(tab, () => { showList.value = true })
onMounted(async () => {
  const user = await currentUser.load().catch(() => null)
  allowed.value = canManageMerchants(user?.role)
  if (!allowed.value) { loading.value = false; return }
  await load()
  if (record.value && record.value.counts.attention > 0 && !route.query.item) tab.value = 'attention'
})
onBeforeUnmount(() => {
  clearTimeout(poller)
  editor.value?.flush()
})
</script>

<template>
  <AdminShell active="dealers" :title="t('siPageTitle')" :subtitle="t('siPageSubtitle')">
    <nav class="ip-crumbs" :aria-label="t('siBreadcrumb')">
      <NuxtLink to="/admin/merchants">{{ t('merchants') }}</NuxtLink><span aria-hidden="true">›</span>
      <NuxtLink to="/admin/merchants/dealers">{{ t('dealers') }}</NuxtLink><span aria-hidden="true">›</span>
      <NuxtLink v-if="record" :to="dealerPath(record.merchant.id)">{{ record.merchant.name }}</NuxtLink><span v-if="record" aria-hidden="true">›</span>
      <span aria-current="page">{{ t('siPageTitle') }}</span>
    </nav>

    <p v-if="error" class="ip-error" role="alert"><TriangleAlert :size="16" />{{ error }}</p>
    <div v-if="loading" class="ip-state"><LoaderCircle :size="20" class="ip-spin" />{{ t('loading') }}</div>
    <div v-else-if="!allowed" class="ip-state"><Ban :size="22" />{{ t('stockInAdminDevOnly') }}</div>

    <template v-else-if="record">
      <nav v-if="record.group && record.group.length > 1" class="ip-group" :aria-label="t('storeImportLinks')">
        <NuxtLink v-for="(peer, i) in record.group" :key="peer.id" :to="importPreviewPath(peer.id)"
          :aria-current="peer.id === record.id ? 'page' : undefined">
          {{ i + 1 }} · {{ peer.dealer }}<span v-if="peer.auto_confirm"> · {{ t('storeImportAutoConfirm') }}</span>
        </NuxtLink>
      </nav>
      <!-- The import: its store pages, its dealer, where it stands. -->
      <section class="ip-summary">
        <div class="ip-summary-main">
          <span class="ip-store"><Store :size="20" /></span>
          <div>
            <h2>{{ record.merchant.name }}</h2>
            <p>
              <a v-for="url in record.urls" :key="url" :href="url" target="_blank" rel="noopener noreferrer" class="ip-link" dir="ltr">{{ host(url) }}</a>
              <span>· {{ date(record.created_at) }}</span>
              <span v-if="record.auto_confirm" class="ip-auto">{{ t('storeImportAutoConfirm') }}</span>
            </p>
          </div>
        </div>
        <div class="ip-summary-side">
          <span :class="['ip-status', record.status]" role="status">
            <LoaderCircle v-if="active" :size="14" class="ip-spin" /><CircleCheck v-else-if="record.status === 'saved'" :size="14" />{{ statusText }}
          </span>
          <button v-if="['running', 'needs_browser'].includes(record.status)" type="button" class="ip-ghost" @click="stop"><Ban :size="15" />{{ t('siStop') }}</button>
          <button v-if="record.status !== 'saving'" type="button" class="ip-ghost danger" @click="discard"><Trash2 :size="15" />{{ t('siDiscard') }}</button>
          <button type="button" class="ip-icon" :aria-label="t('refresh')" :title="t('refresh')" @click="load(true)"><RefreshCw :size="16" /></button>
        </div>
        <div v-if="active || record.progress.found" class="ip-progress">
          <progress :value="progressValue ?? undefined" max="100" :aria-label="statusText" />
          <small>{{ t('siProgress').replace('{pages}', String(record.progress.pages)).replace('{found}', String(record.progress.found)).replace('{read}', String(record.progress.read)) }}
            <template v-if="record.progress.capped"> · {{ t('siCapped') }}</template>
            <template v-if="record.progress.failed_pages"> · {{ t('siFailedPages').replace('{count}', String(record.progress.failed_pages)) }}</template></small>
        </div>
        <p v-if="record.error && !active" class="ip-warn">{{ t(`siImportError_${record.error}`) }}</p>
        <p v-if="photosBusy" class="ip-warn soft" role="status"><LoaderCircle :size="14" class="ip-spin" />{{ t('siPhotosThroughBrowser').replace('{count}', String(photosBusy)) }}</p>
      </section>

      <StoreImportBrowser v-if="record.status === 'needs_browser'" :import-id="record.id" :urls="record.urls" @progress="load(true)" />

      <!-- Tabs, then the list beside the selected product. -->
      <div class="ip-tabs" role="tablist" :aria-label="t('siTabs')">
        <button
          v-for="key in visibleTabs" :key="key" type="button" role="tab" :aria-selected="tab === key"
          :class="['ip-tab', key, { active: tab === key }]" @click="tab = key"
        >{{ t(`siTab_${key}`) }}<b>{{ countOf(key) }}</b></button>
      </div>

      <div v-if="!rows.length" class="ip-state">
        <LoaderCircle v-if="active" :size="20" class="ip-spin" /><PackageCheck v-else :size="22" />
        {{ active ? t('siWaitingFirst') : t('siNothing') }}
      </div>
      <div v-else :class="['ip-layout', { 'show-list': showList }]">
        <aside class="ip-list" :aria-label="t('siProducts')">
          <label class="ip-search"><Search :size="15" /><input v-model="search" type="search" :placeholder="t('siSearch')" :aria-label="t('siSearch')"></label>
          <ul>
            <li v-for="row in shown" :key="row.id">
              <button type="button" :class="['ip-row', row.state || row.tab, { selected: row.id === selectedId, off: row.status === 'ready' && !row.include }]" :aria-current="row.id === selectedId" @click="select(row.id)">
                <span class="ip-thumb"><img v-if="row.photo" :src="src(row.photo)" alt="" loading="lazy"><ImageOff v-else :size="15" /></span>
                <span class="ip-row-text">
                  <strong dir="auto">{{ nameOf(row) }}</strong>
                  <small>
                    <template v-if="row.status === 'skipped'">{{ t('siTab_skipped') }}</template>
                    <template v-else>{{ t(`siTab_${row.status === 'saved' ? 'saved' : row.outcome || 'new'}`) }} · {{ t('siVariantsCount').replace('{count}', String(row.variants_included)) }}</template>
                    <template v-if="row.status === 'ready' && row.include && row.errors"> · <em class="err">{{ t('siErrors').replace('{count}', String(row.errors)) }}</em></template>
                    <template v-if="row.status === 'ready' && row.include && row.missing"> · <em class="miss">{{ t('siMissing').replace('{count}', String(row.missing)) }}</em></template>
                    <template v-if="row.status === 'ready' && !row.include"> · {{ t('siLeftOutShort') }}</template>
                  </small>
                </span>
              </button>
            </li>
          </ul>
          <p v-if="!shown.length" class="ip-empty">{{ t('siNoMatch') }}</p>
        </aside>

        <section class="ip-editor" :aria-busy="itemLoading">
          <button type="button" class="ip-back" @click="showList = true"><ArrowLeft class="flip-rtl" :size="15" />{{ t('siBackToList') }}</button>
          <div v-if="itemLoading && !item" class="ip-state"><LoaderCircle :size="20" class="ip-spin" />{{ t('loading') }}</div>
          <StoreImportEditor
            v-else-if="item" ref="editor" :item="item" :editable="editable && ['ready', 'skipped'].includes(item.status)" :saving="savingEdits" :retrying="retrying"
            @patch="patch" @photo="addPhoto" @retry="retry"
          />
          <p v-else class="ip-state">{{ t('siPick') }}</p>
        </section>
      </div>

      <!-- Confirm: once nothing to save is red or yellow. -->
      <footer v-if="record.status !== 'saved'" class="ip-bar">
        <div>
          <strong>{{ t('siToSave').replace('{count}', String(record.to_save)) }}</strong>
          <small v-if="record.counts.attention">{{ t('siBlocking').replace('{count}', String(record.counts.attention)) }}</small>
          <small v-else-if="active">{{ t('siWaitReading') }}</small>
          <small v-else-if="record.can_confirm">{{ t('siReady') }}</small>
        </div>
        <button type="button" class="ip-confirm" :disabled="!record.can_confirm || confirming" :title="record.can_confirm ? '' : t('siConfirmDisabled')" @click="confirmImport">
          <LoaderCircle v-if="confirming || record.status === 'saving'" :size="16" class="ip-spin" /><PackageCheck v-else :size="16" />{{ record.status === 'saving' ? t('siSaving') : t('siConfirm') }}
        </button>
      </footer>
      <footer v-else class="ip-bar done">
        <div><strong>{{ t('siSavedAll').replace('{count}', String(record.counts.saved)) }}</strong><small>{{ date(record.saved_at) }}</small></div>
        <NuxtLink :to="dealerPath(record.merchant.id)" class="ip-confirm">{{ t('siOpenDealer') }}</NuxtLink>
      </footer>
    </template>
  </AdminShell>
</template>

<style scoped>
.ip-group { display:flex; gap:8px; flex-wrap:wrap; margin-bottom:14px; }
.ip-group a { padding:8px 14px; background:var(--panel); border:1px solid var(--line); border-radius:var(--radius-sm); color:var(--text); font-size:13px; overflow-wrap:anywhere; }
.ip-group a[aria-current] { background:var(--accent-soft); border-color:var(--accent-border); color:var(--accent-text); }
.ip-crumbs { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: -6px 0 14px; color: var(--muted); font-size: 13px; }
.ip-crumbs a { color: var(--accent-text); font-weight: 700; text-decoration: none; }
.ip-crumbs a:hover { text-decoration: underline; }
.ip-crumbs [aria-current] { color: var(--text); font-weight: 700; }
.ip-error, .ip-warn { display: flex; align-items: center; gap: 8px; margin: 0 0 12px; padding: 10px 12px; border-radius: var(--radius-sm); font-size: 13px; font-weight: 700; }
.ip-error { background: var(--danger-soft); color: var(--danger); }
.ip-warn { margin: 0; background: color-mix(in srgb, var(--warning) 14%, var(--panel)); color: var(--text); font-weight: 600; }
.ip-warn.soft { background: var(--panel-2); color: var(--muted); }
.ip-state { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; padding: 46px 16px; color: var(--muted); text-align: center; }
.ip-summary { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 12px 16px; margin-bottom: 16px; padding: 16px 18px; border: 1px solid var(--line); border-radius: var(--radius-lg); background: var(--panel); box-shadow: var(--shadow-sm); }
.ip-summary-main { display: flex; align-items: center; gap: 12px; min-width: 0; }
.ip-store { display: grid; place-items: center; flex: none; width: 42px; height: 42px; border-radius: 12px; background: var(--accent-soft); color: var(--accent-text); }
.ip-summary h2 { margin: 0; font-size: 17px; }
.ip-summary-main p { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; margin: 4px 0 0; color: var(--muted); font-size: 12.5px; }
.ip-link { color: var(--accent-text); font-weight: 700; text-decoration: none; }
.ip-auto { padding: 1px 8px; border-radius: 99px; background: var(--accent-soft); color: var(--accent-text); font-weight: 700; }
.ip-summary-side { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 8px; }
.ip-status { display: inline-flex; align-items: center; gap: 6px; padding: 5px 12px; border-radius: 99px; background: var(--panel-2); color: var(--muted); font-size: 12.5px; font-weight: 750; }
.ip-status.running, .ip-status.saving { background: var(--accent-soft); color: var(--accent-text); }
.ip-status.needs_browser { background: color-mix(in srgb, var(--warning) 16%, var(--panel)); color: var(--text); }
.ip-status.ready { background: color-mix(in srgb, var(--info, #3b82f6) 12%, var(--panel)); color: var(--text); }
.ip-status.saved { background: var(--success-soft); color: var(--success); }
.ip-ghost, .ip-icon { display: inline-flex; align-items: center; gap: 6px; height: 34px; padding: 0 12px; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel); color: var(--text); font: inherit; font-size: 13px; font-weight: 700; cursor: pointer; }
.ip-icon { width: 34px; padding: 0; justify-content: center; color: var(--muted); }
.ip-ghost.danger:hover { color: var(--danger); border-color: color-mix(in srgb, var(--danger) 40%, var(--line)); }
.ip-progress { grid-column: 1 / -1; display: grid; gap: 6px; }
.ip-progress progress { width: 100%; height: 8px; accent-color: var(--accent); }
.ip-progress small { color: var(--muted); font-size: 12.5px; }
.ip-summary > .ip-warn { grid-column: 1 / -1; }
.sb-panel { margin-bottom: 16px; }
.ip-tabs { display: flex; gap: 6px; margin: 0 0 14px; padding: 4px; overflow-x: auto; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); scrollbar-width: thin; }
.ip-tab { display: inline-flex; align-items: center; gap: 8px; flex: none; height: 36px; padding: 0 14px; border: 1px solid transparent; border-radius: calc(var(--radius-md) - 3px); background: transparent; color: var(--muted); font: inherit; font-size: 13px; font-weight: 750; cursor: pointer; }
.ip-tab b { display: inline-grid; place-items: center; min-width: 22px; height: 20px; padding: 0 6px; border-radius: 99px; background: var(--panel); color: var(--text); font-size: 11.5px; }
.ip-tab.active { border-color: var(--accent-border); background: var(--panel); color: var(--accent-text); box-shadow: 0 2px 8px rgb(0 0 0 / .1); }
.ip-tab.attention b { background: color-mix(in srgb, var(--warning) 22%, var(--panel)); }
.ip-tab.new b { background: var(--success-soft); color: var(--success); }
.ip-tab.updated b { background: color-mix(in srgb, var(--info, #3b82f6) 15%, var(--panel)); }
.ip-tab:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
/* The list and the selected product side by side; the list scrolls on its own and stays in view. */
.ip-layout { display: grid; grid-template-columns: minmax(260px, 340px) minmax(0, 1fr); gap: 16px; align-items: start; padding-bottom: 90px; }
.ip-list { position: sticky; top: calc(var(--admin-topbar-h, 72px) + 12px); display: grid; gap: 8px; max-height: calc(100dvh - var(--admin-topbar-h, 72px) - 128px); padding: 10px; border: 1px solid var(--line); border-radius: var(--radius-lg); background: var(--panel); overflow: hidden; grid-template-rows: auto minmax(0, 1fr) auto; }
.ip-search { display: flex; align-items: center; gap: 8px; height: 38px; padding: 0 10px; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel-2); color: var(--muted); }
.ip-search input { flex: 1; min-width: 0; border: 0; background: transparent; color: var(--text); font: inherit; font-size: 13px; outline: none; }
.ip-list ul { display: grid; gap: 6px; margin: 0; padding: 2px; overflow-y: auto; list-style: none; align-content: start; }
.ip-row { display: flex; align-items: center; gap: 10px; width: 100%; padding: 8px 10px; border: 1px solid var(--line); border-inline-start: 4px solid var(--success); border-radius: var(--radius-sm); background: var(--panel); color: var(--text); font: inherit; text-align: start; cursor: pointer; transition: border-color var(--dur-fast), background var(--dur-fast), box-shadow var(--dur-fast); }
.ip-row.missing { border-inline-start-color: var(--warning); background: color-mix(in srgb, var(--warning) 7%, var(--panel)); }
.ip-row.error, .ip-row.skipped { border-inline-start-color: var(--danger); }
.ip-row.error { background: color-mix(in srgb, var(--danger) 6%, var(--panel)); }
.ip-row.saved { border-inline-start-color: var(--accent); }
.ip-row.off { border-inline-start-color: var(--line-strong); opacity: .7; }
.ip-row:hover { border-color: var(--line-strong); }
.ip-row.selected { border-color: var(--accent); box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 16%, transparent); }
.ip-row:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.ip-thumb { display: grid; place-items: center; flex: none; width: 42px; height: 42px; overflow: hidden; border: 1px solid var(--line); border-radius: 8px; background: var(--panel-3); color: var(--muted-2); }
.ip-thumb img { width: 100%; height: 100%; object-fit: cover; }
.ip-row-text { display: grid; gap: 2px; min-width: 0; }
.ip-row-text strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 13px; }
.ip-row-text small { color: var(--muted); font-size: 11.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ip-row-text em { font-style: normal; font-weight: 750; }
.ip-row-text em.err { color: var(--danger); }
.ip-row-text em.miss { color: color-mix(in srgb, var(--warning) 80%, var(--text)); }
.ip-empty { margin: 0; padding: 12px; color: var(--muted); font-size: 12.5px; text-align: center; }
.ip-editor { min-width: 0; padding: 18px; border: 1px solid var(--line); border-radius: var(--radius-lg); background: color-mix(in srgb, var(--panel-2) 55%, var(--panel)); scroll-margin-top: 90px; }
.ip-back { display: none; }
/* Confirm stays in view at the bottom of the page. */
.ip-bar { position: sticky; bottom: 12px; z-index: 20; display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-top: -74px; padding: 12px 16px; border: 1px solid var(--accent-border); border-radius: var(--radius-lg); background: color-mix(in srgb, var(--panel) 92%, transparent); backdrop-filter: blur(8px); box-shadow: 0 12px 32px -12px rgb(0 0 0 / .45); }
.ip-bar div { display: grid; gap: 2px; min-width: 0; }
.ip-bar strong { font-size: 14px; }
.ip-bar small { color: var(--muted); font-size: 12.5px; }
.ip-bar.done { border-color: color-mix(in srgb, var(--success) 45%, var(--line)); }
.ip-confirm { display: inline-flex; align-items: center; gap: 8px; height: 42px; padding: 0 20px; border: 1px solid var(--accent); border-radius: var(--radius-sm); background: var(--accent); color: var(--accent-contrast); font: inherit; font-size: 14px; font-weight: 800; text-decoration: none; cursor: pointer; white-space: nowrap; }
.ip-confirm:disabled { opacity: .5; cursor: not-allowed; }
.ip-spin { animation: ip-spin 1s linear infinite; }
@keyframes ip-spin { to { transform: rotate(360deg); } }
@media (max-width: 960px) {
  .ip-summary { grid-template-columns: 1fr; }
  .ip-summary-side { justify-content: flex-start; }
  /* Phones and tablets: the list, or the selected product (with a way back). */
  .ip-layout { grid-template-columns: 1fr; }
  .ip-list { position: static; max-height: none; }
  .ip-layout.show-list .ip-editor, .ip-layout:not(.show-list) .ip-list { display: none; }
  .ip-back { display: inline-flex; align-items: center; gap: 6px; margin-bottom: 12px; padding: 0; border: 0; background: none; color: var(--accent-text); font: inherit; font-size: 13px; font-weight: 750; cursor: pointer; }
  .ip-editor { padding: 12px; }
  .ip-bar { flex-wrap: wrap; }
  .ip-confirm { flex: 1; justify-content: center; }
}
@media (prefers-reduced-motion: reduce) { .ip-spin { animation: none; } }
</style>
