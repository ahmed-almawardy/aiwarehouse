/**
 * "Send to AI Warehouse": import a product through the person's own browser. Used when a store refuses our server (a
 * data-centre address gets a robot check, or no answer at all) while it serves the person normally.
 *
 * 1. The bookmark (bookmarkletHref) runs on the store's product page. It connects to AI Warehouse — the tab that opened
 *    the page, else a new tab at /admin/productInventory?import=browser — and shows a small status box on the page.
 * 2. AI Warehouse (runBrowserImport) sends the API what it has; the API answers with the store pages it still needs
 *    (the same pages it would fetch itself); the bookmark fetches those and posts them back; until the product is read.
 * Safety: the bookmark fetches only the store's own product pages (same site, product paths), first without the
 * person's store cookies (their store account is untouched); the app accepts messages only from the three stores.
 */
import type { ImportedListing } from '../composables/useAdminApi'
import { importStore } from './productImport'

/** A click on the bookmark: the store tab that sent it, and the product page it is on. */
export interface BrowserJob { source: MessageEventSource; origin: string; url: string; run: string }
export interface NeedItem { key: string; url: string; headers: Record<string, string>; cookies: boolean }
export interface CapturedPage { key: string; status: number; text: string; cookies: boolean }
export type PagesAnswer = ImportedListing | { need: NeedItem[] }

/** A message from one of the three stores' own sites (https only). */
export function isStoreOrigin(origin: string): boolean {
  return origin.startsWith('https://') && importStore(`${origin}/`) !== null
}

export interface HelperTexts { connecting: string; reading: string; noAnswer: string }

/**
 * Runs on the store's product page; its source text is the bookmark, so it must not use anything from outside.
 * APP is AI Warehouse's own address (the bookmark is made there).
 */
export function storePageHelper(APP: string, TEXT: HelperTexts) {
  const page = window as Window & { __aiwhImport?: () => void }
  if (page.__aiwhImport) { page.__aiwhImport(); return }
  // Product pages: Amazon /dp/<ASIN>, Noon's catalogue and /p/ pages, Jumia's .html pages; and store pages (Add store):
  // Amazon's results (/s), Noon's store and category pages.
  const PATHS = [/\/dp\/[A-Z0-9]{10}/i, /\/gp\/product\/[A-Z0-9]{10}/i, /^\/_svc\/catalog\/api\/v3\/u\//, /\/p\/?$/, /\.html$/,
    /^(\/-\/[a-z]{2})?\/s\/?$/, /^\/[a-z]+-(en|ar)\/[\w%.\-/]*$/]
  const box = document.createElement('div')
  box.setAttribute('role', 'status')
  box.style.cssText = 'position:fixed;z-index:2147483647;top:16px;left:50%;transform:translateX(-50%);max-width:min(440px,92vw);'
    + 'padding:12px 18px;border-radius:12px;background:#1f2937;color:#fff;text-align:center;'
    + 'font:600 14px/1.55 system-ui,-apple-system,"Segoe UI",Tahoma,sans-serif;box-shadow:0 12px 32px rgba(0,0,0,.35)'
  const show = (text: string) => { box.textContent = text; if (!box.isConnected) document.body.appendChild(box) }
  let app: Window | null = null
  let ready = false
  let opened = false
  let tries = 0
  let run = ''
  // AI Warehouse is the tab that opened this page (its "Open the product page" button), else its own tab, opened once.
  const openApp = () => {
    const named = window.open('', 'aiwarehouse-import')
    // A tab we may read is not AI Warehouse (a new blank tab, or a store page): load AI Warehouse there.
    try { if (named?.location.href) named.location.href = `${APP}/admin/productInventory?import=browser` } catch { /* AI Warehouse: not readable from here */ }
    return named
  }
  const hello = () => {
    if (ready) return
    tries += 1
    if (tries === 7 && app === window.opener) app = null // the tab that opened this page did not answer
    if (!app && !opened) { opened = true; app = openApp() }
    if (opened && (!app || app.closed)) { show(TEXT.noAnswer); return } // blocked, closed, or this page may not talk to other tabs
    try { app?.postMessage({ type: 'aiwh:hello', url: location.href, run }, APP) } catch { /* AI Warehouse is still loading */ }
    if (tries < 120) setTimeout(hello, 500)
    else show(TEXT.noAnswer)
  }
  page.__aiwhImport = () => {
    app = window.opener && !window.opener.closed ? window.opener : null
    ready = opened = false
    tries = 0
    run = Math.random().toString(36).slice(2)
    show(TEXT.connecting)
    hello()
  }
  window.addEventListener('message', async (event: MessageEvent) => {
    const data = event.data
    if (event.origin !== APP || !data || typeof data !== 'object' || !event.source) return
    const reply = (message: object) => (event.source as Window).postMessage(message, APP)
    if (data.type === 'aiwh:ready') { ready = true; show(String(data.text || TEXT.reading)); return }
    if (data.type === 'aiwh:done') { ready = true; show(String(data.text || '')); setTimeout(() => box.remove(), 8000); return }
    if (data.type !== 'aiwh:fetch' || !Array.isArray(data.requests)) return
    ready = true
    const queue: Array<{ key: string; url: string; headers?: Record<string, string>; cookies?: boolean }> = data.requests.slice(0, 80)
    const fetchOne = async (request: (typeof queue)[number]) => {
      const result = { key: String(request.key), status: 0, text: '', cookies: Boolean(request.cookies) }
      try {
        const url = new URL(String(request.url), location.origin)
        if (url.origin === location.origin && PATHS.some(path => path.test(url.pathname))) {
          const response = await fetch(url.href, { headers: request.headers || {}, credentials: request.cookies ? 'include' : 'omit' })
          result.status = response.status
          result.text = await response.text()
        }
      } catch { /* status 0: this page could not be read in the browser */ }
      reply({ type: 'aiwh:page', id: data.id, page: result })
    }
    const worker = async () => { for (let request = queue.shift(); request; request = queue.shift()) await fetchOne(request) }
    await Promise.all([worker(), worker(), worker()])
  })
  page.__aiwhImport()
}

