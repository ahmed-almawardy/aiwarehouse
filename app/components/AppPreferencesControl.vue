<script setup lang="ts">
import { nextTick, ref } from 'vue'
import { useAppPreferences } from '../composables/useAppPreferences'
import { localeDirections, localeLabels, type AppLocale, type AppTheme } from '../i18n/messages'
import { Check, ChevronDown, Languages, Palette, Sparkles } from '@lucide/vue'

const { locale, theme, t, setLocale, setTheme } = useAppPreferences()
const themePickerOpen = ref(false)
const themePickerTrigger = ref<HTMLButtonElement | null>(null)
function toggleThemePicker() { themePickerOpen.value = !themePickerOpen.value }
const themeOptions: Array<{ value: AppTheme; nameKey: string; descriptionKey: string; signature: string }> = [
  { value: 'aurum', nameKey: 'themeAurum', descriptionKey: 'themeAurumDesc', signature: '01 · OBSIDIAN / GOLD' },
  { value: 'porcelain', nameKey: 'themePorcelain', descriptionKey: 'themePorcelainDesc', signature: '02 · IVORY / EMERALD' },
  { value: 'sapphire', nameKey: 'themeSapphire', descriptionKey: 'themeSapphireDesc', signature: '03 · PEARL / SAPPHIRE' },
]
const selectedThemeLabel = () => {
  const option = themeOptions.find((item) => item.value === theme.value)
  return option ? t(option.nameKey) : t('themeSapphire')
}
/** View transitions (theme reveal, language cross-fade) when the browser has them and motion is welcome. */
const canAnimate = () => 'startViewTransition' in document && !window.matchMedia('(prefers-reduced-motion: reduce)').matches

/** A new language cross-fades: the page flips between right-to-left and left-to-right without a jump. */
function onLocaleChange(event: Event) {
  const value = (event.target as HTMLSelectElement).value as AppLocale
  if (!canAnimate()) return setLocale(value)
  document.startViewTransition(async () => {
    document.documentElement.lang = value
    document.documentElement.dir = localeDirections[value]
    setLocale(value)
    await nextTick()
  })
}

/** The new theme opens as a circle from the option that was clicked; without view transitions it simply switches. */
async function chooseTheme(value: AppTheme, event?: MouseEvent) {
  const root = document.documentElement
  if (value !== theme.value && canAnimate()) {
    const box = (event?.currentTarget as HTMLElement | undefined)?.getBoundingClientRect()
    const x = box ? box.left + box.width / 2 : window.innerWidth / 2
    const y = box ? box.top + box.height / 2 : 0
    const radius = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y))
    root.classList.add('theme-reveal')
    const transition = document.startViewTransition(async () => {
      root.dataset.theme = value
      setTheme(value)
      themePickerOpen.value = false
      await nextTick()
    })
    transition.ready.then(() => root.animate(
      { clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${radius}px at ${x}px ${y}px)`] },
      { duration: 650, easing: 'cubic-bezier(.22, 1, .36, 1)', pseudoElement: '::view-transition-new(root)' },
    )).catch(() => undefined)
    transition.finished.finally(() => root.classList.remove('theme-reveal'))
  } else {
    setTheme(value)
    themePickerOpen.value = false
  }
  await nextTick()
  themePickerTrigger.value?.focus()
}
function closeThemePicker(event: KeyboardEvent) {
  if (event.key === 'Escape' && themePickerOpen.value) {
    themePickerOpen.value = false
    void nextTick(() => themePickerTrigger.value?.focus())
  }
}
</script>

<template>
  <div class="app-preferences-control" :aria-label="t('theme') + ' / ' + t('language')">
    <div class="theme-picker" @keydown="closeThemePicker">
      <button ref="themePickerTrigger" type="button" class="theme-picker-trigger" :aria-label="t('theme')" :title="t('theme')" :aria-expanded="themePickerOpen" aria-controls="theme-picker-menu" @click="toggleThemePicker">
        <span class="theme-trigger-icon"><Palette :size="15" aria-hidden="true" /></span>
        <span class="theme-trigger-copy"><small>{{ t('theme') }}</small><strong>{{ selectedThemeLabel() }}</strong></span>
        <ChevronDown :size="13" aria-hidden="true" />
      </button>
      <CollapseTransition>
      <div v-if="themePickerOpen" id="theme-picker-menu" class="theme-picker-menu" role="group" :aria-label="t('theme')">
        <header class="theme-picker-heading">
          <span class="theme-picker-heading-icon"><Sparkles :size="16" /></span>
          <span><small>{{ t('themeCollection') }}</small><strong>{{ t('themeSelectionHint') }}</strong></span>
          <span class="theme-picker-count">03</span>
        </header>
        <button
          v-for="option in themeOptions"
          :key="option.value"
          type="button"
          class="theme-picker-option"
          :class="{ selected: theme === option.value }"
          :aria-pressed="theme === option.value"
          @click="chooseTheme(option.value, $event)"
        >
          <span class="theme-preview" :class="`theme-preview--${option.value}`" aria-hidden="true">
            <i class="theme-preview-sidebar"><b /><b /><b /></i>
            <i class="theme-preview-workspace">
              <b class="theme-preview-toolbar" /><b class="theme-preview-heading" />
              <i class="theme-preview-metrics"><b /><b /><b /></i>
              <i class="theme-preview-chart"><b /><b /><b /><b /><b /></i>
            </i>
          </span>
          <span class="theme-picker-copy">
            <span class="theme-picker-signature">{{ option.signature }}</span>
            <strong>{{ t(option.nameKey) }}</strong>
            <small>{{ t(option.descriptionKey) }}</small>
          </span>
          <span class="theme-picker-check" :class="{ active: theme === option.value }" aria-hidden="true"><Check v-if="theme === option.value" :size="14" /></span>
        </button>
      </div>
      </CollapseTransition>
    </div>
    <label class="preference-select language-preference" :title="t('language')">
      <Languages :size="14" aria-hidden="true" />
      <select :value="locale" :aria-label="t('language')" @change="onLocaleChange">
        <option v-for="(label, code) in localeLabels" :key="code" :value="code">{{ label }}</option>
      </select>
    </label>
  </div>
</template>
