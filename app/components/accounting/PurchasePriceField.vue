<script setup lang="ts">
/**
 * The purchase price of one unit, beside a product or one of its SKUs in the Calc result. Enter or leaving the field
 * saves it, and the profit is worked out again; an empty field goes back to the Stock In price. Under it: where the
 * price comes from, or why to check it.
 */
import { computed, ref } from 'vue'
import { AlertTriangle, LoaderCircle, RotateCcw } from '@lucide/vue'
import type { CalcPrice } from '~/composables/useAccountingApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { parsePrice } from '~/utils/accounting'

/** `save` answers with what went wrong, or null once the price is saved and the result has it. */
const props = defineProps<{ name: string; item: CalcPrice & { unit_cost: string | null }; save: (price: string | null) => Promise<string | null> }>()
const { t, intlLocale } = useAppPreferences()
const draft = ref<string | null>(null) // what is being typed; null: the price in use
const busy = ref(false)
const problem = ref('')
let clicked = false // the click that focuses the field selects the price, as Tab and Enter do

const typed = computed(() => props.item.price_source === 'typed')
const clearable = computed(() => typed.value || props.item.price_source === 'mixed') // a price was typed, for some of its units at least
const shown = computed(() => (props.item.unit_cost === null ? '' : Number(props.item.unit_cost).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: false })))
const plain = computed(() => (props.item.unit_cost === null ? '—' : Number(props.item.unit_cost).toLocaleString(intlLocale.value, { minimumFractionDigits: 2, maximumFractionDigits: 2 })))

async function commit(text = draft.value) {
  if (text === null || busy.value) return
  const price = parsePrice(text)
  problem.value = price === undefined ? t('acPriceWrong') : ''
  if (price === undefined) return
  // Nothing new: an empty field where no price was typed, or the typed price again.
  if (price === null ? !clearable.value : typed.value && Number(price) === Number(props.item.unit_cost)) { draft.value = null; return }
  busy.value = true
  problem.value = await props.save(price) ?? ''
  if (!problem.value) draft.value = null
  busy.value = false
}
function cancel() { draft.value = null; problem.value = '' }
function onMouseUp(event: MouseEvent) {
  if (!clicked) return
  clicked = false
  event.preventDefault()
  ;(event.target as HTMLInputElement).select()
}
</script>

<template>
  <span class="pp" :class="{ check: item.price_check, wrong: problem }">
    <span v-if="item.price_source === 'file'" class="pp-plain">{{ plain }}</span>
    <span v-else class="pp-box">
      <input
        :value="draft ?? shown" type="text" inputmode="decimal" dir="ltr" maxlength="16" autocomplete="off" placeholder="0.00"
        :disabled="Boolean(item.price_locked)" :readonly="busy" :aria-label="t('acPriceFor').replace('{name}', name)" :aria-invalid="Boolean(problem)"
        @input="draft = ($event.target as HTMLInputElement).value; problem = ''" @mousedown="clicked = $event.target !== $event.view?.document.activeElement" @mouseup="onMouseUp"
        @focus="($event.target as HTMLInputElement).select()" @change="commit()" @keydown.enter="commit()" @keydown.esc.stop.prevent="cancel"
      >
      <LoaderCircle v-if="busy" class="ac-spin" :size="13" />
      <button v-else-if="clearable && !item.price_locked" type="button" :aria-label="`${t('acPriceClear')}: ${name}`" :title="t('acPriceClear')" @click="commit('')"><RotateCcw :size="13" /></button>
    </span>
    <span v-if="problem" class="pp-tag" role="alert">{{ problem }}</span>
    <span v-else-if="item.price_check && !item.price_locked" class="pp-tag"><AlertTriangle :size="11" />{{ t(`acPriceCheck_${item.price_check}`) }}</span>
    <span v-else class="pp-tag">{{ t(item.price_locked === 'months' ? 'acPriceSeveral' : item.price_locked === 'skus' ? 'acPriceDiffers' : `acPriceSource_${item.price_source}`) }}</span>
  </span>
</template>

<style scoped>
.pp { display: inline-grid; gap: 3px; width: 128px; text-align: start; }
.pp-plain { text-align: end; }
.pp-box { position: relative; display: block; }
.pp-box input { width: 100%; height: 34px; padding: 0 9px; border: 1px solid var(--line-strong); border-radius: var(--radius-sm); background: var(--input-bg); color: var(--text); font: inherit; font-size: 13px; font-weight: 700; font-variant-numeric: tabular-nums; text-align: right; }
.pp-box input:disabled { opacity: .65; cursor: not-allowed; }
.pp-box:has(button, svg) input { padding-left: 30px; }
.pp-box > svg, .pp-box button { position: absolute; top: 50%; left: 5px; translate: 0 -50%; color: var(--muted); }
.pp-box button { display: grid; place-items: center; width: 24px; height: 24px; padding: 0; border: 0; border-radius: 6px; background: transparent; cursor: pointer; }
.pp-box button:hover { background: var(--accent-soft); color: var(--accent-text); }
.pp-tag { display: inline-flex; align-items: flex-start; gap: 4px; color: var(--muted); font-size: 11px; font-weight: 650; line-height: 1.3; white-space: normal; }
.pp-tag svg { flex: none; margin-top: 2px; }
.pp.check .pp-tag { color: var(--warning); }
.pp.wrong .pp-tag { color: var(--danger); }
/* html[data-theme]: the theme styles inputs with !important too. */
html[data-theme] .pp.check input:not(:focus) { border-color: var(--warning) !important; background: color-mix(in srgb, var(--warning-soft) 60%, var(--input-bg)) !important; }
html[data-theme] .pp.wrong input { border-color: var(--danger) !important; background: color-mix(in srgb, var(--danger-soft) 55%, var(--input-bg)) !important; }
</style>
