<script setup lang="ts" generic="T extends Record<string, any>">
// Presentational wrapper around nuxt-charts' BarChart: themed series colours, a custom hover
// tooltip, and a `pick` event for the row under the pointer. It owns no business logic.
import { computed } from 'vue'
import { Orientation } from 'nuxt-charts/enums'
import { useAppPreferences } from '../composables/useAppPreferences'

type Series = { key: string, label: string, color: string }
const props = withDefaults(defineProps<{
  rows: T[]
  index: string
  series: Series[]
  title: (row: T) => string
  horizontal?: boolean
  height?: number
  tickLabel?: (row: T) => string
  formatValue?: (value: number) => string
  isActive?: (row: T) => boolean
  ariaLabel?: string
  categoryAxisWidth?: number | 'auto'
}>(), { horizontal: false, height: 280, formatValue: (v: number) => String(v), categoryAxisWidth: 'auto' })
const emit = defineEmits<{ pick: [row: T] }>()
const { direction } = useAppPreferences()
// Ranking (horizontal) charts read from the start edge, so in Arabic they are mirrored:
// labels on the right, bars growing to the left. Time axes stay left-to-right.
const mirrored = computed(() => props.horizontal && direction.value === 'rtl')

const categories = computed(() => Object.fromEntries(props.series.map(s => [s.key, { name: s.label, color: s.color }])))
const yKeys = computed(() => props.series.map(s => s.key))
// Category ticks come back as row positions; map them to the readable label of that row.
const labelAt = (tick: number | Date) => {
  const row = props.rows[Math.round(Number(tick))]
  return row ? (props.tickLabel ? props.tickLabel(row) : props.title(row)) : ''
}
// Plain (non-reactive) holder of the row under the pointer; the tooltip slot refreshes it on every hover.
let hovered: T | undefined
const track = (row: unknown) => { hovered = row as T | undefined; return '' }
const fire = () => { if (hovered) emit('pick', hovered) }
</script>

<template>
  <div class="hbc" :class="{ 'is-horizontal': horizontal, 'is-mirrored': mirrored, 'is-clickable': !!$attrs.onPick }" @click="fire" @mouseleave="hovered = undefined">
    <BarChart
      :data="rows"
      :categories="categories"
      :y-axis="(yKeys as any)"
      :x-axis="(index as any)"
      :height="height"
      :orientation="horizontal ? Orientation.Horizontal : Orientation.Vertical"
      :category-axis-width="horizontal ? categoryAxisWidth : undefined"
      :radius="4"
      :padding="horizontal ? { top: 4, right: 22, bottom: 4, left: 4 } : { top: 8, right: 8, bottom: 4, left: 4 }"
      :bar-gap="3"
      :bar-category-gap="horizontal ? '28%' : '22%'"
      :x-formatter="horizontal ? (v: any) => formatValue(Number(v)) : labelAt"
      :y-formatter="horizontal ? labelAt : (v: any) => formatValue(Number(v))"
      :x-grid-line="false"
      :y-grid-line="!horizontal"
      :x-tick-line="false"
      :y-tick-line="false"
      :y-domain-line="false"
      :x-domain-line="false"
      :hide-legend="true"
      :aria-label="ariaLabel"
      :duration="650"
    >
      <template #tooltip="{ values }">
        <div v-if="values" class="hbc-tip">
          <strong>{{ track(values) }}{{ title(values as T) }}</strong>
          <span v-for="s in series" :key="s.key" class="hbc-tip-row">
            <i :style="{ background: s.color }" /><em>{{ s.label }}</em><b>{{ formatValue(Number((values as any)[s.key]) || 0) }}</b>
          </span>
        </div>
      </template>
    </BarChart>
  </div>
</template>

<style scoped>
.hbc { position: relative; width: 100%; color: var(--muted); font-size: 12px; }
/* Chart geometry is computed left-to-right; keep SVG text anchoring LTR inside RTL pages. */
.hbc :deep(svg) { direction: ltr; }
/* RTL ranking charts: flip the drawing, then flip every label back so text still reads normally. */
.hbc.is-mirrored :deep(svg) { transform: scaleX(-1); }
.hbc.is-mirrored :deep(svg text) { transform: scaleX(-1); transform-box: fill-box; transform-origin: center; }
.hbc.is-clickable { cursor: pointer; }
.hbc-tip { min-width: 170px; padding: 11px 13px; display: grid; gap: 7px; background: var(--panel); color: var(--text); border: 1px solid var(--line-strong); border-radius: var(--radius-md); box-shadow: var(--shadow); font-size: 12.5px; }
.hbc-tip strong { font-size: 13px; font-weight: 700; padding-bottom: 7px; border-bottom: 1px solid var(--line); }
.hbc-tip-row { display: grid; grid-template-columns: 10px 1fr auto; align-items: center; gap: 9px; }
.hbc-tip-row i { width: 10px; height: 10px; border-radius: 3px; }
.hbc-tip-row em { font-style: normal; color: var(--muted); }
.hbc-tip-row b { font-variant-numeric: tabular-nums; }
</style>
