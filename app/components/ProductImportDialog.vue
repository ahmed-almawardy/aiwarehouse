<script setup lang="ts">
/**
 * Import from a link (Product inventory, Admin/Dev): paste an Amazon, Noon or Jumia product link and the API reads the
 * product, its variants (colour, price, quantity, SKU), descriptions, photos and videos. The page then opens Add product
 * filled in: nothing is saved until the user presses Add product (or Send to website) there.
 * Photos and videos are downloaded through the API with a progress count; one that fails is skipped and counted.
 * When a store refuses our server, "Import from your browser" does the same through the person's own browser: the
 * "Send to AI Warehouse" bookmark on the product page sends the pages here (utils/browserImport.ts; the page passes the
 * connection in as ``browserJob``).
 * Two choices on top: "Add product" (all of the above) and "Add store" (StoreImportForm: every product of store pages,
 * checked on the import's preview page before it is saved).
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { BookmarkPlus, ExternalLink, Link2, LoaderCircle, Store, TriangleAlert, X } from '@lucide/vue'
import StoreImportForm from './StoreImportForm.vue'
import { useAdminApi, type ImportedListing } from '~/composables/useAdminApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { savedDraft } from '~/composables/useAutosave'
import { useFieldErrors } from '~/composables/useFieldErrors'
import { useConfirm } from '~/composables/useConfirm'
import { useCurrentUser } from '~/composables/useCurrentUser'
import type { ImportInfo } from '~/stores/productDraft'
import { ApiError } from '~/utils/apiError'
import { MAX_PHOTO_BYTES, MAX_VIDEO_BYTES, PHOTO_TYPES, VIDEO_TYPES, type Draft } from '~/utils/inventoryDraft'
import { IMPORT_STORES, importStore, importedDraft, mediaJobs, mediaName, mediaPlan, type MediaFiles } from '~/utils/productImport'
import { askBrowser, bookmarkletHref, packPages, tellBrowser, type BrowserJob, type CapturedPage } from '~/utils/browserImport'

const props = defineProps<{ browserJob?: BrowserJob | null; startInBrowser?: boolean; initialMode?: 'product' | 'store'; initialDealer?: string }>()
const emit = defineEmits<{ close: []; imported: [draft: Draft, info: ImportInfo] }>()
const api = useAdminApi()
const { t } = useAppPreferences()
const { confirm } = useConfirm()
const currentUser = useCurrentUser()

/** Add product (one product's link) or Add store (every product of store pages). */
const mode = ref<'product' | 'store'>(props.initialMode ?? 'product')
const router = useRouter()
function storeStarted(path: string) {
  emit('close')
  void router.push(path)
}
const link = ref('')
const phase = ref<'idle' | 'reading' | 'browser' | 'media'>('idle')
const done = ref(0)
const total = ref(0)
const error = ref('')
/** What exactly went wrong on the server (host, HTTP status or network error), shown under the message. */
const errorDetail = ref('')
/** The link itself is the problem (not a store product), so the input is outlined in red. */
const linkInvalid = ref(false)
const input = ref<HTMLInputElement | null>(null)
let controller: AbortController | null = null

/* Import from your browser ("Send to AI Warehouse"). */
const showBrowser = ref(Boolean(props.startInBrowser))
/** Our server was refused: the section explains that the person's browser will be let in. */
const serverBlocked = ref(false)
/** The product page was opened (or AI Warehouse was opened by the bookmark): waiting for the bookmark to connect. */
const waiting = ref(Boolean(props.startInBrowser))
const dragHint = ref(false)
const bookmarklet = computed(() => (import.meta.client
  ? bookmarkletHref(window.location.origin, { connecting: t('browserImportConnecting'), reading: t('browserImportHelperReading'), noAnswer: t('browserImportNoAnswer') })
  : '#'))
function openProductPage() {
  window.open(link.value.trim(), '_blank') // keeps this tab as its opener: the bookmark answers here
  waiting.value = true
}

