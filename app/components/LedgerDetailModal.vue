<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { ImageOff, X } from '@lucide/vue'
import type { MerchantSku } from '~/composables/useAdminApi'
import { useAppPreferences } from '~/composables/useAppPreferences'

/**
 * Read-only info window for one row (Products, Received from merchants, Withdrawals): photo, label/value facts and every
 * merchant's SKU of the variant. A value starts on the side its label does (the right in Arabic), whatever it is: a price, a
 * date or an e-mail keeps its own direction inside its <bdi>, never the box around it.
 */
export interface LedgerFact { label: string; value: string; wide?: boolean; color?: string | null; dir?: 'ltr' | 'rtl' }

defineProps<{ title: string; subtitle?: string; photo?: string | null; alt?: string; facts: LedgerFact[]; skus?: MerchantSku[] | null }>()
const emit = defineEmits<{ close: [] }>()
const { t } = useAppPreferences()
const dialog = ref<HTMLElement | null>(null)
const opener = import.meta.client ? document.activeElement as HTMLElement | null : null

const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') emit('close') }
onMounted(() => { window.addEventListener('keydown', onKey); dialog.value?.focus() })
onBeforeUnmount(() => { window.removeEventListener('keydown', onKey); if (opener?.isConnected) opener.focus() })
</script>

<template>
  <Teleport to="body">
    <div class="ld-backdrop" @click.self="emit('close')">
      <section ref="dialog" class="ld-modal" role="dialog" aria-modal="true" aria-labelledby="ld-title" tabindex="-1">
        <header>
          <div><p><bdi>{{ subtitle }}</bdi></p><h2 id="ld-title">{{ title }}</h2></div>
          <button type="button" class="ld-close" :aria-label="t('close')" :title="t('close')" @click="emit('close')"><X :size="18" /></button>
        </header>
        <div class="ld-body">
          <figure class="ld-image">
            <img v-if="photo" v-lightbox :title="t('lightboxHint')" :src="photo" :alt="alt || ''">
            <ImageOff v-else :size="30" />
          </figure>
          <dl class="ld-facts">
            <div v-for="fact in facts" :key="fact.label" :class="{ wide: fact.wide }">
              <dt>{{ fact.label }}</dt>
              <dd><i v-if="fact.color" :style="{ backgroundColor: fact.color }" /><bdi :dir="fact.dir ?? 'auto'">{{ fact.value }}</bdi></dd>
            </div>
            <div v-if="skus" class="wide">
              <dt>{{ t('invMerchantSkus') }}</dt>
              <dd class="ld-skus">
                <span v-for="entry in skus" :key="entry.id ?? entry.sku" class="ld-sku"><bdi>{{ entry.merchant_name || '—' }}</bdi><code dir="ltr">{{ entry.sku }}</code></span>
                <template v-if="!skus.length">—</template>
              </dd>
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
.ld-modal:focus { outline: none; }
.ld-modal header { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; padding: 18px 22px 14px; border-bottom: 1px solid var(--line); }
.ld-modal header p { margin: 0 0 2px; color: var(--muted); font-size: 12.5px; font-weight: 600; }
.ld-modal h2 { margin: 0; font-size: 18px; }
.ld-close { display: inline-grid; place-items: center; width: 36px; height: 36px; flex: none; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel-2); color: var(--muted); cursor: pointer; }
.ld-body { display: grid; grid-template-columns: 200px minmax(0, 1fr); gap: 20px; padding: 18px 22px 22px; }
.ld-image { margin: 0; aspect-ratio: 1; display: grid; place-items: center; overflow: hidden; border-radius: var(--radius-lg); border: 1px solid var(--line); background: var(--panel-3); color: var(--muted-2); }
.ld-image img { width: 100%; height: 100%; object-fit: cover; }
.ld-facts { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px 18px; margin: 0; align-content: start; }
.ld-facts .wide { grid-column: 1 / -1; }
.ld-facts dt { color: var(--muted); font-size: 11.5px; font-weight: 650; text-transform: uppercase; letter-spacing: .04em; }
.ld-facts dd { margin: 3px 0 0; color: var(--text); font-size: 14px; font-weight: 600; overflow-wrap: anywhere; white-space: pre-line; }
.ld-facts dd i { display: inline-block; width: 14px; height: 14px; margin-inline-end: 7px; border-radius: 50%; border: 1px solid var(--line-strong); vertical-align: -2px; }
.ld-facts bdi[dir='auto'] { unicode-bidi: plaintext; } /* each line on its own: the Arabic description, then the English one */
.ld-facts .ld-skus { display: flex; flex-wrap: wrap; gap: 6px; }
.ld-sku { display: inline-flex; flex-wrap: wrap; align-items: baseline; gap: 0 7px; max-width: 100%; padding: 4px 11px; border: 1px solid var(--accent-border); border-radius: 14px; background: var(--accent-soft); color: var(--accent-text); font-size: 13px; }
.ld-sku code { font-size: 12.5px; font-weight: 700; }
@media (max-width: 640px) {
  .ld-body { grid-template-columns: 1fr; }
  .ld-image { max-width: 220px; }
  .ld-facts { grid-template-columns: 1fr; }
}
</style>
