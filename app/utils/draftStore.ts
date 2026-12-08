/**
 * Device-local draft storage for unsaved form input (see composables/useAutosave.ts).
 *
 * IndexedDB is used instead of localStorage because drafts may hold File objects
 * (selected photos), which only the structured-clone algorithm can persist.
 * Every call is best-effort: when storage is unavailable (private mode, quota, SSR)
 * the dashboard keeps working without drafts.
 */
const DB_NAME = 'catalogai-drafts'
const STORE = 'drafts'

let dbPromise: Promise<IDBDatabase | null> | null = null

function openDb(): Promise<IDBDatabase | null> {
  if (typeof indexedDB === 'undefined') return Promise.resolve(null)
  dbPromise ??= new Promise(resolve => {
    try {
      const request = indexedDB.open(DB_NAME, 1)
      request.onupgradeneeded = () => request.result.createObjectStore(STORE)
      request.onsuccess = () => resolve(request.result)
      request.onerror = () => resolve(null)
      request.onblocked = () => resolve(null)
    } catch {
      resolve(null)
    }
  })
  return dbPromise
}

async function run<T>(mode: IDBTransactionMode, action: (store: IDBObjectStore) => IDBRequest<T> | void): Promise<T | undefined> {
  const db = await openDb()
  if (!db) return undefined
  return new Promise(resolve => {
    try {
      const transaction = db.transaction(STORE, mode)
      const request = action(transaction.objectStore(STORE))
      transaction.oncomplete = () => resolve(request ? request.result : undefined)
      transaction.onerror = () => resolve(undefined)
      transaction.onabort = () => resolve(undefined)
    } catch {
      resolve(undefined)
    }
  })
}

export const readDraft = <T>(key: string) => run<T>('readonly', store => store.get(key) as IDBRequest<T>)
export const writeDraft = (key: string, value: unknown) => run('readwrite', store => { store.put(value, key) })
export const deleteDraft = (key: string) => run('readwrite', store => { store.delete(key) })
/** Delete every draft whose key starts with `prefix` (all drafts of one user on sign-out). */
export const deleteDraftsWithPrefix = (prefix: string) =>
  run('readwrite', store => { store.delete(IDBKeyRange.bound(prefix, `${prefix}￿`)) })

/**
 * Copy a reactive value into plain data the structured-clone algorithm accepts:
 * Vue proxies become plain objects/arrays, File/Blob/Date are kept, functions are dropped.
 */
export function toStorable(value: unknown): unknown {
  if (value === null || typeof value !== 'object') return typeof value === 'function' ? undefined : value
  if (value instanceof Blob || value instanceof Date) return value
  if (Array.isArray(value)) return value.map(toStorable)
  const result: Record<string, unknown> = {}
  for (const [key, item] of Object.entries(value)) {
    const stored = toStorable(item)
    if (stored !== undefined) result[key] = stored
  }
  return result
}
