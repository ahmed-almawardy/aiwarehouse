<script setup lang="ts">
/**
 * Matching rules (file column = product detail) and Calc settings (cost source and which column holds the quantity,
 * price/revenue, cost, fees and date) of an accounting template. Used when a template is created and in its settings.
 */
import { Plus, Trash2 } from '@lucide/vue'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { MATCH_ATTRIBUTES, type CalcSettings, type MatchRule } from '~/utils/accounting'

const props = defineProps<{ columns: Array<{ key: string; label: string }>; problems?: Record<string, string> }>()
const rules = defineModel<MatchRule[]>('rules', { required: true })
const calc = defineModel<CalcSettings>('calc', { required: true })
const { t } = useAppPreferences()

const problem = (key: string) => (props.problems?.[key] ? t(props.problems[key]!) : '')
function addRule() {
  const used = new Set(rules.value.map(rule => rule.column))
  const column = props.columns.find(item => !used.has(item.key))?.key ?? props.columns[0]?.key ?? ''
  rules.value = [...rules.value, { column, attribute: rules.value.length ? 'product_name' : 'merchant_sku' }]
}
const removeRule = (index: number) => { rules.value = rules.value.filter((_, position) => position !== index) }
const setRule = (index: number, patch: Partial<MatchRule>) => { rules.value = rules.value.map((rule, position) => (position === index ? { ...rule, ...patch } : rule)) }
const setCalc = (patch: Partial<CalcSettings>) => { calc.value = { ...calc.value, ...patch } }
const roles = [
  { role: 'quantity', hint: 'acQuantityHint' },
  { role: 'revenue', mode: 'revenue_mode' },
  { role: 'cost', mode: 'cost_mode' },
  { role: 'fees', hint: 'acFeesHint' },
  { role: 'date', hint: 'acDateHint' },
] as const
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
    <div class="ac-field">
      <span>{{ t('acCostFrom') }}</span>
      <div class="ac-seg" role="group" :aria-label="t('acCostFrom')">
        <button type="button" :aria-pressed="calc.cost_source === 'stock_in'" @click="setCalc({ cost_source: 'stock_in' })">{{ t('acCostStockIn') }}</button>
        <button type="button" :aria-pressed="calc.cost_source === 'file'" @click="setCalc({ cost_source: 'file' })">{{ t('acCostFile') }}</button>
      </div>
    </div>
    <div class="ac-roles">
      <template v-for="item in roles" :key="item.role">
        <label v-if="item.role !== 'cost' || calc.cost_source === 'file'" class="ac-field" :class="{ invalid: problem(item.role) }">
          <span>{{ t(`acRole_${item.role}`) }}{{ item.role === 'revenue' || item.role === 'cost' ? ' *' : '' }}</span>
          <div class="ac-role-row">
            <select :value="calc[item.role] ?? ''" :aria-invalid="Boolean(problem(item.role))" @change="setCalc({ [item.role]: ($event.target as HTMLSelectElement).value || null })">
              <option value="">{{ item.role === 'revenue' || item.role === 'cost' ? t('acChooseColumnOption') : t('acNoColumn') }}</option>
              <option v-for="column in columns" :key="column.key" :value="column.key">{{ column.label }}</option>
            </select>
            <div v-if="'mode' in item" class="ac-seg" role="group">
              <button type="button" :aria-pressed="calc[item.mode] === 'unit'" @click="setCalc({ [item.mode]: 'unit' })">{{ t('acPerUnit') }}</button>
              <button type="button" :aria-pressed="calc[item.mode] === 'total'" @click="setCalc({ [item.mode]: 'total' })">{{ t('acLineTotal') }}</button>
            </div>
          </div>
          <small v-if="problem(item.role)" class="ac-error">{{ problem(item.role) }}</small>
          <small v-else-if="'hint' in item" class="ac-hint">{{ t(item.hint) }}</small>
        </label>
      </template>
    </div>
  </section>
</template>

<style>
.ac-rules { display: grid; gap: 10px; margin: 0; padding: 0; list-style: none; }
.ac-rules li { display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr) auto; align-items: end; gap: 10px; padding: 12px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); animation: motion-drop var(--dur-base) var(--ease-out) backwards; }
.ac-rules-equals { align-self: end; min-height: 40px; display: grid; place-items: center; color: var(--accent-text); font-size: 12.5px; font-weight: 800; }
.ac-roles { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 14px 18px; margin-top: 14px; }
.ac-role-row { display: flex; gap: 8px; align-items: center; }
.ac-role-row select { flex: 1; min-width: 0; }
@media (max-width: 720px) {
  .ac-rules li { grid-template-columns: minmax(0, 1fr) auto; }
  .ac-rules-equals { display: none; }
  .ac-role-row { flex-wrap: wrap; }
}
</style>