const store = computed(() => importStore(link.value))
const errors = useFieldErrors(() => ({ link: [link.value, t(store.value ? '' : 'importInvalidLink')] }))
const storeBusy = ref(false)
const busy = computed(() => storeBusy.value || phase.value !== 'idle')

/** The Add product dialog already holds something typed: importing replaces it, so ask first. */
async function addDraftInUse() {
  const user = await currentUser.load().catch(() => null)
  const saved = await savedDraft<Draft>(user?.id, 'inventory.add')
  return Boolean(saved?.product && (saved.product.name || saved.product.nameAr || saved.product.photos?.length || saved.variants?.length))
}

/** Run ``work`` on every item, ``size`` at a time. */
async function inParallel<T>(list: T[], size: number, work: (item: T) => Promise<void>) {
  const queue = [...list]
  await Promise.all(Array.from({ length: Math.min(size, queue.length) }, async () => {
    while (queue.length) await work(queue.shift()!)
  }))
}

/** The downloaded photos and videos as files for each tab; a missing or unusable one is counted and left out. */
function filesOf(listing: ImportedListing, plan: ReturnType<typeof mediaPlan>, blobs: Map<string, Blob | null>) {
  let missing = 0
  const files = (owner: string, urls: string[], kind: 'photo' | 'video') => urls.flatMap((url, index) => {
    const blob = blobs.get(`${kind}|${url}`)
    const usable = blob && (kind === 'photo'
      ? PHOTO_TYPES.includes(blob.type) && blob.size <= MAX_PHOTO_BYTES
      : VIDEO_TYPES.includes(blob.type) && blob.size <= MAX_VIDEO_BYTES)
    if (!usable) { missing++; return [] }
    return [new File([blob], mediaName(listing.source, owner, index, blob.type), { type: blob.type, lastModified: Date.now() })]
  })
  const result: MediaFiles = {
    product: { photos: files('product', plan.product.photos, 'photo'), videos: files('product', plan.product.videos, 'video') },
    variants: plan.variants.map((owner, index) => {
      const sku = listing.variants[index]?.sku || `variant-${index + 1}`
      return { photos: files(sku, owner.photos, 'photo'), videos: files(sku, owner.videos, 'video') }
    }),
  }
  return { files: result, missing }
}

function showProblem(cause: unknown) {
  const detail = cause instanceof ApiError ? (cause.detail as { reason?: string; message?: string } | undefined) : undefined
  const key = `importError_${detail?.reason ?? ''}`
  error.value = detail?.reason && t(key) !== key ? t(key)
    : cause instanceof Error && cause.message === 'browser-timeout' ? t('browserImportTimeout') : t('importFailed')
  linkInvalid.value = ['unsupported_url', 'not_a_product'].includes(detail?.reason ?? '')
  errorDetail.value = detail?.message ?? (cause instanceof Error && cause.message !== 'browser-timeout' ? cause.message : '')
  if (['store_blocked', 'fetch_failed'].includes(detail?.reason ?? '')) { // the store refused our server: offer the person's browser
    serverBlocked.value = true
    showBrowser.value = true
  }
}

/** The photos and videos of an imported product, then Add product opens with it (nothing is saved here). */
async function finish(listing: ImportedListing, signal: AbortSignal) {
  const plan = mediaPlan(listing)
  const jobs = mediaJobs(plan)
  done.value = 0
  total.value = jobs.length
  phase.value = 'media'
  const blobs = new Map<string, Blob | null>()
  await inParallel(jobs, 6, async job => {
    blobs.set(`${job.kind}|${job.url}`, await api.importMedia(job.url, job.kind, signal))
    done.value++
  })
  const { files, missing } = filesOf(listing, plan, blobs)
  const label = IMPORT_STORES.find(item => item.id === listing.source)?.label ?? listing.merchant.name
  emit('imported', importedDraft(listing, files), { store: label, url: listing.url, skipped: listing.skipped, notes: listing.notes, missingMedia: missing })
}

