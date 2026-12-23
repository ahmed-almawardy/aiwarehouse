<script setup lang="ts">
import { useAppPreferences } from './composables/useAppPreferences'

const { locale, theme, direction } = useAppPreferences()
// Nuxt clears the indicator on navigation completion and errors. Skip fast navigations.
const { isLoading } = useLoadingIndicator({ throttle: 140, hideDelay: 0, resetDelay: 0 })
useHead(computed(() => ({
  htmlAttrs: {
    lang: locale.value,
    dir: direction.value,
    'data-theme': theme.value,
  },
  meta: [{
    name: 'theme-color',
    content: theme.value === 'aurum' ? '#0A0B0F' : theme.value === 'porcelain' ? '#F6F3EC' : '#F1F4FA',
  }],
})))
</script>

<template>
  <NuxtPage />
  <ImageLightbox />
  <ConfirmDialog />
  <!-- Toasts: bottom end of the page, 5 seconds with a progress line, paused while the pointer or focus is on them. -->
  <AppToaster />
  <AppLoader v-if="isLoading" fullscreen />
</template>
