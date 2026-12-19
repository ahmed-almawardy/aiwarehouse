<script setup lang="ts">
/**
 * Add store through the person's browser (the store refused our server): the same "Send to AI Warehouse" bookmark as
 * the product import. "Open the store page" opens it from this tab, so the bookmark answers here; then each step of the
 * import (a store page, then each product) asks the API what it needs, the bookmark fetches it, and the API reads it,
 * until the store is read. The page shows the progress; this panel only says what is happening.
 */
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { BookmarkPlus, CircleCheck, ExternalLink, LoaderCircle, PlugZap, TriangleAlert } from '@lucide/vue'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useStoreImportApi, type BrowserAnswer, type BrowserTarget } from '~/composables/useStoreImportApi'
import { askBrowser, bookmarkletHref, isStoreOrigin, packBundle, tellBrowser, type BrowserJob, type CapturedPage } from '~/utils/browserImport'

const props = defineProps<{ importId: string; urls: string[] }>()
const emit = defineEmits<{ progress: [] }>()
const { t } = useAppPreferences()
const api = useStoreImportApi()

/** The bookmark's tab: a window of another site, so never made reactive (Vue would read its properties). */
const job = shallowRef<BrowserJob | null>(null)
const phase = ref<'waiting' | 'reading' | 'done' | 'failed'>('waiting')
const opened = ref(false)
const dragHint = ref(false)
const pages = ref(0)
const problem = ref('')
let controller: AbortController | null = null
const bookmarklet = computed(() => (import.meta.client
  ? bookmarkletHref(window.location.origin, { connecting: t('browserImportConnecting'), reading: t('browserImportHelperReading'), noAnswer: t('browserImportNoAnswer') })
  : '#'))

function openStore() {
  window.open(props.urls[0], '_blank') // this tab is its opener: the bookmark answers here
  opened.value = true
}

const same = (a: BrowserTarget | null, b: BrowserTarget | null) => Boolean(a && b && a.kind === b.kind && a.url === b.url)

/** Products the browser reads at the same time (the API gives each lane its own; store pages go one at a time). */
const LANES = 3
const pause = (ms: number, signal: AbortSignal) => new Promise<void>((resolve) => {
  const timer = setTimeout(resolve, ms)
  signal.addEventListener('abort', () => { clearTimeout(timer); resolve() }, { once: true })
})

/** One lane: each step, send the pages it has and fetch the ones it still needs, until the API says the store is read
 * (true) or the lane is stopped (false). */
async function lane(connection: BrowserJob, name: string, signal: AbortSignal): Promise<boolean> {
  let target: BrowserTarget | null = null
  let held = new Map<string, CapturedPage>()
  let rounds = 0
  const send = async () => api.browser(props.importId, await packBundle({ target, pages: [...held.values()], lane: name }), signal)
  let answer: BrowserAnswer = await send()
  while (!answer.done && !signal.aborted) {
    if (answer.wait) { // the other lanes have the steps left: ask again shortly (one of them may give more)
      target = null
      held = new Map()
      rounds = 0
      await pause(1500, signal)
      answer = await send()
      continue
    }
    if (!same(answer.target, target)) {
      target = answer.target
      held = new Map()
      rounds = 0
      emit('progress')
    }
    if (++rounds > 8) throw new Error(t('storeImportBrowserStuck'))
    if (answer.need.length) { // nothing asked for: send what this step has again (the API moves on)
      for (const page of await askBrowser(connection, answer.need, () => { pages.value++ }, signal)) held.set(page.key, page)
    }
    answer = await send()
  }
  return Boolean(answer.done)
}

/** Read the store through the bookmark, several products at once; one lane that fails stops the others. */
async function drive(connection: BrowserJob) {
  controller?.abort()
  const current = new AbortController()
  controller = current
  const { signal } = current
  phase.value = 'reading'
  problem.value = ''
  let failure: unknown = null
  let read = false
  await Promise.all(Array.from({ length: LANES }, (_, index) => lane(connection, String(index), signal).then((done) => {
    if (done && !signal.aborted) {
      read = true // the store is read: the lanes still waiting for work stop now
      current.abort()
    }
  }, (cause) => {
    if (!signal.aborted && failure === null) failure = cause // a lane's own error (not the stop that follows it, nor leaving the page)
    current.abort()
  })))
  if (controller !== current) return // a newer connection took over
  controller = null
  if (!read && failure === null && signal.aborted) return // the page was left
  if (failure !== null && !read) {
    phase.value = 'failed'
    problem.value = failure instanceof Error && failure.message !== 'browser-timeout' ? failure.message : t('browserImportTimeout')
    tellBrowser(connection, t('browserImportHelperFailed'))
    return
  }
  phase.value = 'done'
  tellBrowser(connection, t('storeImportBrowserDone'))
  emit('progress')
}

