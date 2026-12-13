<script setup lang="ts">
/** Calc result: totals, profit or loss per product, and the rows left out (with why). Opens at the end side of the sheet. */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { AlertTriangle, Download, LoaderCircle, Settings2, TrendingDown, TrendingUp, X } from '@lucide/vue'
import AnimatedNumber from '../AnimatedNumber.vue'
import type { CalcResult } from '~/composables/useAccountingApi'
import { useAppPreferences } from '~/composables/useAppPreferences'

const props = defineProps<{ result: CalcResult | null; loading?: boolean; error?: string; downloading?: boolean }>()
const emit = defineEmits<{ close: []; download: []; settings: []; problems: [] }>()
const { t, intlLocale } = useAppPreferences()

const money = (value: number | string, currency = props.result?.currency || 'EGP') =>
  new Intl.NumberFormat(intlLocale.value, { style: 'currency', currency, maximumFractionDigits: 2 }).format(Number(value))
const number = (value: number) => value.toLocaleString(intlLocale.value, { maximumFractionDigits: 2 })
const percent = (value: string | null) => (value === null ? '—' : `${Number(value).toLocaleString(intlLocale.value, { maximumFractionDigits: 1 })}%`)
const profit = computed(() => Number(props.result?.totals.profit ?? 0))
const when = computed(() => (props.result ? new Intl.DateTimeFormat(intlLocale.value, { timeStyle: 'short', dateStyle: 'medium' }).format(new Date(props.result.generated_at)) : ''))
const reasons = computed(() => {
  const excluded = props.result?.excluded
  if (!excluded) return []
  const numbers = (keys: string[]) => excluded.rows.filter(row => keys.includes(row.reason)).map(row => row.number)
  return [
    { key: 'acReason_invalid_row', count: excluded.invalid_rows, rows: numbers(['invalid_row']) },
    { key: 'acReason_unmatched', count: excluded.unmatched_rows, rows: numbers(['unmatched']) },
    { key: 'acReason_ambiguous', count: excluded.ambiguous_rows, rows: numbers(['ambiguous']) },
    { key: 'acReason_other', count: excluded.other_rows, rows: numbers(['bad_quantity', 'bad_revenue', 'missing_cost']) },
  ].filter(item => item.count)
})
// Focus moves into the panel; Escape closes it wherever the focus is.
const panel = ref<HTMLElement | null>(null)
const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') emit('close') }
onMounted(() => { window.addEventListener('keydown', onKey); panel.value?.focus({ preventScroll: true }) })
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
const rowList = (rows: number[], count: number) => `${rows.slice(0, 15).map(number).join('، ')}${count > 15 ? '…' : ''}`
</script>

