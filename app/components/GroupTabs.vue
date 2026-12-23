<script setup lang="ts" generic="Key extends string">
/**
 * The tabs of a field group in Add / Edit product (Dimensions, Features & Attributes), with the open tab's fields in the
 * slot. The arrows, Home and End move between them, and `count` says how many fields of a tab are filled. A tab with a
 * field to fix is red and opens by itself, so a message is never hidden.
 */
import { ref, watch, type Ref } from 'vue'
import { useAppPreferences } from '~/composables/useAppPreferences'

const props = defineProps<{ label: string; tabs: { key: Key; label: string; invalid: boolean; count?: number }[] }>()
defineSlots<{ default: (props: { tab: Key }) => unknown }>()
const { locale } = useAppPreferences()
const tab = ref(props.tabs[0]!.key) as Ref<Key>
watch(() => props.tabs.find(item => item.invalid)?.key, key => { if (key) tab.value = key }, { immediate: true })

function move(event: KeyboardEvent) {
  const { length } = props.tabs
  const open = props.tabs.findIndex(item => item.key === tab.value)
  const next = locale.value === 'ar' ? 'ArrowLeft' : 'ArrowRight'
  const to = { Home: 0, End: length - 1, ArrowLeft: open - 1, ArrowRight: open - 1, [next]: open + 1 }[event.key]
  if (to === undefined) return
  event.preventDefault()
  tab.value = props.tabs[(to + length) % length]!.key
  document.getElementById(`tab-${tab.value}`)?.focus()
}
</script>

<template>
  <div>
    <div role="tablist" class="group-tabs" :aria-label="label">
      <button
        v-for="item in tabs" :id="`tab-${item.key}`" :key="item.key" type="button" role="tab" :class="{ invalid: item.invalid }"
        :aria-selected="tab === item.key" :aria-controls="`panel-${item.key}`" :tabindex="tab === item.key ? 0 : -1"
        @click="tab = item.key" @keydown="move"
      >
        {{ item.label }}<span v-if="item.count" class="group-count">{{ item.count }}</span>
      </button>
    </div>
    <div :id="`panel-${tab}`" role="tabpanel" :aria-labelledby="`tab-${tab}`"><slot :tab="tab" /></div>
  </div>
</template>

<style scoped>
.group-tabs { display: grid; grid-auto-columns: minmax(0, 1fr); grid-auto-flow: column; gap: 5px; margin: 6px 0 18px; padding: 5px; border-radius: 12px; background: var(--panel-3); }
.group-tabs button {
  display: flex; align-items: center; justify-content: center; gap: 7px; min-height: 46px; border: 1px solid transparent; border-radius: 9px;
  background: transparent; color: var(--muted); font: inherit; font-size: 14px; font-weight: 650; cursor: pointer;
}
.group-tabs [aria-selected=true] { border-color: var(--accent-border); background: var(--panel); color: var(--accent-text); }
.group-tabs .invalid { color: var(--danger); }
.group-count { min-width: 20px; padding-inline: 5px; border-radius: 99px; background: var(--accent-soft); color: var(--accent-text); font-size: 12px; font-weight: 800; line-height: 20px; }
@container (max-width: 600px) { .group-tabs button { font-size: 13px; } }
</style>
