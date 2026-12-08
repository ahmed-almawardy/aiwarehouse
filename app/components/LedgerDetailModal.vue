<script setup lang="ts">
import { onBeforeUnmount, onMounted } from 'vue'
import { ImageOff, X } from '@lucide/vue'
import { useAppPreferences } from '~/composables/useAppPreferences'

/** Read-only info window for one ledger row (Received from merchants, Withdrawals): photo + label/value facts. */
export interface LedgerFact { label: string; value: string; wide?: boolean; color?: string | null; ltr?: boolean }

defineProps<{ title: string; subtitle?: string; photo?: string | null; alt?: string; facts: LedgerFact[] }>()
const emit = defineEmits<{ close: [] }>()
const { t } = useAppPreferences()

const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') emit('close') }
onMounted(() => window.addEventListener('keydown', onKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <Teleport to="body">
    <div class="ld-backdrop" @click.self="emit('close')">
      <section class="ld-modal" role="dialog" aria-modal="true" aria-labelledby="ld-title">
        <header>
          <div><p dir="auto">{{ subtitle }}</p><h2 id="ld-title">{{ title }}</h2></div>
          <button type="button" class="ld-close" :aria-label="t('cancel')" @click="emit('close')"><X :size="18" /></button>
        </header>
        <div class="ld-body">
          <figure class="ld-image">
            <img v-if="photo" v-lightbox :title="t('lightboxHint')" :src="photo" :alt="alt || ''">
            <ImageOff v-else :size="30" />
          </figure>
          <dl class="ld-facts">
            <div v-for="fact in facts" :key="fact.label" :class="{ wide: fact.wide }">
              <dt>{{ fact.label }}</dt>
              <dd :dir="fact.ltr ? 'ltr' : 'auto'"><i v-if="fact.color" :style="{ backgroundColor: fact.color }" />{{ fact.value }}</dd>
            </div>
          </dl>
        </div>
      </section>
    </div>
  </Teleport>
</template>

<style scoped>
.ld-backdrop { position: fixed; inset: 0; z-index: 80; display: grid; place-items: center; padding: 18px; background: rgb(8 10 16 / .55); backdrop-filter: blur(3px); }
.ld-modal { width: min(720px, 100%); max-height: calc(100dvh - 36px); overflow: auto; border: 1px solid var(--line); border-radius: var(--radius-lg); background: var(--panel); box-shadow: 0 30px 80px rgb(0 0 0 / .3); animation: premium-pop var(--dur-base) var(--ease-out); }
.ld-modal header { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; padding: 18px 22px 14px; border-bottom: 1px solid var(--line); }
.ld-modal header p { margin: 0 0 2px; color: var(--muted); font-size: 12.5px; font-weight: 600; }
.ld-modal h2 { margin: 0; font-size: 18px; }
.ld-close { display: inline-grid; place-items: center; width: 36px; height: 36px; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel-2); color: var(--muted); cursor: pointer; }
.ld-body { display: grid; grid-template-columns: 200px minmax(0, 1fr); gap: 20px; padding: 18px 22px 22px; }
.ld-image { margin: 0; aspect-ratio: 1; display: grid; place-items: center; overflow: hidden; border-radius: var(--radius-lg); border: 1px solid var(--line); background: var(--panel-3); color: var(--muted-2); }
.ld-image img { width: 100%; height: 100%; object-fit: cover; }
.ld-facts { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px 18px; margin: 0; align-content: start; }
.ld-facts .wide { grid-column: 1 / -1; }
.ld-facts dt { color: var(--muted-2); font-size: 11.5px; font-weight: 650; text-transform: uppercase; letter-spacing: .04em; }
.ld-facts dd { display: flex; align-items: center; gap: 7px; margin: 3px 0 0; color: var(--text); font-size: 14px; font-weight: 600; overflow-wrap: anywhere; white-space: pre-line; }
.ld-facts dd i { width: 14px; height: 14px; flex: none; border-radius: 50%; border: 1px solid var(--line-strong); }
@media (max-width: 640px) {
  .ld-body { grid-template-columns: 1fr; }
  .ld-image { max-width: 220px; }
  .ld-facts { grid-template-columns: 1fr; }
}
</style>