/** The bookmark's address: the helper above, told AI Warehouse's address and the texts in the page's language. */
export function bookmarkletHref(appOrigin: string, texts: HelperTexts): string {
  const source = `(${storePageHelper.toString()})(${JSON.stringify(appOrigin)},${JSON.stringify(texts)})`
  return `javascript:${encodeURIComponent(`void ${source}`)}`
}

/** Ask the bookmark for pages; ``onPage`` counts them as they arrive. Fails after 90 s without a page. */
export function askBrowser(job: BrowserJob, need: NeedItem[], onPage: (count: number) => void, signal?: AbortSignal): Promise<CapturedPage[]> {
  return new Promise((resolve, reject) => {
    const id = `${Date.now().toString(36)}${Math.random().toString(36).slice(2)}`
    const pages: CapturedPage[] = []
    let timer: ReturnType<typeof setTimeout> | undefined
    const finish = (error?: Error) => {
      clearTimeout(timer)
      window.removeEventListener('message', onMessage)
      signal?.removeEventListener('abort', onAbort)
      if (error) reject(error)
      else resolve(pages)
    }
    const arm = () => { clearTimeout(timer); timer = setTimeout(() => finish(new Error('browser-timeout')), 90_000) }
    const onAbort = () => finish(new DOMException('Aborted', 'AbortError'))
    const onMessage = (event: MessageEvent) => {
      const data = event.data
      if (event.origin !== job.origin || event.source !== job.source || data?.type !== 'aiwh:page' || data.id !== id) return
      const page = data.page
      if (!page || typeof page.key !== 'string') return
      pages.push({ key: page.key, status: Number(page.status) || 0, text: typeof page.text === 'string' ? page.text : '', cookies: Boolean(page.cookies) })
      onPage(pages.length)
      if (pages.length >= need.length) finish()
      else arm()
    }
    window.addEventListener('message', onMessage)
    signal?.addEventListener('abort', onAbort)
    arm()
    ;(job.source as WindowProxy).postMessage({ type: 'aiwh:fetch', id, requests: need }, job.origin)
  })
}

/** The pages as one upload: JSON, gzipped when the browser can (Amazon pages are large; they compress well). */
export function packPages(url: string, pages: CapturedPage[]): Promise<Blob> {
  return packBundle({ url, pages })
}

/** Any bundle of pages (Add store sends {target, pages}). */
export async function packBundle(body: object): Promise<Blob> {
  const json = new Blob([JSON.stringify(body)], { type: 'application/json' })
  if (typeof CompressionStream === 'undefined') return json
  return await new Response(json.stream().pipeThrough(new CompressionStream('gzip'))).blob()
}

/** Tell the bookmark's status box on the store page what happened. */
export function tellBrowser(job: BrowserJob, text: string) {
  try { (job.source as WindowProxy).postMessage({ type: 'aiwh:done', text }, job.origin) } catch { /* the store tab was closed */ }
}
