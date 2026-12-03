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
    content: theme.value === 'aurum' ? '#F7F9FC' : theme.value === 'porcelain' ? '#F7F5F0' : '#F3F6F9',
  }],
})))
</script>

<template>
  <NuxtPage />
</template>
