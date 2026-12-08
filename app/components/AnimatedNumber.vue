<script setup lang="ts">
/**
 * Counts up to `value` (and tweens between later live updates), formatted by `format`.
 * `from-zero=false`: shows the value at once and only tweens later changes (quantities in lists).
 * Presentation only: screen readers and reduced-motion users always get the final value.
 */
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = withDefaults(defineProps<{ value: number; format?: (value: number) => string; duration?: number; fromZero?: boolean }>(), {
  format: (value: number) => String(Math.round(value)), duration: 900, fromZero: true,
})
const shown = ref(props.value)
let frame = 0

function animate(from: number, to: number) {
  cancelAnimationFrame(frame)
  if (from === to || window.matchMedia('(prefers-reduced-motion: reduce)').matches) { shown.value = to; return }
  const start = performance.now()
  const step = (now: number) => {
    const progress = Math.min(1, (now - start) / props.duration)
    const eased = 1 - (1 - progress) ** 3 // ease-out cubic, same feel as --ease-out
    shown.value = from + (to - from) * eased
    if (progress < 1) frame = requestAnimationFrame(step)
  }
  frame = requestAnimationFrame(step)
}

onMounted(() => { if (props.fromZero) animate(0, props.value) })
watch(() => props.value, (to, from) => animate(Number.isFinite(from) ? shown.value : 0, to))
onBeforeUnmount(() => cancelAnimationFrame(frame))
</script>

<template>
  <span class="animated-number" :aria-label="format(value)"><span aria-hidden="true">{{ format(shown) }}</span></span>
</template>

<style scoped>
.animated-number { font-variant-numeric: tabular-nums; }
</style>