<template>
  <div class="ac-calc-backdrop" @click.self="emit('close')">
    <aside ref="panel" class="ac-calc" role="dialog" aria-modal="true" aria-labelledby="ac-calc-title" tabindex="-1">
      <header>
        <div>
          <h2 id="ac-calc-title">{{ t('acResult') }}</h2>
          <p v-if="result">{{ t('acCalculatedAt').replace('{time}', when) }} · {{ result.cost_source === 'file' ? t('acCostSourceFile') : t('acCostSourceStockIn') }}</p>
        </div>
        <div class="ac-calc-actions">
          <button v-if="result" type="button" class="ac-btn small" :disabled="downloading" @click="emit('download')">
            <LoaderCircle v-if="downloading" class="ac-spin" :size="14" /><Download v-else :size="14" />{{ t('acDownloadCalc') }}
          </button>
          <button type="button" class="ac-icon-btn" :aria-label="t('close')" @click="emit('close')"><X :size="16" /></button>
        </div>
      </header>

      <div v-if="loading" class="ac-empty"><LoaderCircle class="ac-spin" :size="24" />{{ t('acCalculating') }}</div>
      <div v-else-if="error" class="ac-calc-body">
        <p class="ac-alert" role="alert"><AlertTriangle :size="16" />{{ error }}</p>
        <button type="button" class="ac-btn" @click="emit('settings')"><Settings2 :size="15" />{{ t('acSettings') }}</button>
      </div>
      <div v-else-if="result" class="ac-calc-body">
        <section class="ac-kpis">
          <article><small>{{ t('acRevenue') }}</small><strong><AnimatedNumber :value="Number(result.totals.revenue)" :format="value => money(Math.round(value * 100) / 100)" /></strong></article>
          <article><small>{{ t('acCost') }}</small><strong><AnimatedNumber :value="Number(result.totals.cost)" :format="value => money(Math.round(value * 100) / 100)" /></strong></article>
          <article><small>{{ t('acFees') }}</small><strong><AnimatedNumber :value="Number(result.totals.fees)" :format="value => money(Math.round(value * 100) / 100)" /></strong></article>
          <article :class="['ac-kpi-profit', profit < 0 ? 'loss' : 'gain']">
            <small><TrendingDown v-if="profit < 0" :size="14" /><TrendingUp v-else :size="14" />{{ t('acProfit') }}</small>
            <strong><AnimatedNumber :value="profit" :format="value => money(Math.round(value * 100) / 100)" /></strong>
            <span>{{ t('acMargin') }} {{ percent(result.totals.margin) }}</span>
          </article>
        </section>
        <p class="ac-calc-meta">{{ t('acRowsUsed') }}: <b>{{ number(result.totals.rows_used) }}</b> · {{ t('acUnits') }}: <b>{{ number(result.totals.units) }}</b></p>
        <p v-if="result.totals.estimated_units" class="ac-calc-warn"><AlertTriangle :size="15" />{{ t('acEstimated').replace('{count}', number(result.totals.estimated_units)) }}</p>

        <section v-if="reasons.length" class="ac-calc-left">
          <h3>{{ t('acLeftOut') }} ({{ number(result.excluded.total) }})</h3>
          <ul>
            <li v-for="item in reasons" :key="item.key">
              <b>{{ number(item.count) }}</b> {{ t(item.key) }}
              <small v-if="item.rows.length">{{ t('acRowsLeftOut').replace('{rows}', rowList(item.rows, item.count)) }}</small>
              <button v-if="item.key === 'acReason_invalid_row'" type="button" class="ac-btn small ghost" @click="emit('problems')">{{ t('acOnlyProblems') }}</button>
              <button v-else-if="item.key !== 'acReason_other'" type="button" class="ac-btn small ghost" @click="emit('settings')">{{ t('acMatching') }}</button>
            </li>
          </ul>
        </section>

        <p v-if="!result.products.length" class="ac-empty">{{ t('acNoResultProducts') }}</p>
        <div v-else class="ac-calc-table" role="table" :aria-label="t('acResult')">
          <div class="ac-calc-row head" role="row">
            <span role="columnheader">{{ t('acProduct') }}</span><span role="columnheader">{{ t('acUnits') }}</span><span role="columnheader">{{ t('acRevenue') }}</span>
            <span role="columnheader">{{ t('acCost') }}</span><span role="columnheader">{{ t('acFees') }}</span><span role="columnheader">{{ t('acProfit') }}</span><span role="columnheader">{{ t('acMargin') }}</span>
          </div>
          <div v-for="item in result.products" :key="item.product_id" class="ac-calc-row" role="row">
            <span role="cell" class="ac-calc-product">
              <strong dir="auto">{{ item.name }}</strong>
              <small><bdi>{{ item.brand || '' }}</bdi><template v-if="item.variants.length"> · {{ item.variants.join('، ') }}</template></small>
              <small v-if="item.estimated_units" class="ac-calc-est"><AlertTriangle :size="11" />{{ t('acEstimated').replace('{count}', number(item.estimated_units)) }}</small>
            </span>
            <span role="cell">{{ number(item.units) }}</span>
            <span role="cell">{{ money(item.revenue) }}</span>
            <span role="cell">{{ money(item.cost) }}</span>
            <span role="cell">{{ money(item.fees) }}</span>
            <span role="cell" :class="['ac-calc-profit', Number(item.profit) < 0 ? 'loss' : 'gain']">{{ money(item.profit) }}</span>
            <span role="cell">{{ percent(item.margin) }}</span>
          </div>
        </div>
      </div>
    </aside>
  </div>
</template>

