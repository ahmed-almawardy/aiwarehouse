<script setup lang="ts">
/**
 * Calc result, laid out like the monthly sheet it replaces: the sum from the sales to the profit, then a row per product
 * (units, sales, purchase, fees, net sales, commission, tax, profit) that opens into its SKUs. The purchase price of a
 * unit is typed in the table and the profit follows at once. Above it: what needs a look (SKUs no product has, prices
 * that are no purchase prices, rows left out). Opens at the end side of the sheet.
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { AlertTriangle, CheckCircle2, ChevronDown, CircleDollarSign, Download, Link2, LoaderCircle, Settings2, X } from '@lucide/vue'
import AnimatedNumber from '../AnimatedNumber.vue'
import PurchasePriceField from './PurchasePriceField.vue'
import type { CalcAmounts, CalcLine, CalcProduct, CalcResult } from '~/composables/useAccountingApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { fillText } from '~/utils/accounting'

const props = defineProps<{
  result: CalcResult | null; loading?: boolean; error?: string; downloading?: boolean
  savePrice: (propIds: string[], price: string | null) => Promise<string | null>
}>()
const emit = defineEmits<{ close: []; download: []; settings: []; problems: []; link: []; month: [month: string | null] }>()
const { t, locale, intlLocale } = useAppPreferences()

/* ---------------------------------------------------------------- numbers */
const twoDecimals = computed(() => new Intl.NumberFormat(intlLocale.value, { minimumFractionDigits: 2, maximumFractionDigits: 2 }))
const amount = (value: number | string) => twoDecimals.value.format(Number(value))
const money = (value: number | string) => new Intl.NumberFormat(intlLocale.value, { style: 'currency', currency: props.result?.currency || 'EGP' }).format(Number(value))
const number = (value: number) => value.toLocaleString(intlLocale.value, { maximumFractionDigits: 2 })
const percent = (value: string | number | null) => (value === null ? '—' : `${Number(value).toLocaleString(intlLocale.value, { maximumFractionDigits: 2 })}%`)
const monthName = (month: string, style: 'short' | 'long' = 'short') => new Intl.DateTimeFormat(intlLocale.value, { month: style, year: 'numeric', timeZone: 'UTC' }).format(new Date(`${month}-01T00:00:00Z`))
const when = computed(() => (props.result ? new Intl.DateTimeFormat(intlLocale.value, { timeStyle: 'short', dateStyle: 'medium' }).format(new Date(props.result.generated_at)) : ''))
const nameOf = (item: { name: string; name_ar: string | null }) => (locale.value === 'ar' && item.name_ar) || item.name
const rated = (label: string, rate: number) => (rate ? `${label} ${percent(rate)}` : label)