/** The bookmark on the store page says hello until it is answered. */
function onMessage(event: MessageEvent) {
  const data = event.data
  if (data?.type !== 'aiwh:hello' || !isStoreOrigin(event.origin) || !event.source || typeof data.url !== 'string') return
  ;(event.source as WindowProxy).postMessage({ type: 'aiwh:ready', text: t('storeImportBrowserReading') }, event.origin)
  if (job.value?.run === data.run && phase.value === 'reading') return
  job.value = { source: event.source, origin: event.origin, url: data.url, run: String(data.run) }
  void drive(job.value)
}
onMounted(() => window.addEventListener('message', onMessage))
onBeforeUnmount(() => {
  window.removeEventListener('message', onMessage)
  controller?.abort()
})
</script>

<template>
  <section class="sb-panel" :aria-label="t('storeImportBrowserTitle')">
    <header>
      <PlugZap :size="18" aria-hidden="true" />
      <div>
        <h2>{{ t('storeImportBrowserTitle') }}</h2>
        <p>{{ t('storeImportBrowserLead') }}</p>
      </div>
    </header>
    <ol>
      <li>
        <span>{{ t('browserImportStep1') }}</span>
        <a class="sb-bookmarklet" :href="bookmarklet" draggable="true" @click.prevent="dragHint = true"><BookmarkPlus :size="15" />{{ t('browserImportButton') }}</a>
        <small :class="{ nudge: dragHint }">{{ dragHint ? t('browserImportDragHint') : t('storeImportBrowserReadd') }}</small>
      </li>
      <li>
        <span>{{ t('storeImportBrowserStep2') }}</span>
        <button type="button" class="sb-open" @click="openStore"><ExternalLink :size="15" />{{ t('storeImportBrowserOpen') }}</button>
      </li>
    </ol>
    <p class="sb-status" role="status" :class="phase">
      <template v-if="phase === 'reading'"><LoaderCircle :size="15" class="sb-spin" />{{ t('storeImportBrowserBusy').replace('{count}', String(pages)) }}</template>
      <template v-else-if="phase === 'done'"><CircleCheck :size="15" />{{ t('storeImportBrowserFinished') }}</template>
      <template v-else-if="phase === 'failed'"><TriangleAlert :size="15" />{{ problem }} {{ t('storeImportBrowserAgain') }}</template>
      <template v-else-if="opened"><LoaderCircle :size="15" class="sb-spin" />{{ t('storeImportBrowserWaiting') }}</template>
    </p>
  </section>
</template>

<style scoped>
.sb-panel { display: grid; gap: 12px; padding: 16px 18px; border: 1px solid var(--accent-border); border-radius: var(--radius-lg); background: color-mix(in srgb, var(--accent-soft) 55%, var(--panel)); }
.sb-panel header { display: flex; align-items: flex-start; gap: 10px; color: var(--accent-text); }
.sb-panel header svg { flex: none; margin-top: 3px; }
.sb-panel h2 { margin: 0; color: var(--text); font-size: 15px; }
.sb-panel header p { margin: 3px 0 0; color: var(--muted); font-size: 13px; line-height: 1.7; }
.sb-panel ol { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px; margin: 0; padding: 0; list-style: none; counter-reset: step; font-size: 13px; }
.sb-panel li { position: relative; display: grid; gap: 6px; justify-items: start; padding-inline-start: 32px; counter-increment: step; }
.sb-panel li::before { content: counter(step); position: absolute; inset-inline-start: 0; top: 1px; display: grid; place-items: center; width: 22px; height: 22px; border-radius: 50%; background: var(--accent); color: var(--accent-contrast); font-size: 12px; font-weight: 800; }
.sb-panel small { color: var(--muted); font-size: 12px; }
.sb-panel small.nudge { color: var(--accent-text); font-weight: 700; }
.sb-bookmarklet, .sb-open { display: inline-flex; align-items: center; gap: 7px; height: 36px; padding: 0 14px; border-radius: 99px; font: inherit; font-size: 13px; font-weight: 750; text-decoration: none; cursor: pointer; }
.sb-bookmarklet { border: 1px dashed var(--accent); background: var(--panel); color: var(--accent-text); cursor: grab; }
.sb-open { border: 1px solid var(--line-strong); background: var(--panel); color: var(--text); }
.sb-status { display: flex; align-items: center; gap: 8px; min-height: 20px; margin: 0; font-size: 13px; font-weight: 700; color: var(--accent-text); }
.sb-status:empty { display: none; }
.sb-status.done { color: var(--success); }
.sb-status.failed { color: var(--danger); }
.sb-spin { animation: sb-spin 1s linear infinite; }
@keyframes sb-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .sb-spin { animation: none; } }
</style>
