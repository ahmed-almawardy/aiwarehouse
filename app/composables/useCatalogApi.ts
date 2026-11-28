import type { SearchResponse } from '../types/catalog'

export function useCatalogApi() {
  const config = useRuntimeConfig()
  const apiBase = String(config.public.apiBase ?? '').replace(/\/$/, '')

  function apiUrl(path: string): string {
    if (/^(https?:|blob:|data:)/i.test(path)) return path
    return `${apiBase}${path.startsWith('/') ? path : `/${path}`}`
  }

  async function parseResponse(response: Response): Promise<SearchResponse> {
    const data = await response.json().catch(() => ({})) as SearchResponse
    if (!response.ok) {
      throw new Error(data.detail || `Request failed (${response.status})`)
    }
    return data
  }

  async function searchByImage(file: File): Promise<SearchResponse> {
    const form = new FormData()
    form.append('file', file)
    const response = await fetch(apiUrl('/api/v1/products/search-by-image'), {
      method: 'POST',
      credentials: 'include',
      body: form
    })
    return parseResponse(response)
  }

  async function searchByBarcodeImage(file: File): Promise<SearchResponse> {
    const form = new FormData()
    form.append('file', file)
    const response = await fetch(apiUrl('/api/v1/products/scan-barcode'), {
      method: 'POST',
      credentials: 'include',
      body: form
    })
    return parseResponse(response)
  }

  async function searchByBarcodeValue(value: string): Promise<SearchResponse> {
    const response = await fetch(
      apiUrl(`/api/v1/products/by-barcode/${encodeURIComponent(value.trim())}`),
      { method: 'GET', cache: 'no-store', credentials: 'include' }
    )
    return parseResponse(response)
  }

  return {
    apiBase,
    apiUrl,
    searchByImage,
    searchByBarcodeImage,
    searchByBarcodeValue
  }
}