/* ---------------------------------------------------------------- the sum, and the table's columns */
type AmountKey = 'units' | 'revenue' | 'unit_cost' | 'cost' | 'fees' | 'net_sales' | 'commission' | 'tax' | 'net_after' | 'profit' | 'profit_rate'
const sum = computed(() => {
  const result = props.result
  if (!result) return []
  return [
    { key: 'revenue', sign: '', label: t('acSales') }, { key: 'fees', sign: '−', label: t('acFees') }, { key: 'net_sales', sign: '=', label: t('acNetSales') },
    ...(result.commission_rate ? [{ key: 'commission', sign: '−', label: rated(t('acCommissionShort'), result.commission_rate) }] : []),
    ...(result.tax_rate ? [{ key: 'tax', sign: '−', label: rated(t('acTaxShort'), result.tax_rate) }] : []),
    { key: 'cost', sign: '−', label: t('acPurchase') }, { key: 'profit', sign: '=', label: t('acProfit') },
  ].map(item => ({ ...item, value: Number(result.totals[item.key as 'revenue']) }))
})
const columns = computed(() => {
  const { commission_rate: commission = 0, tax_rate: tax = 0 } = props.result ?? {}
  const shown: Array<{ key: AmountKey; label: string; hint?: string }> = [
    { key: 'units', label: t('acUnits') }, { key: 'revenue', label: t('acSales') }, { key: 'unit_cost', label: t('acPurchasePrice') },
    { key: 'cost', label: t('acTotalPurchase') }, { key: 'fees', label: t('acFees') }, { key: 'net_sales', label: t('acNetSales') },
    ...(commission ? [{ key: 'commission' as const, label: rated(t('acCommissionShort'), commission) }] : []),
    ...(tax ? [{ key: 'tax' as const, label: rated(t('acTaxShort'), tax) }] : []),
    ...(commission || tax ? [{ key: 'net_after' as const, label: t('acNetAfter') }] : []),
    { key: 'profit', label: t('acProfit') }, { key: 'profit_rate', label: t('acProfitRate'), hint: t('acProfitRateHint') },
  ]
  return shown
})
function cell(item: CalcAmounts, key: AmountKey) {
  if (key === 'units') return number(item.units)
  if (key === 'profit_rate') return percent(item.profit_rate)
  return item[key] === null ? '—' : amount(item[key]!)
}
const lossClass = (item: CalcAmounts, key: AmountKey) => (key === 'profit' ? ['ac-calc-profit', Number(item.profit) < 0 ? 'loss' : 'gain'] : '')

/* ---------------------------------------------------------------- products */
const PAGE = 150
const limit = ref(PAGE)
const open = ref(new Set<string>())
const shownProducts = computed(() => props.result?.products.slice(0, limit.value) ?? [])
function toggle(id: string) {
  const next = new Set(open.value)
  if (!next.delete(id)) next.add(id)
  open.value = next
}
watch(() => props.result?.month, () => { limit.value = PAGE })
const about = (item: CalcProduct) => [item.category, item.lines.length === 1 ? item.variants.join(', ') : ''].filter(Boolean).join(' · ')
const saveFor = (lines: CalcLine[]) => (price: string | null) => props.savePrice([...new Set(lines.flatMap(line => line.prop_ids))], price)

/* ---------------------------------------------------------------- what needs a look */
const unchecked = computed(() => props.result?.products.filter(item => item.price_check).length ?? 0)
const difference = computed(() => Number(props.result?.file_total?.difference ?? 0))
const fees = computed(() => props.result?.fee_columns.filter(item => Number(item.amount)) ?? [])
const reasons = computed(() => {
  const result = props.result
  if (!result) return []
  const excluded = result.excluded
  const numbers = (keys: string[]) => excluded.rows.filter(row => keys.includes(row.reason)).map(row => row.number)
  return [
    { key: 'acReason_invalid_row', count: excluded.invalid_rows, rows: numbers(['invalid_row']) },
    // SKUs that can be linked have their own card, with the way to link them.
    { key: 'acReason_unmatched', count: result.can_link ? 0 : excluded.unmatched_rows, rows: numbers(['unmatched']) },
    { key: 'acReason_no_item', count: excluded.empty_rows, rows: numbers(['no_item']) },
    { key: 'acReason_ambiguous', count: excluded.ambiguous_rows, rows: numbers(['ambiguous']) },
    { key: 'acReason_undated', count: excluded.undated_rows, rows: numbers(['no_date']) },
    { key: 'acReason_other', count: excluded.other_rows, rows: numbers(['bad_quantity', 'bad_revenue', 'missing_cost']) },
  ].filter(item => item.count)
})
const rowList = (rows: number[], count: number) => `${rows.slice(0, 15).map(number).join(locale.value === 'ar' ? '، ' : ', ')}${count > 15 ? '…' : ''}`
const fill = (key: string, values: Record<string, string>) => fillText(t(key), values)

