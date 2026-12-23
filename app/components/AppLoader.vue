<script setup lang="ts">
defineProps<{ fullscreen?: boolean; compact?: boolean }>()
const { t } = useAppPreferences()
</script>

<template>
  <div
    class="app-loader"
    :class="{ 'app-loader--screen': fullscreen, 'app-loader--compact': compact }"
    role="status"
    :aria-label="t('loading')"
  >
    <span class="app-loader-orbit" aria-hidden="true">
      <BrandMark :large="fullscreen" />
    </span>
  </div>
</template>