/** Rounds with the bookmark: the API says which store pages it needs, the person's browser fetches them. */
async function runBrowser(job: BrowserJob) {
  error.value = ''
  errorDetail.value = ''
  linkInvalid.value = false
  waiting.value = false
  showBrowser.value = true
  link.value = job.url
  controller = new AbortController()
  const { signal } = controller
  phase.value = 'browser'
  done.value = 0
  total.value = 0
  const pages = new Map<string, CapturedPage>()
  try {
    if (await addDraftInUse() && !await confirm({ title: t('importReplaceTitle'), message: t('importReplaceMessage'), confirmLabel: t('importReplace') })) {
      tellBrowser(job, t('browserImportHelperStopped'))
      return
    }
    for (let round = 0; round < 6; round++) {
      const answer = await api.importFromPages(await packPages(job.url, [...pages.values()]), signal)
      if (!('need' in answer)) {
        tellBrowser(job, t('browserImportHelperDone'))
        await finish(answer, signal)
        return
      }
      if (!answer.need.length) break
      const before = done.value
      total.value += answer.need.length
      for (const page of await askBrowser(job, answer.need, count => { done.value = before + count }, signal)) pages.set(page.key, page)
    }
    throw new Error(t('browserImportIncomplete'))
  } catch (cause) {
    if (!signal.aborted) showProblem(cause)
    tellBrowser(job, t(signal.aborted ? 'browserImportHelperStopped' : 'browserImportHelperFailed'))
  } finally {
    phase.value = 'idle'
    controller = null
  }
}
/** A click on the bookmark starts once this dialog is free (one import at a time). */
let started: BrowserJob | null = null
watch([() => props.browserJob, busy], ([job, isBusy]) => {
  if (job && !isBusy && job !== started) {
    started = job
    void runBrowser(job)
  }
}, { immediate: true })

async function run() {
  error.value = ''
  errorDetail.value = ''
  linkInvalid.value = false
  if (!errors.check()) return
  if (await addDraftInUse() && !await confirm({ title: t('importReplaceTitle'), message: t('importReplaceMessage'), confirmLabel: t('importReplace') })) return
  controller = new AbortController()
  const { signal } = controller
  phase.value = 'reading'
  try {
    await finish(await api.importProduct(link.value.trim(), signal), signal)
  } catch (cause) {
    if (!signal.aborted) showProblem(cause)
  } finally {
    phase.value = 'idle'
    controller = null
  }
}

/** Cancel stops a running import; when idle it closes the dialog. */
function cancel() {
  if (storeBusy.value) return
  if (controller) {
    controller.abort()
    return
  }
  emit('close')
}
const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') cancel() }
/** Arrow keys move between the two choices, as in any tab list. */
function onModeKey(event: KeyboardEvent) {
  if (busy.value) return
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  mode.value = mode.value === 'product' ? 'store' : 'product'
  void nextTick(() => document.getElementById(`pi-mode-${mode.value}`)?.focus())
}

onMounted(async () => {
  window.addEventListener('keydown', onKey)
  await nextTick()
  input.value?.focus()
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey)
  controller?.abort()
})
</script>

