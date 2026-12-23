<script setup lang="ts">
/**
 * "Features & Attributes" of a product (Add / Edit product), all optional, in two tabs. Features: four short texts, each
 * with the count of its characters while it is written, and "Assembly Required": yes (green), no (black) or nothing said.
 * Attributes: the product's own list (ProductAttributes.vue). `product` is the draft's own object (its rules:
 * utils/features.ts) and `names` the attributes other products have.
 */
import { computed } from 'vue'
import { Check } from '@lucide/vue'
import GroupTabs from './GroupTabs.vue'
import ProductAttributes from './ProductAttributes.vue'
import type { EntityAutocompleteItem } from '~/types/catalog'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { FEATURE_KEYS, FEATURE_TEXTS, MAX_FEATURE_LENGTH, attributesError, isEmptyBox, type AttributeBox, type Features } from '~/utils/features'

const props = defineProps<{
  product: Features & { attributes: AttributeBox[] }; names: EntityAutocompleteItem[]; error: (key: string) => string
}>()
const { t } = useAppPreferences()
const tabs = computed(() => [
  {
    key: 'features' as const, label: t('featFeatures'), invalid: FEATURE_KEYS.some(key => Boolean(props.error(key))),
    count: FEATURE_TEXTS.filter(key => props.product[key].trim()).length + Number(props.product.assembly_required !== null),
  },
  { key: 'attributes' as const, label: t('featAttributes'), invalid: Boolean(props.error('attributes')), count: props.product.attributes.filter(box => !isEmptyBox(box)).length },
])
/** Back to nothing said; the button goes away, so the focus moves to the choices. */
function clearAssembly(event: MouseEvent) {
  (event.currentTarget as HTMLElement).parentElement?.querySelector('input')?.focus()
  props.product.assembly_required = null
}
</script>

<template>
  <div class="features">
    <GroupTabs v-slot="{ tab }" :label="t('featTitle')" :tabs="tabs">
      <div v-if="tab === 'features'" class="feature-grid">
        <div v-for="key in FEATURE_TEXTS" :key="key" class="feature">
          <label :for="key">{{ t(`feat_${key}`) }}</label>
          <span :id="`${key}-count`" :class="['feature-count', { shown: product[key], full: product[key].length >= MAX_FEATURE_LENGTH }]" dir="ltr">{{ product[key].length }}/{{ MAX_FEATURE_LENGTH }}</span>
          <textarea
            :id="key" :value="product[key]" rows="2" :maxlength="MAX_FEATURE_LENGTH" :dir="product[key] ? 'auto' : undefined" :placeholder="t(`featEx_${key}`)"
            :aria-describedby="`${key}-count`" :aria-invalid="!!error(key)" @input="product[key] = ($event.target as HTMLTextAreaElement).value"
          />
          <small v-if="error(key)" class="inv-error" role="alert">{{ error(key) }}</small>
        </div>
        <div class="feature">
          <span id="assembly-label">{{ t('feat_assembly_required') }}</span>
          <div role="radiogroup" aria-labelledby="assembly-label" class="choices">
            <label v-for="choice in [true, false]" :key="String(choice)" :class="['choice', choice ? 'yes' : 'no', { selected: product.assembly_required === choice }]">
              <input v-model="product.assembly_required" type="radio" name="assembly-required" :value="choice">
              <Check v-if="product.assembly_required === choice" :size="14" :stroke-width="3" /><i v-else aria-hidden="true" />
              {{ t(choice ? 'dimYes' : 'dimNo') }}
            </label>
            <button v-if="product.assembly_required !== null" type="button" @click="clearAssembly">{{ t('featClear') }}</button>
          </div>
          <small v-if="error('assembly_required')" class="inv-error" role="alert">{{ error('assembly_required') }}</small>
        </div>
      </div>
      <ProductAttributes v-else :boxes="product.attributes" :names="names" :error="attributesError(product.attributes) ? '' : error('attributes')" />
    </GroupTabs>
  </div>
</template>

<style scoped>
.features { container-type: inline-size; min-width: 0; }
.feature-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; align-items: start; }
.feature { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: baseline; gap: 6px 10px; min-width: 0; color: var(--muted); font-size: 13px; font-weight: 650; }
.feature textarea, .choices, .feature small { grid-column: 1 / -1; }
.feature textarea {
  width: 100%; min-height: 66px; padding: 9px 12px; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--input-bg); color: var(--text);
  font: inherit; font-size: 14px; font-weight: 500; line-height: 1.7; resize: vertical; field-sizing: content;
}
.feature textarea[aria-invalid='true'] { border-color: var(--danger) !important; }
/* The count is there while the text is written, and as long as there is one. */
.feature-count { font-size: 12px; font-variant-numeric: tabular-nums; opacity: 0; transition: opacity var(--dur-fast); }
.feature:focus-within .feature-count, .feature-count.shown { opacity: 1; }
.feature-count.full { color: color-mix(in srgb, var(--warning) 82%, var(--text)); font-weight: 800; }

.choices { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.choice {
  position: relative; display: inline-flex; align-items: center; justify-content: center; gap: 8px; min-width: 84px; height: 40px; padding-inline: 14px; border: 1px solid var(--line-strong); border-radius: 99px;
  background: var(--panel); font-size: 14px; font-weight: 700; cursor: pointer; transition: border-color var(--dur-fast), background var(--dur-fast), color var(--dur-fast);
}
.choice input { position: absolute; opacity: 0; pointer-events: none; }
.choice i { width: 14px; height: 14px; border-radius: 50%; background: var(--choice); box-shadow: 0 0 0 1px var(--line-strong); }
.choice.yes { --choice: var(--success); --on-choice: var(--panel); }
.choice.no { --choice: var(--ink); --on-choice: var(--on-ink); }
.choice.selected { background: var(--choice); }
/* !important: the theme makes every label muted that way. */
html[data-theme] .choices .choice { color: var(--text) !important; }
html[data-theme] .choices .choice.selected { color: var(--on-choice) !important; }
.choice.yes.selected { border-color: var(--success); }
.choice:focus-within { outline: 2px solid var(--accent); outline-offset: 2px; }
.choices button { height: 40px; padding-inline: 10px; border: 0; background: none; color: var(--muted); font: inherit; font-size: 13px; text-decoration: underline; cursor: pointer; }
.choices button:hover { color: var(--text); }
@container (max-width: 560px) { .feature-grid { grid-template-columns: minmax(0, 1fr); } }
</style>
