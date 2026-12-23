<script setup lang="ts">
/**
 * Matching rules (file column = product detail) and Calc settings of an accounting template: which columns hold the
 * quantity, the sales, the fees and credits, the date, the type and the file's own total; where the purchase price
 * comes from; the commission and tax rates. Used when a template is created and in its settings.
 */
import { computed } from 'vue'
import { Plus, Trash2, X } from '@lucide/vue'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { MATCH_ATTRIBUTES, type CalcSettings, type ColumnRole, type MatchRule } from '~/utils/accounting'

const props = defineProps<{ columns: Array<{ key: string; label: string }>; problems?: Record<string, string> }>()
const rules = defineModel<MatchRule[]>('rules', { required: true })
const calc = defineModel<CalcSettings>('calc', { required: true })
const { t } = useAppPreferences()

const problem = (key: string) => (props.problems?.[key] ? t(props.problems[key]!) : '')
function addRule() {
  const used = new Set(rules.value.map(rule => rule.column))
  const column = props.columns.find(item => !used.has(item.key))?.key ?? props.columns[0]?.key ?? ''
  rules.value = [...rules.value, { column, attribute: rules.value.length ? 'product_name' : 'any_sku' }]
}
const removeRule = (index: number) => { rules.value = rules.value.filter((_, position) => position !== index) }
const setRule = (index: number, patch: Partial<MatchRule>) => { rules.value = rules.value.map((rule, position) => (position === index ? { ...rule, ...patch } : rule)) }
const setCalc = (patch: Partial<CalcSettings>) => { calc.value = { ...calc.value, ...patch } }

const label = (key: string) => props.columns.find(column => column.key === key)?.label ?? '—'
const feeChoices = computed(() => {
  const { fees, revenue, quantity, total, cost_source, cost: costColumn } = calc.value
  const used = new Set([...fees, revenue, quantity, total, cost_source === 'file' ? costColumn : null])
  return props.columns.filter(column => !used.has(column.key))
})
function addFee(event: Event) {
  const select = event.target as HTMLSelectElement
  if (select.value) setCalc({ fees: [...calc.value.fees, select.value] })
  select.value = ''
}

type Role = { role: ColumnRole; mode?: 'revenue_mode' | 'cost_mode'; hint?: string }
const money: Role[] = [{ role: 'quantity', hint: 'acQuantityHint' }, { role: 'revenue', mode: 'revenue_mode' }]
const cost: Role[] = [{ role: 'cost', mode: 'cost_mode' }]
const extras: Role[] = [{ role: 'date', hint: 'acDateHint' }, { role: 'type', hint: 'acTypeHint' }, { role: 'total', hint: 'acTotalHint' }]
const rates = [{ rate: 'commission', name: 'acCommission', hint: 'acCommissionHint' }, { rate: 'tax', name: 'acTax', hint: 'acTaxHint' }] as const
const needed = (role: ColumnRole) => role === 'revenue' || role === 'cost'
/** What is typed as a percentage; an empty field is 0, and anything that is no number is reported (draftProblems). */
const setRate = (rate: 'commission' | 'tax', text: string) => setCalc({ [rate]: text.trim() === '' ? 0 : Number(text) })
</script>

