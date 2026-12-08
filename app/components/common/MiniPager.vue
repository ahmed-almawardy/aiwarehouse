<script setup lang="ts">
/** Compact "‹ 2 / 4 ›" pager for lists inside a card (a product's variants, a variant's stock rows). Hidden for one page. */
import { ChevronLeft, ChevronRight } from '@lucide/vue'
import { useAppPreferences } from '~/composables/useAppPreferences'

const props = defineProps<{ page: number; pages: number; label: string }>()
const emit = defineEmits<{ 'update:page': [page: number] }>()
const { t, intlLocale } = useAppPreferences()
const go = (next: number) => { if (next >= 0 && next < props.pages && next !== props.page) emit('update:page', next) }
const number = (value: number) => value.toLocaleString(intlLocale.value)
</script>

<template>
  <nav v-if="pages > 1" class="mini-pager" :aria-label="label" @click.stop>
    <button type="button" :disabled="page === 0" :aria-label="t('previousPage')" @click="go(page - 1)"><ChevronLeft class="flip-rtl" :size="14" /></button>
    <span aria-live="polite">{{ t('page') }} {{ number(page + 1) }} {{ t('of') }} {{ number(pages) }}</span>
    <button type="button" :disabled="page + 1 >= pages" :aria-label="t('nextPage')" @click="go(page + 1)"><ChevronRight class="flip-rtl" :size="14" /></button>
  </nav>
</template>

<style scoped>
.mini-pager { display: inline-flex; align-items: center; gap: 8px; color: var(--muted); font-size: 12px; font-weight: 650; font-variant-numeric: tabular-nums; }
.mini-pager button { width: 28px; height: 28px; display: grid; place-items: center; border: 1px solid var(--line); border-radius: 8px; background: var(--panel); color: var(--text); cursor: pointer; }
.mini-pager button:hover:not(:disabled) { border-color: var(--accent-border); color: var(--accent-text); }
.mini-pager button:disabled { opacity: .45; cursor: not-allowed; }
html[dir="rtl"] .flip-rtl { transform: scaleX(-1); }
</style>
