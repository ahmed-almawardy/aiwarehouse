export function resolveMediaUrl(value: string | undefined, apiUrl: (path: string) => string): string | undefined {
  if (!value) return undefined
  if (/^(https?:|blob:|data:)/i.test(value)) return value
  if (value.startsWith('/')) return apiUrl(value)
  return apiUrl(`/media/library/${value.replace(/^\/+/, '')}`)
}
