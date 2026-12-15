<script setup lang="ts">
/**
 * Import from a link (Product inventory, Admin/Dev): paste an Amazon, Noon or Jumia product link and the API reads the
 * product, its variants (colour, price, quantity, SKU), descriptions, photos and videos. The page then opens Add product
 * filled in: nothing is saved until the user presses Add product (or Send to website) there.
 * Photos and videos are downloaded through the API with a progress count; one that fails is skipped and counted.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { Link2, LoaderCircle, TriangleAlert, X } from '@lucide/vue'
import { useAdminApi, type ImportedListing } from '~/composables/useAdminApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { savedDraft } from '~/composables/useAutosave'
import { useConfirm } from '~/composables/useConfirm'
import { useCurrentUser } from '~/composables/useCurrentUser'
import type { ImportInfo } from '~/stores/productDraft'
import { ApiError } from '~/utils/apiError'
import { MAX_PHOTO_BYTES, MAX_VIDEO_BYTES, PHOTO_TYPES, VIDEO_TYPES, type Draft } from '~/utils/inventoryDraft'
import { IMPORT_STORES, importStore, importedDraft, mediaJobs, mediaName, mediaPlan, type MediaFiles } from '~/utils/productImport'

const emit = defineEmits<{ close: []; imported: [draft: Draft, info: ImportInfo] }>()
const api = useAdminApi()
const { t } = useAppPreferences()
const { confirm } = useConfirm()
const currentUser = useCurrentUser()

const link = ref('')
const phase = ref<'idle' | 'reading' | 'media'>('idle')
const done = ref(0)
const total = ref(0)
const error = ref('')
/** What exactly went wrong on the server (host, HTTP status or network error), shown under the message. */
const errorDetail = ref('')
/** The link itself is the problem (not a store product), so the input is outlined in red. */
const linkInvalid = ref(false)
const input = ref<HTMLInputElement | null>(null)
let controller: AbortController | null = null

const store = computed(() => importStore(link.value))
const busy = computed(() => phase.value !== 'idle')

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
  error.value = detail?.reason && t(key) !== key ? t(key) : t('importFailed')
  linkInvalid.value = ['unsupported_url', 'not_a_product'].includes(detail?.reason ?? '')
  errorDetail.value = detail?.message ?? (cause instanceof Error ? cause.message : '')
}

async function run() {
  error.value = ''
  errorDetail.value = ''
  linkInvalid.value = false
  if (!store.value) {
    error.value = t('importInvalidLink')
    linkInvalid.value = true
    input.value?.focus()
    return
  }
  if (await addDraftInUse() && !await confirm({ title: t('importReplaceTitle'), message: t('importReplaceMessage'), confirmLabel: t('importReplace') })) return
  controller = new AbortController()
  const { signal } = controller
  phase.value = 'reading'
  try {
    const listing = await api.importProduct(link.value.trim(), signal)
    const plan = mediaPlan(listing)
    const jobs = mediaJobs(plan)
    done.value = 0
    total.value = jobs.length
    phase.value = 'media'
    const blobs = new Map<string, Blob | null>()
    await inParallel(jobs, 4, async job => {
      blobs.set(`${job.kind}|${job.url}`, await api.importMedia(job.url, job.kind, signal))
      done.value++
    })
    const { files, missing } = filesOf(listing, plan, blobs)
    const label = IMPORT_STORES.find(item => item.id === listing.source)?.label ?? listing.merchant.name
    emit('imported', importedDraft(listing, files), { store: label, url: listing.url, skipped: listing.skipped, notes: listing.notes, missingMedia: missing })
  } catch (cause) {
    if (!signal.aborted) showProblem(cause)
  } finally {
    phase.value = 'idle'
    controller = null
  }
}