<template>
  <div class="pi-backdrop" role="presentation" @click.self="busy || emit('close')">
    <section class="pi-box" :class="{ 'pi-wide': mode === 'store' }" role="dialog" aria-modal="true" aria-labelledby="pi-title" :aria-describedby="mode === 'product' ? 'pi-intro' : undefined">
      <header class="pi-header">
        <span class="pi-icon" aria-hidden="true"><Store v-if="mode === 'store'" :size="18" /><Link2 v-else :size="18" /></span>
        <h2 id="pi-title">{{ mode === 'store' ? t('storeImportTitle') : t('importTitle') }}</h2>
        <button type="button" class="pi-close" :disabled="storeBusy" :aria-label="t('close')" :title="t('close')" @click="emit('close')"><X :size="18" /></button>
      </header>

      <div class="pi-modes" role="tablist" :aria-label="t('importModes')">
        <button
          v-for="choice in (['product', 'store'] as const)" :id="`pi-mode-${choice}`" :key="choice" type="button" role="tab"
          :aria-selected="mode === choice" :tabindex="mode === choice ? 0 : -1" :disabled="busy && mode !== choice"
          :class="['pi-mode', { active: mode === choice }]" @click="mode = choice" @keydown="onModeKey"
        >
          <Store v-if="choice === 'store'" :size="16" /><Link2 v-else :size="16" />
          <span><strong>{{ choice === 'store' ? t('importModeStore') : t('importModeProduct') }}</strong><small>{{ choice === 'store' ? t('importModeStoreHint') : t('importModeProductHint') }}</small></span>
        </button>
      </div>

      <StoreImportForm v-if="mode === 'store'" :dealer="initialDealer" @busy="storeBusy = $event" @cancel="emit('close')" @started="storeStarted" />
      <form v-else class="pi-body" novalidate @submit.prevent="run" @focusout="errors.leave">
        <p id="pi-intro" class="pi-intro">{{ t('importIntro') }}</p>
        <ul class="pi-stores" :aria-label="t('importStores')">
          <li v-for="item in IMPORT_STORES" :key="item.id" :class="{ active: store === item.id }">{{ item.label }}</li>
        </ul>
        <label class="pi-field">
          <span>{{ t('importLinkLabel') }}</span>
          <input
            ref="input"
            v-model="link"
            type="url"
            dir="ltr"
            inputmode="url"
            autocomplete="off"
            spellcheck="false"
            placeholder="https://www.amazon.eg/dp/…"
            :disabled="busy"
            v-bind="errors.field('link')"
            :aria-invalid="errors.wrong('link') || linkInvalid"
            :aria-describedby="errors.wrong('link') ? errors.id('link') : 'pi-error'"
            @input="error = ''; errorDetail = ''; linkInvalid = false"
          >
        </label>
        <FieldError :errors="errors" name="link" />
        <div v-if="error" id="pi-error" class="pi-error" role="alert">
          <TriangleAlert :size="16" aria-hidden="true" />
          <div>
            <p>{{ error }}</p>
            <details v-if="errorDetail && errorDetail !== error" class="pi-error-detail">
              <summary>{{ t('importSupportDetails') }}</summary>
              <p dir="ltr">{{ errorDetail }}</p>
            </details>
          </div>
        </div>

        <div v-if="busy" class="pi-progress" role="status" aria-live="polite">
          <LoaderCircle :size="16" class="pi-spin" />
          <span v-if="phase === 'reading'">{{ t('importReading') }}</span>
          <span v-else-if="phase === 'browser'">{{ t('browserImportReading').replace('{done}', String(done)).replace('{total}', String(Math.max(total, 1))) }}</span>
          <span v-else>{{ t('importDownloading').replace('{done}', String(done)).replace('{total}', String(total)) }}</span>
          <progress v-if="phase === 'media' || phase === 'browser'" :value="done" :max="Math.max(total, 1)" />
        </div>

        <section v-if="showBrowser" class="pi-browser" :aria-label="t('browserImportTitle')">
          <h3>{{ t('browserImportTitle') }}</h3>
          <p>{{ serverBlocked ? t('importServerBlockedLead') : t('browserImportLead') }}</p>
          <ol>
            <li>
              <span>{{ t('browserImportStep1') }}</span>
              <a class="pi-bookmarklet" :href="bookmarklet" draggable="true" @click.prevent="dragHint = true"><BookmarkPlus :size="15" />{{ t('browserImportButton') }}</a>
              <small :class="{ nudge: dragHint }">{{ dragHint ? t('browserImportDragHint') : t('browserImportBarHint') }}</small>
            </li>
            <li>
              <span>{{ t('browserImportStep2') }}</span>
              <button v-if="store" type="button" class="pi-open" :disabled="busy" @click="openProductPage"><ExternalLink :size="15" />{{ t('browserImportOpen') }}</button>
            </li>
          </ol>
          <p v-if="waiting && !busy" class="pi-waiting" role="status"><LoaderCircle :size="15" class="pi-spin" />{{ t('browserImportWaiting') }}</p>
        </section>
        <button v-else type="button" class="pi-browser-toggle" @click="showBrowser = true">{{ t('browserImportToggle') }}</button>
        <p class="pi-hint">{{ t('importHint') }}</p>

        <footer class="pi-actions">
          <button type="button" class="pi-cancel" @click="cancel">{{ t('cancel') }}</button>
          <button type="submit" class="pi-import" :disabled="busy">
            <LoaderCircle v-if="busy" :size="15" class="pi-spin" /><Link2 v-else :size="15" />{{ t('importAction') }}
          </button>
        </footer>
      </form>
    </section>
  </div>