<template>
  <section class="ac-card" data-section="matching">
    <div class="ac-card-head">
      <div><h2>{{ t('acMatching') }}</h2><p>{{ t('acMatchingHint') }}</p></div>
      <button type="button" class="ac-btn small" :disabled="!columns.length" @click="addRule"><Plus :size="15" />{{ t('acAddRule') }}</button>
    </div>
    <ol class="ac-rules">
      <li v-for="(rule, index) in rules" :key="index">
        <label class="ac-field" :class="{ invalid: problem(`rule:${index}`) }">
          <span>{{ t('acFileColumn') }}</span>
          <select :value="rule.column" :aria-invalid="Boolean(problem(`rule:${index}`))" @change="setRule(index, { column: ($event.target as HTMLSelectElement).value })">
            <option value="" disabled>{{ t('acChooseColumnOption') }}</option>
            <option v-for="column in columns" :key="column.key" :value="column.key">{{ column.label }}</option>
          </select>
          <small v-if="problem(`rule:${index}`)" class="ac-error">{{ problem(`rule:${index}`) }}</small>
        </label>
        <span class="ac-rules-equals">{{ t('acMatches') }}</span>
        <label class="ac-field">
          <span>{{ t('acProductAttribute') }}</span>
          <select :value="rule.attribute" @change="setRule(index, { attribute: ($event.target as HTMLSelectElement).value as MatchRule['attribute'] })">
            <option v-for="attribute in MATCH_ATTRIBUTES" :key="attribute" :value="attribute">{{ t(`acAttr_${attribute}`) }}</option>
          </select>
        </label>
        <button type="button" class="ac-icon-btn danger" :aria-label="t('acRemoveRule')" :title="t('acRemoveRule')" @click="removeRule(index)"><Trash2 :size="15" /></button>
      </li>
    </ol>
    <p v-if="problem('match_rules')" class="ac-error" data-invalid="true" tabindex="-1">{{ problem('match_rules') }}</p>
  </section>

  <section class="ac-card" data-section="calculation">
    <div class="ac-card-head"><div><h2>{{ t('acCalculation') }}</h2><p>{{ t('acCalcHint') }}</p></div></div>
    <div class="ac-calc-groups">
      <template v-for="(group, index) in [money, null, cost, extras]" :key="index">
        <!-- The fees: any number of columns, each taken off the sales or counted with its own sign. -->
        <div v-if="!group" class="ac-fees" :class="{ invalid: problem('fees') }">
          <span class="ac-fees-title">{{ t('acRole_fees') }}</span>
          <ul>
            <li v-for="key in calc.fees" :key="key"><bdi>{{ label(key) }}</bdi>
              <button type="button" :aria-label="t('acRemoveFee').replace('{name}', label(key))" :title="t('acRemoveFee').replace('{name}', label(key))" @click="setCalc({ fees: calc.fees.filter(fee => fee !== key) })"><X :size="13" /></button>
            </li>
            <li v-if="!calc.fees.length" class="none">{{ t('acNoFees') }}</li>
          </ul>
          <select class="ac-fees-add" :aria-label="t('acAddFee')" :aria-invalid="Boolean(problem('fees'))" :disabled="!feeChoices.length" @change="addFee">
            <option value="">{{ t('acAddFee') }}</option>
            <option v-for="column in feeChoices" :key="column.key" :value="column.key">{{ column.label }}</option>
          </select>
          <template v-if="calc.fees.length">
            <div class="ac-seg" role="group" :aria-label="t('acRole_fees')">
              <button type="button" :aria-pressed="calc.fees_mode === 'signed'" @click="setCalc({ fees_mode: 'signed' })">{{ t('acFeesSigned') }}</button>
              <button type="button" :aria-pressed="calc.fees_mode === 'deduct'" @click="setCalc({ fees_mode: 'deduct' })">{{ t('acFeesDeduct') }}</button>
            </div>
            <small class="ac-hint">{{ t(calc.fees_mode === 'signed' ? 'acFeesSignedHint' : 'acFeesDeductHint') }}</small>
          </template>
          <small v-if="problem('fees')" class="ac-error">{{ problem('fees') }}</small>
        </div>
        <div v-else class="ac-roles">
          <div v-if="group === cost" class="ac-field ac-source">
            <span>{{ t('acCostFrom') }}</span>
            <div class="ac-seg" role="group" :aria-label="t('acCostFrom')">
              <button type="button" :aria-pressed="calc.cost_source === 'stock_in'" @click="setCalc({ cost_source: 'stock_in' })">{{ t('acCostStockIn') }}</button>
              <button type="button" :aria-pressed="calc.cost_source === 'file'" @click="setCalc({ cost_source: 'file' })">{{ t('acCostFile') }}</button>
            </div>
          </div>
          <template v-for="item in group" :key="item.role">
            <label v-if="item.role !== 'cost' || calc.cost_source === 'file'" class="ac-field" :class="{ invalid: problem(item.role) }">
              <span>{{ t(`acRole_${item.role}`) }}{{ needed(item.role) ? ' *' : '' }}</span>
              <div class="ac-role-row">
                <select :value="calc[item.role] ?? ''" :aria-invalid="Boolean(problem(item.role))" @change="setCalc({ [item.role]: ($event.target as HTMLSelectElement).value || null })">
                  <option value="">{{ needed(item.role) ? t('acChooseColumnOption') : t('acNoColumn') }}</option>
                  <option v-for="column in columns" :key="column.key" :value="column.key">{{ column.label }}</option>
                </select>
                <div v-if="item.mode" class="ac-seg" role="group" :aria-label="t(`acRole_${item.role}`)">
                  <button type="button" :aria-pressed="calc[item.mode] === 'unit'" @click="setCalc({ [item.mode]: 'unit' })">{{ t('acPerUnit') }}</button>
                  <button type="button" :aria-pressed="calc[item.mode] === 'total'" @click="setCalc({ [item.mode]: 'total' })">{{ t('acLineTotal') }}</button>
                </div>
              </div>
              <small v-if="problem(item.role)" class="ac-error">{{ problem(item.role) }}</small>
              <small v-else-if="item.hint" class="ac-hint">{{ t(item.hint) }}</small>
            </label>
          </template>
          <template v-if="group === cost">
            <label v-for="item in rates" :key="item.rate" class="ac-field ac-rate" :class="{ invalid: problem(item.rate) }">
              <span>{{ t(item.name) }}</span>
              <input type="number" inputmode="decimal" min="0" max="100" step="any" dir="ltr" :value="calc[item.rate]" :aria-invalid="Boolean(problem(item.rate))" @change="setRate(item.rate, ($event.target as HTMLInputElement).value)">
              <small v-if="problem(item.rate)" class="ac-error">{{ problem(item.rate) }}</small>
              <small v-else class="ac-hint">{{ t(item.hint) }}</small>
            </label>
          </template>
        </div>
      </template>
    </div>
  </section>