<style>
.ac-calc-backdrop { position: fixed; inset: 0; z-index: 75; display: flex; justify-content: flex-end; background: rgb(0 0 0 / .38); animation: motion-fade var(--dur-base) var(--ease-out) both; }
.ac-calc { outline: none; width: min(880px, 100%); height: 100%; overflow: auto; border-inline-start: 1px solid var(--line); background: var(--panel); box-shadow: -24px 0 60px rgb(0 0 0 / .25); animation: ac-slide .34s var(--ease-out) both; }
@keyframes ac-slide { from { opacity: 0; transform: translateX(32px); } to { opacity: 1; transform: none; } }
html[dir='rtl'] .ac-calc { animation-name: ac-slide-rtl; }
@keyframes ac-slide-rtl { from { opacity: 0; transform: translateX(-32px); } to { opacity: 1; transform: none; } }
.ac-calc header { position: sticky; top: 0; z-index: 2; display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; padding: 18px 22px 14px; border-bottom: 1px solid var(--line); background: var(--panel); }
.ac-calc header h2 { margin: 0; font-size: 18px; font-weight: 800; }
.ac-calc header p { margin: 4px 0 0; color: var(--muted); font-size: 12.5px; }
.ac-calc-actions { display: flex; gap: 8px; align-items: center; }
.ac-calc-body { display: grid; gap: 14px; padding: 18px 22px 28px; }
.ac-kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }
.ac-kpis article { display: grid; gap: 4px; padding: 14px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); animation: premium-pop var(--dur-slow) var(--ease-out) backwards; }
.ac-kpis article:nth-child(2) { animation-delay: 60ms; }
.ac-kpis article:nth-child(3) { animation-delay: 120ms; }
.ac-kpis article:nth-child(4) { animation-delay: 180ms; }
.ac-kpis small { display: inline-flex; align-items: center; gap: 5px; color: var(--muted); font-size: 12px; font-weight: 700; }
.ac-kpis strong { font-size: 18px; font-weight: 800; font-variant-numeric: tabular-nums; }
.ac-kpi-profit.gain { border-color: color-mix(in srgb, var(--success, #1e8e3e) 45%, var(--line)); }
.ac-kpi-profit.gain strong, .ac-calc-profit.gain { color: var(--success, #1e8e3e); }
.ac-kpi-profit.loss { border-color: var(--danger); background: var(--danger-soft); }
.ac-kpi-profit.loss strong, .ac-calc-profit.loss { color: var(--danger); }
.ac-kpi-profit span { color: var(--muted); font-size: 12px; font-weight: 650; }
.ac-calc-meta { margin: 0; color: var(--muted); font-size: 13px; }
.ac-calc-warn { display: flex; align-items: center; gap: 7px; margin: 0; padding: 9px 12px; border-radius: var(--radius-sm); background: var(--warning-soft); color: var(--warning); font-size: 13px; font-weight: 650; }
.ac-calc-left { padding: 12px 14px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); }
.ac-calc-left h3 { margin: 0 0 8px; font-size: 14px; }
.ac-calc-left ul { display: grid; gap: 6px; margin: 0; padding: 0; list-style: none; font-size: 13px; }
.ac-calc-left li { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; }
.ac-calc-left small { color: var(--muted); font-variant-numeric: tabular-nums; }
.ac-calc-table { display: grid; border: 1px solid var(--line); border-radius: var(--radius-md); overflow: hidden; }
.ac-calc-row { display: grid; grid-template-columns: minmax(180px, 2fr) repeat(6, minmax(80px, 1fr)); align-items: center; gap: 8px; padding: 10px 12px; border-bottom: 1px solid var(--line); font-size: 13px; font-variant-numeric: tabular-nums; animation: motion-drop var(--dur-base) var(--ease-out) backwards; }
.ac-calc-row:last-child { border-bottom: 0; }
.ac-calc-row.head { background: var(--panel-2); color: var(--muted); font-size: 11.5px; font-weight: 800; }
.ac-calc-row > span:not(.ac-calc-product) { text-align: end; }
.ac-calc-product { display: grid; gap: 2px; min-width: 0; }
.ac-calc-product small { color: var(--muted); font-size: 11.5px; }
.ac-calc-est { display: inline-flex; align-items: center; gap: 4px; color: var(--warning) !important; }
.ac-calc-profit { font-weight: 800; }
@media (max-width: 760px) {
  .ac-kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .ac-calc-table { overflow-x: auto; }
  .ac-calc-row { min-width: 720px; }
}
</style>
