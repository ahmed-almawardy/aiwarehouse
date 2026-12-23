<script setup lang="ts">
/**
 * The logo: a warehouse drawn as a barcode. Five bars stand under a gable roof, and the top of the middle one is cut
 * free, so it reads as the "i" of AI. The grid is 16 units (bars 2·1·2·1·2 wide, 1 apart), so it is sharp at 16, 32 and
 * 48 px. The files in public/ (favicon.svg, favicon.ico, apple-touch-icon.png) hold the same shape.
 */
defineProps<{ large?: boolean }>()
</script>

<template>
  <span :class="['brand-mark', { large }]" aria-hidden="true">
    <svg viewBox="0 0 16 16" width="32" height="32" fill="currentColor"><path d="M2 13V6L4 5V13ZM5 13V4.5L6 4V13ZM7 13V7H9V13ZM7 6V3.5L8 3L9 3.5V6ZM10 13V4L11 4.5V13ZM12 13V5L14 6V13Z" /></svg>
  </span>
</template>

<style scoped>
.brand-mark { flex: none; display: grid; place-items: center; width: 40px; height: 40px; border-radius: 13px; color: var(--accent-contrast); background: linear-gradient(145deg, var(--accent), var(--accent-dark)); box-shadow: 0 9px 26px color-mix(in srgb, var(--accent) 25%, transparent); }
.brand-mark.large { width: 48px; height: 48px; border-radius: 15px; }
</style>
