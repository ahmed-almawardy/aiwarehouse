<script setup lang="ts">
import { useAppPreferences } from './composables/useAppPreferences'

const { locale, theme, direction } = useAppPreferences()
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
</template>