</template>

<style>
.ac-rules { display: grid; gap: 10px; margin: 0; padding: 0; list-style: none; }
.ac-rules li { display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr) auto; align-items: end; gap: 10px; padding: 12px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); animation: motion-drop var(--dur-base) var(--ease-out) backwards; }
.ac-rules-equals { align-self: end; min-height: 40px; display: grid; place-items: center; color: var(--accent-text); font-size: 12.5px; font-weight: 800; }
/* The four steps of the calculation, in its order: sales, fees, purchase and rates, then the date, type and total. */
.ac-calc-groups { display: grid; }
.ac-calc-groups > * { padding: 16px 0; border-top: 1px solid var(--line); }
.ac-calc-groups > :first-child { padding-top: 0; border-top: 0; }
.ac-calc-groups > :last-child { padding-bottom: 0; }
.ac-roles { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 14px 18px; }
.ac-source { grid-column: 1 / -1; }
.ac-source .ac-seg { justify-self: start; }
.ac-role-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.ac-role-row select { flex: 1 1 170px; min-width: 0; }
.ac-fees { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 12px; }
.ac-fees-title { width: 100%; color: var(--muted); font-size: 13px; font-weight: 650; }
.ac-fees.invalid .ac-fees-title { color: var(--danger); }
.ac-fees ul { display: contents; }
.ac-fees li { display: inline-flex; align-items: center; gap: 4px; min-height: 34px; margin: 0; padding-inline: 12px 4px; border: 1px solid var(--accent-border); border-radius: 99px; background: var(--accent-soft); color: var(--accent-text); font-size: 13px; font-weight: 700; list-style: none; }
.ac-fees li.none { padding-inline: 0; border: 0; background: none; color: var(--muted); font-weight: 500; }
.ac-fees li button { display: grid; place-items: center; width: 26px; height: 26px; padding: 0; border: 0; border-radius: 50%; background: transparent; color: inherit; cursor: pointer; }
.ac-fees li button:hover { background: var(--danger-soft); color: var(--danger); }
.ac-fees-add { width: auto; max-width: 100%; min-height: 34px; padding: 0 10px; border-radius: 99px; font: inherit; font-size: 13px; font-weight: 650; }
.ac-fees .ac-seg { flex: 0 1 auto; margin-block-start: 4px; }
.ac-fees > small { flex: 1 1 260px; }
.ac-rate input { max-width: 160px; }
@media (max-width: 720px) {
  .ac-rules li { grid-template-columns: minmax(0, 1fr) auto; }
  .ac-rules-equals { display: none; }
}
@media (max-width: 560px) {
  .ac-fees .ac-seg { width: 100%; }
}
</style>