</template>

<style scoped>
.pi-backdrop { position: fixed; inset: 0; z-index: 130; display: grid; place-items: center; padding: 16px; background: var(--scrim); backdrop-filter: blur(3px); }
.pi-box { width: min(520px, 100%); max-height: calc(100dvh - 32px); overflow: auto; border: 1px solid var(--line); border-radius: var(--radius-xl); background: var(--panel); color: var(--text); box-shadow: var(--shadow); animation: pi-pop var(--dur-base) var(--ease-out); }
.pi-box.pi-wide { width: min(980px, 100%); min-width: 0; }
.pi-header { display: flex; align-items: center; gap: 10px; padding: 18px 22px 0; }
.pi-header h2 { flex: 1; margin: 0; font-size: 18px; }
.pi-icon { display: grid; place-items: center; width: 36px; height: 36px; border-radius: 50%; background: var(--accent-soft); color: var(--accent-text); }
.pi-close { display: grid; place-items: center; width: 34px; height: 34px; border: 1px solid var(--line); border-radius: 99px; background: var(--panel-2); color: var(--muted); cursor: pointer; }
.pi-close:hover { color: var(--text); border-color: var(--accent-border); }
.pi-body { display: grid; gap: 12px; padding: 14px 22px 20px; }
.pi-modes { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin: 14px 22px 0; padding: 4px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); }
.pi-mode { display: flex; align-items: center; gap: 10px; min-width: 0; padding: 9px 12px; border: 1px solid transparent; border-radius: calc(var(--radius-md) - 3px); background: transparent; color: var(--muted); font: inherit; text-align: start; cursor: pointer; transition: background var(--dur-fast), color var(--dur-fast), border-color var(--dur-fast), box-shadow var(--dur-fast); }
.pi-mode svg { flex: none; }
.pi-mode span { display: grid; gap: 1px; min-width: 0; }
.pi-mode strong { font-size: 13.5px; }
.pi-mode small { font-size: 11.5px; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pi-mode:hover:not(:disabled) { color: var(--text); }
.pi-mode.active { border-color: var(--accent-border); background: var(--panel); color: var(--accent-text); box-shadow: 0 2px 8px rgb(0 0 0 / .12); }
.pi-mode:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.pi-mode:disabled { opacity: .5; cursor: not-allowed; }
.pi-intro, .pi-hint { margin: 0; color: var(--muted); font-size: 13.5px; line-height: 1.7; }
.pi-hint { font-size: 12.5px; }
.pi-browser { display: grid; gap: 8px; padding: 12px 14px; border: 1px solid var(--accent-border); border-radius: var(--radius-md); background: color-mix(in srgb, var(--accent-soft) 55%, transparent); }
.pi-browser h3 { margin: 0; font-size: 14.5px; }
.pi-browser p { margin: 0; font-size: 13px; line-height: 1.7; }
.pi-browser ol { display: grid; gap: 12px; margin: 2px 0 0; padding: 0; list-style: none; counter-reset: step; font-size: 13px; line-height: 1.6; }
.pi-browser li { position: relative; display: grid; gap: 6px; justify-items: start; padding-inline-start: 32px; counter-increment: step; }
.pi-browser li::before { content: counter(step); position: absolute; inset-inline-start: 0; top: 1px; display: grid; place-items: center; width: 22px; height: 22px; border-radius: 50%; background: var(--accent); color: var(--accent-contrast, #1a1406); font-size: 12px; font-weight: 800; }
.pi-browser small { color: var(--muted); font-size: 12px; }
.pi-browser small.nudge { color: var(--accent-text); font-weight: 700; }
.pi-bookmarklet, .pi-open { display: inline-flex; align-items: center; gap: 7px; height: 36px; padding: 0 14px; border-radius: 99px; font: inherit; font-size: 13px; font-weight: 750; text-decoration: none; cursor: pointer; }
.pi-bookmarklet { border: 1px dashed var(--accent); background: var(--panel); color: var(--accent-text); cursor: grab; }
.pi-bookmarklet:active { cursor: grabbing; }
.pi-open { border: 1px solid var(--line-strong); background: var(--panel-2); color: var(--text); }
.pi-open:disabled { opacity: .55; cursor: not-allowed; }
.pi-waiting { display: flex; align-items: center; gap: 8px; color: var(--accent-text); font-weight: 700; }
.pi-browser-toggle { justify-self: start; padding: 0; border: 0; background: none; color: var(--accent-text); font: inherit; font-size: 12.5px; font-weight: 700; text-decoration: underline; text-underline-offset: 3px; cursor: pointer; }
.pi-stores { display: flex; flex-wrap: wrap; gap: 6px; margin: 0; padding: 0; list-style: none; }
.pi-stores li { padding: 4px 12px; border: 1px solid var(--line); border-radius: 99px; background: var(--panel-2); color: var(--muted); font-size: 12.5px; font-weight: 750; transition: background var(--dur-fast), color var(--dur-fast), border-color var(--dur-fast); }
.pi-stores li.active { border-color: var(--accent-border); background: var(--accent-soft); color: var(--accent-text); }
.pi-field { display: grid; gap: 6px; font-size: 13px; font-weight: 700; }
.pi-field input { height: 44px; padding: 0 12px; border: 1px solid var(--line-strong); border-radius: var(--radius-sm); background: var(--panel-2); color: var(--text); font: inherit; font-weight: 500; }
.pi-field input:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 22%, transparent); }
.pi-error { display: flex; align-items: flex-start; gap: 8px; padding: 10px 12px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: var(--radius-sm); background: var(--danger-soft); color: var(--danger); font-size: 13px; font-weight: 700; }
.pi-error svg { flex: none; margin-top: 2px; }
.pi-error > div { display: grid; gap: 3px; min-width: 0; }
.pi-error p { margin: 0; line-height: 1.55; } /* red: main.css keeps error text out of the muted rule */
.pi-error-detail { font-size: 12px; font-weight: 500; }
.pi-error-detail summary { width: fit-content; cursor: pointer; opacity: .8; }
.pi-error-detail p { margin-top: 4px; opacity: .85; overflow-wrap: anywhere; text-align: start; }
.pi-progress { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 10px 12px; border-radius: var(--radius-sm); background: var(--accent-soft); color: var(--accent-text); font-size: 13px; font-weight: 700; }
.pi-progress progress { flex-basis: 100%; height: 6px; accent-color: var(--accent); }
.pi-actions { display: flex; justify-content: flex-end; gap: 10px; margin-top: 4px; }
.pi-actions button { display: inline-flex; align-items: center; gap: 7px; height: 40px; padding: 0 16px; border-radius: var(--radius-sm); font: inherit; font-weight: 750; cursor: pointer; }
.pi-cancel { border: 1px solid var(--line-strong); background: var(--panel-2); color: var(--text); }
.pi-import { border: 1px solid var(--accent); background: var(--accent); color: var(--accent-contrast); }
.pi-import:disabled { opacity: .55; cursor: not-allowed; }
.pi-spin { animation: pi-spin 1s linear infinite; }
@keyframes pi-spin { to { transform: rotate(360deg); } }
@keyframes pi-pop { from { opacity: 0; transform: translateY(8px) scale(.98); } to { opacity: 1; transform: none; } }
@media (prefers-reduced-motion: reduce) { .pi-box, .pi-spin { animation: none; } }
@media (max-width: 620px) { .pi-backdrop { padding: 0; align-items: end; } .pi-box { border-radius: var(--radius-xl) var(--radius-xl) 0 0; } }
</style>
