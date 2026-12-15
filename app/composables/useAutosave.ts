/**
 * Auto-save for dashboard forms: what a user types survives a page refresh, but nothing reaches
 * the database until the form is submitted.
 *
 *   const draft = useAutosave('merchants.form', () => form.value, saved => { form.value = { ...form.value, ...saved } })
 *   // after a successful submit:  await draft.clear()
 *
 * Drafts live in IndexedDB on this device (utils/draftStore.ts), under the signed-in user's id (useCurrentUser),
 * and are deleted on sign-out (clearUserDrafts). Saving is debounced and is flushed when the tab is hidden.
 */
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { deleteDraft, deleteDraftsWithPrefix, readDraft, toStorable, writeDraft } from '~/utils/draftStore'
import { useCurrentUser } from './useCurrentUser'

interface Envelope<T> { value: T; savedAt: number }

const PREFIX = 'draft:'
/** localStorage mirror written synchronously when the page is left (an IndexedDB write may not finish then). */
const SYNC_PREFIX = 'aiwarehouse-sync:'

const hasBlob = (value: unknown): boolean =>
  value instanceof Blob || (value !== null && typeof value === 'object' && Object.values(value).some(hasBlob))

function writeSync(key: string, envelope: Envelope<unknown>) {
  if (hasBlob(envelope.value)) return // photos only fit in IndexedDB
  try { localStorage.setItem(SYNC_PREFIX + key, JSON.stringify(envelope)) } catch { /* storage full or disabled */ }
}

function takeSync<T>(key: string): Envelope<T> | null {
  try {
    const raw = localStorage.getItem(SYNC_PREFIX + key)
    localStorage.removeItem(SYNC_PREFIX + key)
    return raw ? JSON.parse(raw) as Envelope<T> : null
  } catch {
    return null
  }
}

/** Delete all drafts of a user; call on sign-out (with the user id read before clearing the session). */
export async function clearUserDrafts(userId: string | null | undefined) {
  if (!userId) return
  try {
    for (const key of Object.keys(localStorage)) {
      if (key.startsWith(`${SYNC_PREFIX}${PREFIX}${userId}:`)) localStorage.removeItem(key)
    }
  } catch { /* storage disabled */ }
  await deleteDraftsWithPrefix(`${PREFIX}${userId}:`)
}

/** The saved draft of a user under ``key`` (as ``useAutosave`` stores it), or null; e.g. before replacing it. */
export async function savedDraft<T>(userId: string | null | undefined, key: string): Promise<T | null> {
  if (!userId) return null
  try {
    return (await readDraft<Envelope<T>>(`${PREFIX}${userId}:${key}`))?.value ?? null
  } catch {
    return null
  }
}

export interface AutosaveOptions {
  /** Debounce in ms (default 300). */
  delay?: number
  /** Save only while this returns true (for example while a modal is open); otherwise the draft is removed. */
  active?: () => boolean
  /** Ignore drafts older than this many ms (default 14 days). */
  maxAge?: number
}


export function useAutosave<T>(
  key: string,
  source: () => T,
  restore: (value: T) => void | Promise<void>,
  options: AutosaveOptions = {},
) {
  const { delay = 300, active = () => true, maxAge = 14 * 24 * 3600 * 1000 } = options
  const currentUser = useCurrentUser()
  const restored = ref(false)
  const savedAt = ref<number | null>(null)
  let storageKey: string | null = null
  let saving = false // true once restored: changes from now on are saved
  let typedEarly = false // the user changed the form before the draft loaded: keep their input
  let timer: ReturnType<typeof setTimeout> | undefined
  let markReady!: () => void
  /** Resolves once a saved draft was restored (or there was none): load data that depends on it after this. */
  const ready = new Promise<void>(resolve => { markReady = resolve })

  async function persist() {
    clearTimeout(timer)
    timer = undefined
    if (!saving || !storageKey) return
    if (!active()) {
      await deleteDraft(storageKey)
      savedAt.value = null
      return
    }
    const envelope: Envelope<unknown> = { value: toStorable(source()), savedAt: Date.now() }
    await writeDraft(storageKey, envelope)
    savedAt.value = envelope.savedAt
  }

  function schedule() {
    if (!saving) { typedEarly = true; return }
    clearTimeout(timer)
    timer = setTimeout(() => void persist(), delay)
  }

  /** Forget the draft (after a successful submit or an explicit discard). */
  async function clear() {
    clearTimeout(timer)
    timer = undefined
    savedAt.value = null
    if (storageKey) {
      takeSync(storageKey)
      await deleteDraft(storageKey)
    }
  }

  // A refresh or tab close hides the page first: write the pending change immediately.
  function flushPending() {
    if (!timer) return
    if (storageKey && active()) writeSync(storageKey, { value: toStorable(source()), savedAt: Date.now() })
    void persist()
  }
  function flushWhenHidden() {
    if (document.visibilityState === 'hidden') flushPending()
  }

  watch(source, schedule, { deep: true })

  onMounted(async () => {
    try {
      await restoreSaved()
    } finally {
      markReady()
    }
  })

  async function restoreSaved() {
    const owner = await currentUser.load().then(user => user.id, () => null) // drafts are per account
    if (!owner) return
    storageKey = `${PREFIX}${owner}:${key}`
    const stored = await readDraft<Envelope<T>>(storageKey)
    const mirror = takeSync<T>(storageKey) // the last keystrokes before a refresh, if newer
    const saved = mirror && (!stored || mirror.savedAt > stored.savedAt) ? mirror : stored
    if (typedEarly) {
      saving = true
      schedule()
    } else if (saved && Date.now() - saved.savedAt <= maxAge) {
      try {
        await restore(saved.value)
        restored.value = true
        savedAt.value = saved.savedAt
      } catch {
        await deleteDraft(storageKey) // incompatible draft from an older version of the form
      }
    } else if (saved) {
      await deleteDraft(storageKey)
    }
    saving = true
    document.addEventListener('visibilitychange', flushWhenHidden)
    window.addEventListener('pagehide', flushPending)
  }

  onBeforeUnmount(() => {
    flushPending() // navigating away inside the app
    document.removeEventListener('visibilitychange', flushWhenHidden)
    window.removeEventListener('pagehide', flushPending)
  })

  return { ready, restored, savedAt, clear, flush: persist }
}
