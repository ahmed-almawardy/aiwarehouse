<script setup lang="ts">
/**
 * Reports & tools (التقارير والأدوات): what to do with the variants ticked on the Products page — Prepare to stock-out,
 * Download barcodes, and Send to website (every ticked variant, with its product). Shows how many are ticked (with ✕ to clear them); with none ticked the menu says to tick some.
 */
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { Barcode, ChevronDown, Globe, LoaderCircle, PackageMinus, Wrench, X } from '@lucide/vue'
import { useAppPreferences } from '~/composables/useAppPreferences'

const props = defineProps<{ count: number; downloading?: boolean; sending?: boolean }>()
const emit = defineEmits<{ prepare: []; barcodes: []; website: []; clear: [] }>()
const { t, intlLocale } = useAppPreferences()
const open = ref(false)
const root = ref<HTMLElement | null>(null)
const countText = () => new Intl.NumberFormat(intlLocale.value).format(props.count)

function choose(action: 'prepare' | 'barcodes' | 'website') {
  open.value = false
  if (!props.count) return
  if (action === 'prepare') emit('prepare')
  else if (action === 'barcodes') emit('barcodes')
  else emit('website')
}
const onPointer = (event: PointerEvent) => { if (open.value && !root.value?.contains(event.target as Node)) open.value = false }
const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape' && open.value) open.value = false }
onMounted(() => { window.addEventListener('pointerdown', onPointer); window.addEventListener('keydown', onKey) })
onBeforeUnmount(() => { window.removeEventListener('pointerdown', onPointer); window.removeEventListener('keydown', onKey) })
</script>

<template>
  <div ref="root" class="tools">
    <span v-if="count" class="tools-selected" role="status">
      {{ t('toolsSelected').replace('{count}', countText()) }}
      <button type="button" :aria-label="t('toolsClear')" :title="t('toolsClear')" @click="emit('clear')"><X :size="13" /></button>
    </span>
    <div class="tools-menu">
      <button type="button" class="tools-button" aria-haspopup="menu" :aria-expanded="open" @click="open = !open">
        <LoaderCircle v-if="downloading || sending" :size="15" class="tools-spin" /><Wrench v-else :size="15" />
        {{ t('toolsMenu') }}
        <span v-if="count" class="tools-count">{{ countText() }}</span>
        <ChevronDown :size="14" :class="['tools-chevron', { open }]" />
      </button>
      <Transition name="tools-pop">
        <div v-if="open" class="tools-list" role="menu">
          <p v-if="!count" class="tools-empty">{{ t('toolsNothing') }}</p>
          <button type="button" role="menuitem" :disabled="!count" @click="choose('prepare')">
            <PackageMinus :size="16" /><span>{{ t('toolsPrepare') }}</span>
          </button>
          <button type="button" role="menuitem" :disabled="!count || downloading" :title="t('toolsBarcodesHint')" @click="choose('barcodes')">
            <Barcode :size="16" /><span>{{ t('toolsBarcodes') }}<small>{{ t('toolsBarcodesHint') }}</small></span>
          </button>
          <button type="button" role="menuitem" :disabled="!count || sending" :title="t('toolsWebsiteHint')" @click="choose('website')">
            <Globe :size="16" /><span>{{ t('toolsWebsite') }}<small>{{ t('toolsWebsiteHint') }}</small></span>
          </button>
        </div>
      </Transition>
    </div>
  </div>
</template>

<style scoped>
.tools { display: inline-flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.tools-menu { position: relative; }
.tools-button {
  display: inline-flex; align-items: center; justify-content: center; gap: 7px; height: 40px; padding: 0 13px;
  border: 1px solid var(--accent-border); border-radius: var(--radius-sm); background: var(--panel-2); color: var(--accent-text);
  font: inherit; font-size: 13px; font-weight: 800; cursor: pointer; white-space: nowrap;
}
.tools-button:hover { background: var(--accent-soft); }
.tools-count { display: inline-grid; place-items: center; min-width: 20px; height: 20px; padding: 0 6px; border-radius: 99px; background: var(--accent); color: var(--accent-contrast); font-size: 11.5px; font-weight: 800; }
.tools-chevron { transition: transform var(--dur-fast); }
.tools-chevron.open { transform: rotate(180deg); }
.tools-spin { animation: tools-spin 1s linear infinite; }
@keyframes tools-spin { to { transform: rotate(360deg); } }
.tools-list {
  position: absolute; top: calc(100% + 6px); inset-inline-end: 0; z-index: 40; display: grid; gap: 2px; width: min(320px, 86vw); padding: 6px;
  border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel); box-shadow: 0 16px 38px rgb(0 0 0 / .18);
}
.tools-list button {
  display: flex; align-items: flex-start; gap: 10px; padding: 9px 10px; border: 0; border-radius: var(--radius-sm); background: none;
  color: var(--text); font: inherit; font-size: 13.5px; font-weight: 700; text-align: start; cursor: pointer;
}
.tools-list button > svg { flex: none; margin-top: 1px; color: var(--accent-text); }
.tools-list button > span { display: grid; gap: 2px; }
.tools-list button small { color: var(--muted); font-size: 12px; font-weight: 550; line-height: 1.45; }
.tools-list button:hover:not(:disabled), .tools-list button:focus-visible { background: var(--panel-2); }
.tools-list button:disabled { opacity: .5; cursor: not-allowed; }
.tools-empty { margin: 0 0 4px; padding: 8px 10px; border-radius: var(--radius-sm); background: var(--accent-soft); color: var(--accent-text); font-size: 12.5px; font-weight: 650; line-height: 1.5; }
.tools-selected {
  display: inline-flex; align-items: center; gap: 6px; height: 34px; padding-inline: 12px 6px; border-radius: 99px;
  background: var(--accent-soft); color: var(--accent-text); font-size: 13px; font-weight: 750; animation: premium-pop var(--dur-base) var(--ease-out);
}
.tools-selected button { display: inline-grid; place-items: center; width: 24px; height: 24px; border: 0; border-radius: 50%; background: var(--panel); color: var(--accent-text); cursor: pointer; }
.tools-pop-enter-active, .tools-pop-leave-active { transition: opacity var(--dur-fast), transform var(--dur-fast); }
.tools-pop-enter-from, .tools-pop-leave-to { opacity: 0; transform: translateY(-4px); }
@media (prefers-reduced-motion: reduce) { .tools-selected { animation: none; } }
</style>