// Focus moves into the panel; Escape closes it wherever the focus is.
const panel = ref<HTMLElement | null>(null)
const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') emit('close') }
onMounted(() => { window.addEventListener('keydown', onKey); panel.value?.focus({ preventScroll: true }) })
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <div class="ac-calc-backdrop" @click.self="emit('close')">
    <aside ref="panel" class="ac-calc" role="dialog" aria-modal="true" aria-labelledby="ac-calc-title" tabindex="-1">
      <header>
        <div>
          <h2 id="ac-calc-title">{{ t('acResult') }}</h2>
          <p v-if="result">{{ fill('acCalculatedAt', { time: when }) }} · {{ t(result.cost_source === 'file' ? 'acCostSourceFile' : 'acCostSourceStockIn') }}</p>
        </div>
        <div class="ac-calc-actions">
          <LoaderCircle v-if="loading && result" class="ac-spin" :size="17" :aria-label="t('acCalculating')" />
          <button v-if="result" type="button" class="ac-icon-btn" :aria-label="t('acSettings')" :title="t('acSettings')" @click="emit('settings')"><Settings2 :size="16" /></button>
          <button v-if="result" type="button" class="ac-btn small cr-download" :disabled="downloading" :aria-label="t('acDownloadCalc')" :title="t('acDownloadCalc')" @click="emit('download')">
            <LoaderCircle v-if="downloading" class="ac-spin" :size="14" /><Download v-else :size="14" /><span>{{ t('acDownloadCalc') }}</span>
          </button>
          <button type="button" class="ac-icon-btn" :aria-label="t('close')" @click="emit('close')"><X :size="16" /></button>
        </div>
        <div v-if="result?.months.length" class="cr-months" role="group" :aria-label="t('acMonth')">
          <button type="button" :aria-pressed="!result.month" @click="emit('month', null)">{{ t('acAllMonths') }}</button>
          <button v-for="item in result.months" :key="item.month" type="button" :aria-pressed="result.month === item.month" :title="fill('acRowsCount', { count: number(item.rows) })" @click="emit('month', item.month)">{{ monthName(item.month) }}</button>
        </div>
      </header>

      <div v-if="loading && !result" class="ac-empty"><LoaderCircle class="ac-spin" :size="24" />{{ t('acCalculating') }}</div>
      <div v-if="error" class="ac-calc-body">
        <p class="ac-alert" role="alert"><AlertTriangle :size="16" />{{ error }}</p>
        <button v-if="!result" type="button" class="ac-btn cr-fix" @click="emit('settings')"><Settings2 :size="15" />{{ t('acSettings') }}</button>
      </div>
      <div v-if="result" :class="['ac-calc-body', { stale: loading }]" :aria-busy="loading">
        <dl class="cr-sum">
          <div v-for="item in sum" :key="item.key" :class="[item.key, { loss: item.key === 'profit' && item.value < 0 }]">
            <dt><i v-if="item.sign" aria-hidden="true">{{ item.sign }}</i>{{ item.label }}</dt>
            <dd><AnimatedNumber :value="item.value" :format="value => money(Math.round(value * 100) / 100)" /></dd>
          </div>
        </dl>
        <div class="cr-notes">
          <p v-if="fees.length" class="cr-fees"><span>{{ t('acFeesByColumn') }}</span>
            <bdi v-for="item in fees" :key="item.name" :class="{ back: Number(item.amount) < 0 }">{{ item.name }} <b dir="ltr">{{ Number(item.amount) < 0 ? '+' : '−' }}{{ amount(Math.abs(Number(item.amount))) }}</b></bdi>
          </p>
          <div v-if="result.file_total && !difference && result.totals.rows_used" class="cr-ok"><CheckCircle2 :size="15" /><span>{{ fill('acTotalMatches', { name: result.file_total.name, amount: money(result.file_total.amount) }) }}</span></div>
          <p v-if="result.charges.length" class="cr-after"><span>{{ fill('acAfterCharges', { charges: money(result.charges_total) }) }}</span> <b :class="{ loss: Number(result.profit_after_charges) < 0 }">{{ money(result.profit_after_charges) }}</b></p>
          <p class="ac-calc-meta">{{ t('acRowsUsed') }}: <b>{{ number(result.totals.rows_used) }}</b> · {{ t('acUnits') }}: <b>{{ number(result.totals.units) }}</b><template v-if="result.totals.margin !== null"> · {{ t('acMargin') }}: <b>{{ percent(result.totals.margin) }}</b></template></p>
        </div>

        <div class="cr-looks">
          <section v-if="result.file_total && difference" class="cr-look warn">
            <AlertTriangle :size="17" />
            <p><strong>{{ t('acTotalDiffersTitle') }}</strong>{{ fill('acTotalDiffers', { name: result.file_total.name, amount: money(result.file_total.amount), difference: money(Math.abs(difference)) }) }}</p>
            <button type="button" class="ac-btn small" @click="emit('settings')">{{ t('acSettings') }}</button>
          </section>
          <section v-if="result.can_link && result.unlinked_total" class="cr-look cr-unlinked warn">
            <Link2 :size="17" />
            <p><strong>{{ fill('acUnlinkedTitle', { count: number(result.unlinked_total) }) }}</strong>{{ fill('acUnlinkedHint', { rows: number(result.unlinked_rows), amount: money(result.unlinked_net) }) }}</p>
            <button type="button" class="ac-btn small primary" @click="emit('link')">{{ t('acLinkSkus') }}</button>
          </section>
          <section v-if="unchecked" class="cr-look cr-unpriced warn">
            <CircleDollarSign :size="17" />
            <p><strong>{{ fill('acCheckPrices', { count: number(unchecked) }) }}</strong>{{ t('acCheckPricesHint') }}</p>
          </section>
          <section v-if="reasons.length" class="cr-look ac-calc-left">
            <AlertTriangle :size="17" />
            <div>
              <strong>{{ t('acLeftOut') }}</strong>
              <ul>
                <li v-for="item in reasons" :key="item.key">
                  <span><b>{{ number(item.count) }}</b> {{ fill(item.key, { name: result.item_column }) }}</span>
                  <small v-if="item.rows.length">{{ fill('acRowsLeftOut', { rows: rowList(item.rows, item.count) }) }}</small>
                  <button v-if="item.key === 'acReason_invalid_row'" type="button" class="ac-btn small" @click="emit('problems')">{{ t('acOnlyProblems') }}</button>
                  <button v-else-if="['acReason_unmatched', 'acReason_ambiguous'].includes(item.key)" type="button" class="ac-btn small" @click="emit('settings')">{{ t('acMatching') }}</button>
                </li>
              </ul>
            </div>
          </section>
        </div>

        <p v-if="!result.products.length" class="ac-empty">{{ t(result.can_link && result.unlinked_total ? 'acLinkFirst' : result.month ? 'acNoRowsMonth' : 'acNoResultProducts') }}</p>
        <!-- A form, so Enter in a price goes to the next one (plugins/enter-to-next-field). -->
        <form v-else class="cr-table" novalidate @submit.prevent>
          <table>
            <caption>{{ fill('acAmountsIn', { currency: result.currency }) }} <template v-if="result.cost_source === 'stock_in'">{{ result.month ? fill('acPriceFromMonth', { month: monthName(result.month, 'long') }) : t('acPriceAlways') }}</template></caption>
            <thead><tr><th scope="col" class="cr-name">{{ t('acProduct') }}</th><th v-for="column in columns" :key="column.key" scope="col" :title="column.hint">{{ column.label }}</th></tr></thead>
            <tbody v-for="item in shownProducts" :key="item.product_id" :class="{ open: open.has(item.product_id) }">
              <tr class="ac-calc-row">
                <th scope="row" class="cr-name">
                  <div>
                    <button v-if="item.lines.length > 1" type="button" class="cr-open" :aria-expanded="open.has(item.product_id)" :aria-label="fill('acShowVariants', { name: nameOf(item) })" :title="fill('acShowVariants', { name: nameOf(item) })" @click="toggle(item.product_id)"><ChevronDown :size="15" /></button>
                    <span>
                      <strong><bdi>{{ nameOf(item) }}</bdi></strong>
                      <small v-if="about(item)"><bdi>{{ about(item) }}</bdi></small>
                      <small v-if="item.skus.length" class="cr-skus"><bdi dir="ltr">{{ item.skus.join(', ') }}</bdi></small>
                      <span v-if="item.estimated_units && !item.price_check" class="cr-estimate"><AlertTriangle :size="11" />{{ fill('acEstimated', { count: number(item.estimated_units) }) }}</span>
                    </span>
                  </div>
                </th>
                <td v-for="column in columns" :key="column.key" :class="lossClass(item, column.key)" :data-label="column.label">
                  <PurchasePriceField v-if="column.key === 'unit_cost'" :name="nameOf(item)" :item="item" :save="saveFor(item.lines)" />
                  <bdi v-else>{{ cell(item, column.key) }}</bdi>
                </td>
              </tr>
              <template v-if="open.has(item.product_id)">
                <tr v-for="line in item.lines" :key="line.prop_ids.join()" class="ac-calc-line">
                  <th scope="row" class="cr-name"><div><span><strong><bdi>{{ line.variant || nameOf(item) }}</bdi></strong><small v-if="line.skus.length" class="cr-skus"><bdi dir="ltr">{{ line.skus.join(', ') }}</bdi></small></span></div></th>
                  <td v-for="column in columns" :key="column.key" :class="lossClass(line, column.key)" :data-label="column.label">
                    <PurchasePriceField v-if="column.key === 'unit_cost'" :name="`${nameOf(item)} ${line.variant}`" :item="line" :save="saveFor([line])" />
                    <bdi v-else>{{ cell(line, column.key) }}</bdi>
                  </td>
                </tr>
              </template>
            </tbody>
            <tfoot v-if="result.products.length > 1">
              <tr>
                <th scope="row" class="cr-name">{{ t('acTotalRow') }}</th>
                <td v-for="column in columns" :key="column.key" :class="lossClass(result.totals, column.key)" :data-label="column.label"><bdi>{{ column.key === 'unit_cost' ? '' : cell(result.totals, column.key) }}</bdi></td>
              </tr>
            </tfoot>
          </table>
        </form>
        <button v-if="result.products.length > limit" type="button" class="ac-btn small cr-more" @click="limit += PAGE">{{ fill('acShowMore', { count: number(result.products.length - limit) }) }}</button>

        <section v-if="result.charges.length" class="cr-charges">
          <h3>{{ t('acChargesTitle') }}</h3>
          <ul>
            <li v-for="item in result.charges" :key="item.label"><bdi>{{ item.label || t('acNoDescription') }}</bdi><small>× {{ number(item.rows) }}</small><b dir="ltr">{{ Number(item.amount) < 0 ? '+' : '−' }}{{ amount(Math.abs(Number(item.amount))) }}</b></li>
            <li class="total" :class="{ loss: Number(result.profit_after_charges) < 0 }"><span>{{ t('acProfitAfterCharges') }}</span><b>{{ money(result.profit_after_charges) }}</b></li>
          </ul>
        </section>
        <p v-if="result.transfers.rows" class="ac-calc-meta">{{ fill('acTransfers', { amount: money(Math.abs(Number(result.transfers.amount))), count: number(result.transfers.rows) }) }}</p>
      </div>
    </aside>
  </div>
