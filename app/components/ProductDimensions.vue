<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { groups, axes, measurements, unitKey, unitKind, defaultUnits, packagingTypes, isMeasurement,
  type DimensionDraft, type Group, type Measure, type UnitOptions } from '~/utils/dimensions'

const props = defineProps<{ product: DimensionDraft; units: UnitOptions; error: (key: string) => string }>()
const { t } = useAppPreferences()
const tab = ref<Group>('product')
function changeTab(event: KeyboardEvent) {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  tab.value = event.key === 'Home' ? 'product' : event.key === 'End' ? 'packaging'
    : tab.value === 'product' ? 'packaging' : 'product'
  document.getElementById('tab-' + tab.value)?.focus()
}
const labels = { product: 'dimProduct', packaging: 'dimPackaging' }
const search = ref<Partial<Record<Measure, string>>>({})
const keys = computed(() => axes.map(axis => ({ field: `${tab.value}_${axis}` as Measure, axis })))
const invalid = (group: Group) => measurements.some(k => k.startsWith(group) && (props.error(k) || props.error(unitKey(k))))
  || (group === 'packaging' && ['units_per_carton', 'fragile', 'packaging_type'].some(k => props.error(k)))
watch(() => groups.find(invalid), group => { if (group) tab.value = group }, { immediate: true })

const options = computed(() => {
  const items = defaultUnits()
  for (const kind of ['length', 'weight'] as const) {
    const chosen = measurements.filter(k => unitKind(k) === kind).map(k => props.product[unitKey(k)]).filter((s): s is string => !!s)
    items[kind] = [...new Set([...items[kind], ...props.units[kind], ...chosen])]
  }
  return items
})
const digits = (value: string) => value.trim().replace(/[\u0660-\u0669]/g, d => String(d.charCodeAt(0) - 0x660)).replace('٫', '.')
function setValue(k: Measure, value: string) {
  props.product[k] = digits(value)
  if (!props.product[k]) {
    props.product[unitKey(k)] = null
    search.value[k] = ''
  }
}
function proposed(k: Measure) {
  const name = (search.value[k] || '').trim().replace(/\s+/g, ' ')
  if (!name || name.length > 40 || options.value[unitKind(k)].some(s => s.toLowerCase() === name.toLowerCase())) return ''
  return name
}
function incompatible(k: Measure, name: string) {
  return defaultUnits()[unitKind(k) === 'weight' ? 'length' : 'weight'].includes(name.toLowerCase())
}
function setFragile(value: string) {
  props.product.fragile = value === '' ? null : value === 'true'
}
function createUnit(k: Measure, text: string) {
  const name = text.trim().replace(/\s+/g, ' ')
  if (!name || name.length > 40 || incompatible(k, name)) return
  props.product[unitKey(k)] = name
  search.value[k] = ''
}
</script>

<template>
  <div class="dimensions">
    <div role="tablist" class="dim-tabs" :aria-label="t('dimTitle')">
      <button v-for="group in groups" :id="'tab-' + group" :key="group" type="button" role="tab"
        :aria-selected="tab === group" :aria-controls="'dimensions-' + group" :class="{ warning: invalid(group) }"
        :tabindex="tab === group ? 0 : -1" @click="tab = group" @keydown="changeTab">
        {{ t(labels[group]) }}
      </button>
    </div>
    <div :id="'dimensions-' + tab" role="tabpanel" :aria-labelledby="'tab-' + tab" class="dim-grid">
      <div v-for="{field, axis} in keys" :key="field" class="measure">
        <label :for="field">{{ t('dim_' + axis) }}</label>
        <div class="pair">
          <input :id="field" :value="product[field] ?? ''" inputmode="decimal" dir="ltr" autocomplete="off" maxlength="20"
            :aria-invalid="!!error(field)" @input="setValue(field, ($event.target as HTMLInputElement).value)">
          <UInputMenu v-if="isMeasurement(product[field] || '')" :id="unitKey(field)" class="unit"
            :aria-label="t('dim_' + axis) + ' ' + t('dimUnit')" :aria-invalid="!!error(unitKey(field))"
            :items="options[unitKind(field)]" :model-value="product[unitKey(field)] || undefined"
            clear open-on-click :maxlength="40" autocomplete="off" :placeholder="t('dimUnit')"
            v-model:search-term="search[field]"
            :create-item="proposed(field) && !incompatible(field, proposed(field)) ? 'always' : false"
            @create="createUnit(field, $event)" @update:model-value="product[unitKey(field)] = $event || null">
            <template #create-item-label="{ item }">{{ t('invAddOption').replace('{name}', String(item)) }}</template>
            <template #empty>{{ t('dimChooseUnit') }}</template>
          </UInputMenu>
        </div>
        <small v-if="error(field) || error(unitKey(field))">{{ error(field) || error(unitKey(field)) }}</small>
      </div>
      <template v-if="tab === 'packaging'">
        <label>{{ t('dimCarton') }}
          <input :value="product.units_per_carton ?? ''" @input="product.units_per_carton = digits(($event.target as HTMLInputElement).value)" inputmode="numeric" dir="ltr" maxlength="10" :aria-invalid="!!error('units_per_carton')">
          <small v-if="error('units_per_carton')">{{ error('units_per_carton') }}</small>
        </label>
        <label>{{ t('dimType') }}
          <select :value="product.packaging_type || ''" @change="product.packaging_type = packagingTypes.find(type => type === ($event.target as HTMLSelectElement).value) ?? null">
            <option value="">—</option>
            <option v-for="kind in packagingTypes" :key="kind" :value="kind">{{ t('dim_' + kind) }}</option>
          </select>
          <small v-if="error('packaging_type')">{{ error('packaging_type') }}</small>
        </label>
        <label>{{ t('dimFragile') }}
          <select :value="String(product.fragile ?? '')" @change="setFragile(($event.target as HTMLSelectElement).value)">
            <option value="">—</option>
            <option value="true">{{ t('dimYes') }}</option>
            <option value="false">{{ t('dimNo') }}</option>
          </select>
          <small v-if="error('fragile')">{{ error('fragile') }}</small>
        </label>
      </template>
    </div>
  </div>
</template>

<style scoped>
.dimensions{container-type:inline-size;min-width:0}
.dim-tabs,.dim-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.dim-tabs{gap:5px;background:var(--panel-3);padding:5px;border-radius:12px;margin:6px 0 18px}
.dim-tabs button{font:inherit;font-weight:650;font-size:14px;cursor:pointer;min-height:46px;border:1px solid transparent;background:transparent;border-radius:9px;color:var(--muted)}
.dim-tabs [aria-selected=true]{background:var(--panel);border-color:var(--accent-border);color:var(--accent-text)}
.dim-tabs .warning,small{color:var(--danger)}
.dim-grid{align-items:start}
.measure,.dim-grid>label{display:grid;gap:7px;min-width:0;color:var(--muted);font-size:14px;font-weight:600}
.pair{display:flex;align-items:center;gap:8px;min-width:0}
input,select,.unit{min-width:0;flex:1;width:100%;min-height:42px}
.unit{flex:1.3}
input,select{padding:9px 12px;border:1px solid var(--line);border-radius:var(--radius-sm);background:var(--input-bg);color:var(--text);font:inherit;font-weight:500;box-sizing:border-box}
input:focus-visible,select:focus-visible{outline:2px solid var(--accent)}
[aria-invalid=true]{border-color:var(--danger)!important}
@container (max-width:600px){.dim-grid{grid-template-columns:minmax(0,1fr)}.dim-tabs button{font-size:13px}}
</style>
