import {
  localeDirections,
  localeLabels,
  type AppLocale,
  type AppTheme,
} from '../i18n/messages'
import { LEGACY_PREFIX } from '../utils/legacyName'

const COOKIE_MAX_AGE = 60 * 60 * 24 * 365

function isAppLocale(value: unknown): value is AppLocale {
  return typeof value === 'string' && Object.prototype.hasOwnProperty.call(localeLabels, value)
}

function normalizeAppTheme(value: unknown): AppTheme | null {
  if (value === 'aurum' || value === 'porcelain' || value === 'sapphire') return value
  // Migrate every earlier theme generation without losing a user's preference.
  if (value === 'dark' || value === 'nocturne') return 'aurum'
  if (value === 'white' || value === 'atelier') return 'porcelain'
  if (value === 'mixed' || value === 'riviera') return 'sapphire'
  return null
}

/**
 * Use cookies as the server-readable source of truth so a refresh renders the
 * saved locale/direction immediately. Existing localStorage preferences are
 * migrated once for users upgrading from versions that stored browser state only.
 */
export default defineNuxtPlugin(() => {
  // Carry over the cookies saved before the rename (see utils/legacyName.ts), on the server and in the browser.
  const cookieHeader = import.meta.server ? (useRequestHeaders(['cookie']).cookie || '') : document.cookie
  const hasCookie = (name: string) => cookieHeader.split(';').some(part => part.trim().startsWith(`${name}=`))
  for (const kind of ['locale', 'theme'] as const) {
    const legacy = useCookie<string | null>(`${LEGACY_PREFIX}_${kind}`, { path: '/' })
    if (legacy.value && !hasCookie(`aiwarehouse_${kind}`)) {
      useCookie<string>(`aiwarehouse_${kind}`, { maxAge: COOKIE_MAX_AGE, sameSite: 'lax', path: '/' }).value = legacy.value
    }
    if (legacy.value) legacy.value = null // removes the old cookie
  }

  const localeCookie = useCookie<AppLocale>('aiwarehouse_locale', {
    default: () => 'ar',
    maxAge: COOKIE_MAX_AGE,
    sameSite: 'lax',
    path: '/',
  })
  const themeCookie = useCookie<string>('aiwarehouse_theme', {
    default: () => 'aurum',
    maxAge: COOKIE_MAX_AGE,
    sameSite: 'lax',
    path: '/',
  })

  const locale = useState<AppLocale>('aiwarehouse-locale', () =>
    isAppLocale(localeCookie.value) ? localeCookie.value : 'ar',
  )
  const initialTheme = normalizeAppTheme(themeCookie.value) ?? 'aurum'
  const theme = useState<AppTheme>('aiwarehouse-theme', () => initialTheme)
  if (themeCookie.value !== initialTheme) themeCookie.value = initialTheme

  if (import.meta.client) {
    try {
      const hasLocaleCookie = document.cookie.split(';').some((part) => part.trim().startsWith('aiwarehouse_locale='))
      const hasThemeCookie = document.cookie.split(';').some((part) => part.trim().startsWith('aiwarehouse_theme='))
      const legacyLocale = localStorage.getItem('aiwarehouse.locale') ?? localStorage.getItem(`${LEGACY_PREFIX}.locale`)
      const legacyTheme = localStorage.getItem('aiwarehouse.theme') ?? localStorage.getItem(`${LEGACY_PREFIX}.theme`)

      if (!hasLocaleCookie && isAppLocale(legacyLocale)) {
        locale.value = legacyLocale
        localeCookie.value = legacyLocale
      }
      if (!hasThemeCookie && legacyTheme) {
        const migratedTheme = normalizeAppTheme(legacyTheme)
        if (migratedTheme) {
          theme.value = migratedTheme
          themeCookie.value = migratedTheme
        }
      }
    } catch {
      // Cookies remain the SSR source of truth when browser storage is disabled.
    }
  }

  const applyDocumentPreferences = () => {
    if (!import.meta.client) return
    const root = document.documentElement
    root.lang = locale.value
    root.dir = localeDirections[locale.value]
    root.dataset.theme = theme.value
    root.style.colorScheme = 'light'
    document.body?.setAttribute('data-theme', theme.value)
  }

  // Persist synchronously; Nuxt useCookie also serializes values into the SSR response.
  watch([locale, theme], () => {
    localeCookie.value = locale.value
    themeCookie.value = theme.value
    if (import.meta.client) {
      try {
        localStorage.setItem('aiwarehouse.locale', locale.value)
        localStorage.setItem('aiwarehouse.theme', theme.value)
      } catch {
        // The cookie still preserves the selection across requests.
      }
      applyDocumentPreferences()
    }
  }, { flush: 'sync' })

  applyDocumentPreferences()
})