</template>

<style>
.ac-calc-backdrop { position: fixed; inset: 0; z-index: 75; display: flex; justify-content: flex-end; background: rgb(0 0 0 / .38); animation: motion-fade var(--dur-base) var(--ease-out) both; }
.ac-calc { outline: none; width: min(1480px, 100%); height: 100%; overflow: auto; border-inline-start: 1px solid var(--line); background: var(--panel); box-shadow: -24px 0 60px rgb(0 0 0 / .25); animation: ac-slide .34s var(--ease-out) both; }
@keyframes ac-slide { from { opacity: 0; transform: translateX(32px); } to { opacity: 1; transform: none; } }
html[dir='rtl'] .ac-calc { animation-name: ac-slide-rtl; }
@keyframes ac-slide-rtl { from { opacity: 0; transform: translateX(-32px); } to { opacity: 1; transform: none; } }
.ac-calc header { position: sticky; top: 0; z-index: 3; display: flex; flex-wrap: wrap; align-items: flex-start; justify-content: space-between; gap: 10px 12px; padding: 16px 22px 12px; border-bottom: 1px solid var(--line); background: var(--panel); }
.ac-calc header > div:first-child { flex: 1 1 0; min-width: 0; }
.ac-calc header h2 { margin: 0; font-size: 18px; font-weight: 800; }
.ac-calc header p { margin: 4px 0 0; color: var(--muted); font-size: 12.5px; }
.ac-calc-actions { display: flex; gap: 8px; align-items: center; }
.ac-calc-actions .ac-icon-btn { width: 32px; height: 32px; }
/* The months, like the tabs of a workbook. */
.cr-months { display: flex; gap: 6px; width: 100%; padding-bottom: 2px; overflow-x: auto; scrollbar-width: thin; }
.cr-months button { flex: none; min-height: 32px; padding: 0 14px; border: 1px solid var(--line); border-radius: 99px; background: var(--panel-2); color: var(--muted); font: inherit; font-size: 13px; font-weight: 700; cursor: pointer; }
.cr-months button:hover { border-color: var(--accent-border); color: var(--accent-text); }
.cr-months button[aria-pressed='true'] { border-color: var(--accent); background: var(--accent); color: var(--accent-contrast, #111); }
.ac-calc-body { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; padding: 18px 22px 28px; transition: opacity var(--dur-fast) var(--ease-out); }
.ac-calc-body.stale { opacity: .6; }
.cr-fix { justify-self: start; }

/* Sales − fees = net sales − … = profit, read along the line (down the page on a phone). */
.cr-sum { display: flex; margin: 0; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); overflow: hidden; }
.cr-sum > div { flex: 1 1 0; display: grid; align-content: center; gap: 3px; min-width: 0; padding: 14px 16px; }
.cr-sum > div + div { border-inline-start: 1px solid var(--line); }
.cr-sum dt { display: flex; align-items: center; gap: 7px; color: var(--muted); font-size: 12.5px; font-weight: 700; }
.cr-sum dt i { display: grid; place-items: center; width: 18px; height: 18px; flex: none; border-radius: 50%; background: var(--panel); color: var(--text); font-size: 13px; font-style: normal; font-weight: 800; line-height: 1; }
.cr-sum dd { margin: 0; font-size: 17px; font-weight: 800; font-variant-numeric: tabular-nums; white-space: nowrap; }
.cr-sum .net_sales { background: var(--panel); }
.cr-sum .profit { flex-grow: 1.25; background: var(--success-soft, var(--panel)); }
.cr-sum .profit dd { color: var(--success, #1e8e3e); font-size: 20px; }
.cr-sum .profit.loss { background: var(--danger-soft); }
.cr-sum .profit.loss dd { color: var(--danger); }
.cr-notes { display: grid; gap: 8px; }
.cr-notes > * { margin: 0; font-size: 13px; }
.cr-fees { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 16px; color: var(--muted); }
.cr-fees span { font-weight: 700; }
.cr-fees b { color: var(--text); font-variant-numeric: tabular-nums; }
.cr-fees .back b { color: var(--success, #1e8e3e); }
.cr-after b { color: var(--text); font-size: 14px; font-variant-numeric: tabular-nums; }
.cr-after b.loss { color: var(--danger); }
.cr-ok { display: flex; align-items: flex-start; gap: 7px; color: var(--success, #1e8e3e); font-weight: 650; }
.cr-ok svg { flex: none; margin-top: 2px; }
.ac-calc-meta { margin: 0; color: var(--muted); font-size: 13px; }

.cr-looks { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(420px, 100%), 1fr)); gap: 10px; }
.cr-looks:empty { display: none; }
.cr-look { display: flex; align-items: flex-start; gap: 10px; padding: 12px 14px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); font-size: 13px; line-height: 1.5; }
.cr-look.warn { border-color: color-mix(in srgb, var(--warning) 45%, var(--line)); background: color-mix(in srgb, var(--warning-soft) 70%, var(--panel)); }
.cr-look > svg { flex: none; margin-top: 2px; color: var(--warning); }
.cr-look p { flex: 1; min-width: 0; margin: 0; color: var(--text); }
.cr-look strong { display: block; font-weight: 800; }
.cr-look > .ac-btn { flex: none; align-self: center; }
.ac-calc-left > div { flex: 1; min-width: 0; }
.ac-calc-left ul { display: grid; gap: 6px; margin: 4px 0 0; padding: 0; list-style: none; }
.ac-calc-left li { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; }
.ac-calc-left small { color: var(--muted); font-variant-numeric: tabular-nums; }

/* The table: the product stays in view while the amounts scroll beside it. */
.cr-table { margin: 0; border: 1px solid var(--line); border-radius: var(--radius-md); overflow-x: auto; }
.cr-table table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 13px; font-variant-numeric: tabular-nums; }
.cr-table caption { padding: 10px 14px; border-bottom: 1px solid var(--line); color: var(--muted); font-size: 12.5px; text-align: start; }
.cr-table th, .cr-table td { padding: 10px 12px; border-bottom: 1px solid var(--line); background: var(--panel); text-align: end; vertical-align: top; white-space: nowrap; }
.cr-table td { padding-top: 14px; }
.cr-table td > bdi { color: var(--text); font-weight: 600; }
.cr-table td:has(.pp) { padding-top: 8px; }
.cr-table thead th { background: var(--panel-2); color: var(--muted); font-size: 12px; font-weight: 800; line-height: 1.35; white-space: normal; vertical-align: bottom; }
.cr-table .cr-name { position: sticky; inset-inline-start: 0; z-index: 1; min-width: 250px; max-width: 340px; border-inline-end: 1px solid var(--line); font-weight: 400; text-align: start; white-space: normal; }
.cr-table thead .cr-name { font-weight: 800; }
.cr-name > div { display: flex; align-items: flex-start; gap: 8px; }
.cr-name > div > span { display: grid; gap: 2px; min-width: 0; }
.cr-name strong { font-weight: 750; line-height: 1.4; overflow-wrap: anywhere; }
.cr-name small { color: var(--muted); font-size: 11.5px; line-height: 1.45; }
.cr-skus bdi { overflow-wrap: anywhere; }
.cr-estimate { display: inline-flex; align-items: flex-start; gap: 4px; color: var(--warning); font-size: 11.5px; line-height: 1.45; }
.cr-estimate svg { flex: none; margin-top: 3px; }
.cr-open { display: grid; place-items: center; width: 26px; height: 26px; flex: none; margin: -3px 0; padding: 0; border: 1px solid var(--line); border-radius: 7px; background: var(--panel-2); color: var(--muted); cursor: pointer; }
.cr-open:hover { border-color: var(--accent-border); color: var(--accent-text); }
.cr-open svg { transition: transform var(--dur-fast) var(--ease-out); }
.cr-open[aria-expanded='true'] svg { transform: rotate(180deg); }
.ac-calc-line :is(th, td) { background: var(--panel-2); }
.ac-calc-line .cr-name > div { padding-inline-start: 34px; }
.cr-table .ac-calc-profit > bdi { font-weight: 800; }
.cr-table .ac-calc-profit.gain > bdi { color: var(--success, #1e8e3e); }
.cr-table .ac-calc-profit.loss > bdi { color: var(--danger); }
.cr-table tfoot :is(th, td) { padding-top: 12px; border-bottom: 0; background: var(--panel-2); }
.cr-table tfoot :is(.cr-name, td > bdi) { font-weight: 800; }
.cr-table table:not(:has(tfoot)) tbody:last-of-type tr:last-child > * { border-bottom: 0; }
.cr-more { justify-self: center; }

.cr-charges { justify-self: start; width: min(560px, 100%); padding: 14px 16px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); font-size: 13px; }
.cr-charges h3 { margin: 0 0 8px; font-size: 14px; }
.cr-charges ul { display: grid; gap: 7px; margin: 0; padding: 0; list-style: none; }
.cr-charges li { display: flex; align-items: baseline; gap: 8px; }
.cr-charges li small { color: var(--muted); }
.cr-charges li b { margin-inline-start: auto; font-variant-numeric: tabular-nums; }
.cr-charges .total { margin-top: 3px; padding-top: 9px; border-top: 1px solid var(--line); font-weight: 800; }
.cr-charges .total.loss b { color: var(--danger); }

@media (max-width: 900px) {
  .ac-calc header, .ac-calc-body { padding-inline: 14px; }
  .cr-sum { display: grid; }
  .cr-sum > div { grid-template-columns: minmax(0, 1fr) auto; align-items: center; padding: 10px 14px; }
  .cr-sum > div + div { border-inline-start: 0; border-top: 1px solid var(--line); }
  .cr-sum > div:first-child dt { padding-inline-start: 25px; }
}
/* Laptops: tighter, so the profit is on the screen with amounts in the hundreds of thousands too. */
@media (max-width: 1440px) {
  .cr-table :is(th, td) { padding-inline: 8px; }
  .cr-table .cr-name { min-width: 215px; max-width: 280px; }
}
/* No room for every column: a card per product, its amounts side by side with their names, as many as fit. */
@media (max-width: 1240px) {
  .cr-table { overflow: visible; }
  .cr-table :is(table, caption, tbody, tfoot) { display: block; }
  .cr-table thead { display: none; }
  .cr-table tr { display: grid; grid-template-columns: repeat(auto-fill, minmax(128px, 1fr)); gap: 12px 14px; padding: 14px; border-bottom: 1px solid var(--line); }
  .cr-table :is(th, td), .cr-table td:has(.pp), .cr-table tfoot :is(th, td) { padding: 0; border: 0; background: none; text-align: start; }
  .cr-table .cr-name { position: static; grid-column: 1 / -1; min-width: 0; max-width: none; border: 0; }
  .cr-table td { display: grid; align-content: start; justify-items: start; gap: 4px; }
  .cr-table td::before { content: attr(data-label); color: var(--muted); font-size: 11.5px; font-weight: 650; white-space: normal; }
  .cr-table tfoot td:has(bdi:empty) { display: none; }
  .ac-calc-line, .cr-table tfoot tr { background: var(--panel-2); }
  .cr-table tfoot tr { border-bottom: 0; }
}
@media (max-width: 760px) {
  .cr-look { flex-wrap: wrap; }
  .cr-look > .ac-btn { margin-inline-start: 27px; }
  .cr-look > :is(p, div) { flex: 1 1 calc(100% - 27px); }
  .ac-calc-line .cr-name > div { padding-inline-start: 0; }
}
@media (max-width: 560px) {
  .cr-download { width: 32px; padding: 0; }
  .cr-download span { display: none; }
}
</style>
