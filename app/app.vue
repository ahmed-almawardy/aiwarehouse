<script setup lang="ts">
import { useAppPreferences } from './composables/useAppPreferences'

const { locale, theme, direction } = useAppPreferences()
/** Toasts open at the end side of the page: the right in English, the left in Arabic. */
const toastPosition = computed(() => (direction.value === 'rtl' ? 'bottom-left' : 'bottom-right'))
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
  <!-- Toasts last 5 seconds with a progress bar, and wait while the pointer is over them. -->
  <UToaster :position="toastPosition" :duration="5000" :max="3" />
</template>
