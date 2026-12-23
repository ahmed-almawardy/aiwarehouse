<script setup lang="ts">
/**
 * A group of fields that folds under its header (Add / Edit product): a click on the header opens or closes it, and its
 * line says what is inside while it is closed. A group with a field to fix (``invalid``) is opened and stays open, so a
 * message is never hidden, nor the field while it is being fixed.
 */
import { computed, watch } from 'vue'
import { ChevronDown } from '@lucide/vue'

const props = defineProps<{ id: string; title: string; summary?: string; invalid?: boolean }>()
const open = defineModel<boolean>('open', { default: true })
const shown = computed(() => open.value || Boolean(props.invalid))
watch(() => props.invalid, invalid => { if (invalid) open.value = true }, { immediate: true })
</script>

<template>
  <section :class="['fold', { invalid }]">
    <button type="button" class="fold-head" :aria-expanded="shown" :aria-controls="id" @click="open = Boolean(invalid) || !shown">
      <span>
        <strong>{{ title }}</strong>
        <small v-if="summary">{{ summary }}</small>
      </span>
      <ChevronDown :size="17" :class="{ 'fold-open': shown }" />
    </button>
    <CollapseTransition>
      <div v-if="shown" :id="id" class="fold-body"><slot /></div>
    </CollapseTransition>
  </section>
</template>

<style scoped>
.fold { border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel-2); }
.fold.invalid { border-color: var(--danger); }
.fold-head { display: flex; width: 100%; align-items: center; justify-content: space-between; gap: 12px; padding: 11px 13px; border: 0; background: none; color: var(--text); font: inherit; text-align: start; cursor: pointer; }
.fold-head > span { display: grid; gap: 3px; min-width: 0; }
.fold-head strong { font-size: 13.5px; }
.fold-head small { overflow: hidden; color: var(--muted); font-size: 12.5px; text-overflow: ellipsis; white-space: nowrap; }
.fold-head > svg { flex: none; color: var(--muted); transition: transform var(--dur-fast); }
.fold-head > svg.fold-open { transform: rotate(180deg); }
.fold-head:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; border-radius: var(--radius-sm); }
.fold-body { display: grid; gap: 14px; padding: 2px 13px 13px; }
</style>
