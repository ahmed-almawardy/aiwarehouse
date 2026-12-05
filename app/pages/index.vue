<script setup lang="ts">
// "/" has no screen of its own: auth.global.ts redirects it to the role's landing page
// (dashboard, or the catalog for read-only roles). This only shows if that redirect is slow.
import { useAppPreferences } from '../composables/useAppPreferences'

const { t } = useAppPreferences()
</script>

<template>
  <main class="landing-redirect" role="status"><span class="landing-spinner" />{{ t('loading') }}</main>
</template>

<style scoped>
.landing-redirect { min-height: 100vh; display: flex; align-items: center; justify-content: center; gap: 12px; background: var(--bg); color: var(--muted); font-family: var(--font-sans); }
.landing-spinner { width: 18px; height: 18px; border: 2px solid var(--accent-border); border-top-color: var(--accent); border-radius: 50%; animation: landing-spin .8s linear infinite; }
@keyframes landing-spin { to { transform: rotate(360deg); } }
</style>