/** Cancel stops a running import; when idle it closes the dialog. */
function cancel() {
  if (controller) {
    controller.abort()
    return
  }
  emit('close')
}
const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') cancel() }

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
    <section class="pi-box" role="dialog" aria-modal="true" aria-labelledby="pi-title" aria-describedby="pi-intro">
      <header class="pi-header">
        <span class="pi-icon" aria-hidden="true"><Link2 :size="18" /></span>
        <h2 id="pi-title">{{ t('importTitle') }}</h2>
        <button type="button" class="pi-close" :aria-label="t('close')" :title="t('close')" @click="emit('close')"><X :size="18" /></button>
      </header>

      <form class="pi-body" novalidate @submit.prevent="run">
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
            :aria-invalid="linkInvalid"
            aria-describedby="pi-error"
            @input="error = ''; errorDetail = ''; linkInvalid = false"
          >
        </label>
        <div v-if="error" id="pi-error" class="pi-error" role="alert">
          <TriangleAlert :size="16" aria-hidden="true" />
          <div>
            <p>{{ error }}</p>
            <p v-if="errorDetail && errorDetail !== error" class="pi-error-detail" dir="ltr">{{ errorDetail }}</p>
          </div>
        </div>

        <div v-if="busy" class="pi-progress" role="status" aria-live="polite">
          <LoaderCircle :size="16" class="pi-spin" />
          <span v-if="phase === 'reading'">{{ t('importReading') }}</span>
          <span v-else>{{ t('importDownloading').replace('{done}', String(done)).replace('{total}', String(total)) }}</span>
          <progress v-if="phase === 'media'" :value="done" :max="Math.max(total, 1)" />
        </div>
        <p class="pi-hint">{{ t('importHint') }}</p>

        <footer class="pi-actions">
          <button type="button" class="pi-cancel" @click="cancel">{{ t('cancel') }}</button>
          <button type="submit" class="pi-import" :disabled="busy || !link.trim()">
            <LoaderCircle v-if="busy" :size="15" class="pi-spin" /><Link2 v-else :size="15" />{{ t('importAction') }}
          </button>
        </footer>
      </form>
    </section>
  </div>
</template>

<style scoped>
.pi-backdrop { position: fixed; inset: 0; z-index: 130; display: grid; place-items: center; padding: 16px; background: var(--scrim); backdrop-filter: blur(3px); }
.pi-box { width: min(520px, 100%); border: 1px solid var(--line); border-radius: var(--radius-xl); background: var(--panel); color: var(--text); box-shadow: var(--shadow); animation: pi-pop var(--dur-base) var(--ease-out); }
.pi-header { display: flex; align-items: center; gap: 10px; padding: 18px 22px 0; }
.pi-header h2 { flex: 1; margin: 0; font-size: 18px; }
.pi-icon { display: grid; place-items: center; width: 36px; height: 36px; border-radius: 50%; background: var(--accent-soft); color: var(--accent-text); }
.pi-close { display: grid; place-items: center; width: 34px; height: 34px; border: 1px solid var(--line); border-radius: 99px; background: var(--panel-2); color: var(--muted); cursor: pointer; }
.pi-close:hover { color: var(--text); border-color: var(--accent-border); }
.pi-body { display: grid; gap: 12px; padding: 14px 22px 20px; }
.pi-intro, .pi-hint { margin: 0; color: var(--muted); font-size: 13.5px; line-height: 1.7; }
.pi-hint { font-size: 12.5px; }
.pi-stores { display: flex; flex-wrap: wrap; gap: 6px; margin: 0; padding: 0; list-style: none; }
.pi-stores li { padding: 4px 12px; border: 1px solid var(--line); border-radius: 99px; background: var(--panel-2); color: var(--muted); font-size: 12.5px; font-weight: 750; transition: background var(--dur-fast), color var(--dur-fast), border-color var(--dur-fast); }
.pi-stores li.active { border-color: var(--accent-border); background: var(--accent-soft); color: var(--accent-text); }
.pi-field { display: grid; gap: 6px; font-size: 13px; font-weight: 700; }
.pi-field input { height: 44px; padding: 0 12px; border: 1px solid var(--line-strong); border-radius: var(--radius-sm); background: var(--panel-2); color: var(--text); font: inherit; font-weight: 500; }
.pi-field input:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 22%, transparent); }
html[data-theme] .pi-field input[aria-invalid="true"] { border-color: var(--danger) !important; box-shadow: 0 0 0 3px color-mix(in srgb, var(--danger) 18%, transparent) !important; }
.pi-error { display: flex; align-items: flex-start; gap: 8px; padding: 10px 12px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: var(--radius-sm); background: var(--danger-soft); color: var(--danger); font-size: 13px; font-weight: 700; }
.pi-error svg { flex: none; margin-top: 2px; }
.pi-error > div { display: grid; gap: 3px; min-width: 0; }
.pi-error p { margin: 0; line-height: 1.55; } /* red: main.css keeps error text out of the muted rule */
.pi-error .pi-error-detail { font-size: 12px; font-weight: 500; opacity: .85; overflow-wrap: anywhere; text-align: start; }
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
