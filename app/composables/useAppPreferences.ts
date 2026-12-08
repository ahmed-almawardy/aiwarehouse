import { messages, localeIntlTags, localeDirections, type AppLocale, type AppTheme } from '../i18n/messages'

export function useAppPreferences() {
  const locale = useState<AppLocale>('aiwarehouse-locale', () => 'ar')
  const theme = useState<AppTheme>('aiwarehouse-theme', () => 'aurum')
  const intlLocale = computed(() => localeIntlTags[locale.value])
  const direction = computed(() => localeDirections[locale.value])

  function t(key: string): string {
    return messages[locale.value][key] ?? messages.en[key] ?? key
  }

  function setLocale(value: AppLocale) {
    locale.value = value
  }

  function setTheme(value: AppTheme) {
    theme.value = value
  }

  return { locale, theme, intlLocale, direction, t, setLocale, setTheme }
}
