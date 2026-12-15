<script setup lang="ts">
/**
 * Toasts (composables/useAppToast.ts) at the end side of the page: bottom right in English, bottom left in Arabic, full
 * width at the bottom of a phone. They stack like a deck (the newest in front); hovering or focusing them fans the stack
 * out and pauses every timer. A toast closes after its time, with its close button, with Escape, or with a sideways swipe.
 * Timers run in JavaScript, so toasts still close under reduced motion (where the CSS motion is switched off).
 */
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useAppToast, type AppToast } from '~/composables/useAppToast'

const { t, direction } = useAppPreferences()
const { toasts, dismiss } = useAppToast()

const GAP = 10 // between fanned-out toasts
const PEEK = 12 // how much of each toast behind the front one shows
const VISIBLE = 3

const hovered = ref(false)
const focused = ref(false)
const hidden = ref(false)
const expanded = computed(() => hovered.value || focused.value)
const paused = computed(() => expanded.value || hidden.value)

/* ---- heights (for stacking) ---- */
const heights = reactive<Record<number, number>>({})
const observer = import.meta.client ? new ResizeObserver(entries => {
  for (const entry of entries) {
    const id = Number((entry.target as HTMLElement).dataset.id)
    heights[id] = (entry.target as HTMLElement).offsetHeight
  }
}) : null
const elements = new Map<number, HTMLElement>()
function track(id: number, element: unknown) {
  const node = element as HTMLElement | null
  const old = elements.get(id)
  if (old === node) return
  if (old) observer?.unobserve(old)
  if (node) { elements.set(id, node); observer?.observe(node) } else elements.delete(id)
}

/** Newest first: index 0 is the toast in front. */
const ordered = computed(() => [...toasts.value].reverse())
const frontHeight = computed(() => heights[ordered.value[0]?.id ?? -1] ?? 72)
function placement(index: number) {
  if (expanded.value) {
    let offset = 0
    for (const toast of ordered.value.slice(0, index)) offset += (heights[toast.id] ?? 72) + GAP
    return { '--y': `${-offset}px`, '--s': '1', '--fade': index >= VISIBLE + 2 ? '0' : '1' }
  }
  return { '--y': `${-index * PEEK}px`, '--s': String(1 - index * 0.05), '--fade': index >= VISIBLE ? '0' : '1', '--squash': index ? `${frontHeight.value}px` : 'none' }
}
const stackHeight = computed(() => {
  if (!ordered.value.length) return 0
  if (!expanded.value) return frontHeight.value + Math.min(ordered.value.length - 1, VISIBLE - 1) * PEEK
  return ordered.value.reduce((sum, toast) => sum + (heights[toast.id] ?? 72), 0) + GAP * (ordered.value.length - 1)
})

/* ---- lifetimes ---- */
const timers = new Map<number, { left: number; started: number; handle?: ReturnType<typeof setTimeout> }>()
function run(toast: AppToast) {
  const timer = timers.get(toast.id) ?? { left: toast.duration, started: 0 }
  timer.started = Date.now()
  clearTimeout(timer.handle)
  timer.handle = setTimeout(() => close(toast.id), timer.left)
  timers.set(toast.id, timer)
}
function hold(id: number) {
  const timer = timers.get(id)
  if (!timer?.handle) return
  clearTimeout(timer.handle)
  timer.handle = undefined
  timer.left = Math.max(400, timer.left - (Date.now() - timer.started))
}
watch(() => toasts.value.map(toast => toast.id), ids => {
  for (const id of [...timers.keys()]) if (!ids.includes(id)) { clearTimeout(timers.get(id)?.handle); timers.delete(id) }
  for (const toast of toasts.value) if (!timers.has(toast.id) && !paused.value) run(toast)
}, { immediate: true })
watch(paused, now => {
  for (const toast of toasts.value) {
    if (now) hold(toast.id)
    else run(toast)
  }
})

/* ---- closing: button, Escape, swipe ---- */
const exits = reactive<Record<number, string>>({})
function close(id: number, exit?: string) {
  if (exit) exits[id] = exit
  dismiss(id)
  if (!toasts.value.length) { hovered.value = false; focused.value = false }
}
const swipe = reactive({ id: 0, startX: 0, dx: 0 })
function swipeStart(event: PointerEvent, id: number) {
  if ((event.target as HTMLElement).closest('button')) return
  Object.assign(swipe, { id, startX: event.clientX, dx: 0 })
  ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
}
function swipeMove(event: PointerEvent) {
  if (swipe.id) swipe.dx = event.clientX - swipe.startX
}
function swipeEnd() {
  if (!swipe.id) return
  if (Math.abs(swipe.dx) > 72) close(swipe.id, swipe.dx > 0 ? '120%' : '-120%')
  Object.assign(swipe, { id: 0, dx: 0 })
}

function onKey(event: KeyboardEvent) {
  if (event.key === 'F8' && ordered.value[0]) {
    event.preventDefault()
    elements.get(ordered.value[0].id)?.focus()
  }
}
function onToastKey(event: KeyboardEvent, id: number) {
  if (event.key !== 'Escape') return
  event.stopPropagation()
  const next = ordered.value.find(toast => toast.id !== id)
  close(id)
  if (next) void nextTick(() => elements.get(next.id)?.focus())
}
/** Focus left the toasts (not just moved from one toast to another). */
function onFocusOut(event: FocusEvent) {
  const next = event.relatedTarget
  focused.value = next instanceof Node && (event.currentTarget as HTMLElement).contains(next)
}
const onVisibility = () => { hidden.value = document.visibilityState === 'hidden' }

onMounted(() => {
  window.addEventListener('keydown', onKey)
  document.addEventListener('visibilitychange', onVisibility)
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey)
  document.removeEventListener('visibilitychange', onVisibility)
  observer?.disconnect()
  for (const timer of timers.values()) clearTimeout(timer.handle)
})
</script>

<template>
  <section
    class="tst-region"
    :class="{ expanded, empty: !toasts.length }"
    :aria-label="t('notifications')"
    aria-keyshortcuts="F8"
    tabindex="-1"
    @mouseenter="hovered = true"
    @mouseleave="hovered = false"
    @focusin="focused = true"
    @focusout="onFocusOut"
  >
    <TransitionGroup tag="ol" name="tst" class="tst-stack" :style="{ height: `${stackHeight}px` }">
      <li
        v-for="(toast, index) in ordered"
        :key="toast.id"
        :ref="element => track(toast.id, element)"
        :data-id="toast.id"
        :class="['tst', `tst-${toast.tone}`, { front: index === 0, behind: !expanded && index > 0, paused, dragging: swipe.id === toast.id }]"
        :style="{ ...placement(index), ...(swipe.id === toast.id ? { '--swipe': `${swipe.dx}px`, '--fade': String(Math.max(0.25, 1 - Math.abs(swipe.dx) / 240)) } : { '--swipe': '0px' }), zIndex: 100 - index, '--exit': exits[toast.id] ?? (direction === 'rtl' ? '-45%' : '45%'), '--life': `${toast.duration}ms` }"
        :role="toast.tone === 'error' ? 'alert' : 'status'"
        aria-atomic="true"
        tabindex="0"
        @pointerdown="swipeStart($event, toast.id)"
        @pointermove="swipeMove"
        @pointerup="swipeEnd"
        @pointercancel="swipeEnd"
        @keydown="onToastKey($event, toast.id)"
      >
        <span class="tst-icon" aria-hidden="true">
          <svg v-if="toast.tone === 'success'" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9.25" /><path d="m7.75 12.4 2.8 2.8 5.7-6" /></svg>
          <svg v-else-if="toast.tone === 'error'" viewBox="0 0 24 24"><path d="M10.3 4.3 2.9 17.2A2 2 0 0 0 4.6 20h14.8a2 2 0 0 0 1.7-2.8L13.7 4.3a2 2 0 0 0-3.4 0Z" /><path d="M12 9.5v4.2" /><path d="M12 16.8h.01" /></svg>
          <svg v-else viewBox="0 0 24 24"><circle cx="12" cy="12" r="9.25" /><path d="M12 11v5" /><path d="M12 7.9h.01" /></svg>
        </span>
        <div class="tst-copy">
          <p class="tst-title" dir="auto">{{ toast.title }}</p>
          <p v-if="toast.description" class="tst-description" dir="auto">{{ toast.description }}</p>
        </div>
        <button type="button" class="tst-close" :aria-label="t('close')" :title="t('close')" @click="close(toast.id)">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12" /></svg>
        </button>
        <span class="tst-progress" aria-hidden="true" />
      </li>
    </TransitionGroup>
  </section>
</template>

<style scoped>
.tst-region { position: fixed; z-index: 500; inset-block-end: 20px; inset-inline-end: 20px; width: min(380px, calc(100vw - 32px)); outline: none; }
.tst-region.empty { pointer-events: none; }
.tst-stack { position: relative; margin: 0; padding: 0; list-style: none; transition: height .38s cubic-bezier(.22, 1, .36, 1); }

/* The card: frosted glass, a soft glow of its tone from the start edge, an icon badge and a shrinking progress line. */
.tst {
  --tone: var(--accent); --tone-soft: var(--accent-soft);
  position: absolute; inset-inline: 0; inset-block-end: 0; display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: start; gap: 12px;
  padding: 14px 14px 16px; overflow: hidden; border: 1px solid color-mix(in srgb, var(--tone) 22%, var(--line)); border-radius: var(--radius-lg);
  background:
    radial-gradient(120% 140% at 0% 0%, color-mix(in srgb, var(--tone) 16%, transparent), transparent 55%),
    color-mix(in srgb, var(--panel) 86%, transparent);
  backdrop-filter: blur(18px) saturate(1.5); -webkit-backdrop-filter: blur(18px) saturate(1.5);
  box-shadow: 0 1px 0 color-mix(in srgb, white 6%, transparent) inset, 0 18px 50px -12px rgb(0 0 0 / .45), 0 0 0 1px rgb(0 0 0 / .02);
  color: var(--text); cursor: grab; touch-action: pan-y; user-select: none;
  translate: var(--swipe) var(--y); scale: var(--s); opacity: var(--fade);
  transform-origin: 50% 100%;
  transition: translate .42s cubic-bezier(.22, 1, .36, 1), scale .42s cubic-bezier(.22, 1, .36, 1), opacity .3s ease, height .38s cubic-bezier(.22, 1, .36, 1), box-shadow .2s ease;
}
html[dir="rtl"] .tst { background: radial-gradient(120% 140% at 100% 0%, color-mix(in srgb, var(--tone) 16%, transparent), transparent 55%), color-mix(in srgb, var(--panel) 86%, transparent); }
.tst-success { --tone: var(--success); --tone-soft: var(--success-soft); }
.tst-error { --tone: var(--danger); --tone-soft: var(--danger-soft); }
.tst.dragging { cursor: grabbing; transition: none; }
.tst:focus-visible { outline: none; box-shadow: 0 0 0 3px color-mix(in srgb, var(--tone) 40%, transparent), 0 18px 50px -12px rgb(0 0 0 / .45); }
/* Behind the front toast only its edge shows: same height as the front one, content hidden. */
.tst.behind { height: var(--squash); pointer-events: none; }
.tst.behind > :not(.tst-progress) { opacity: 0; }
.tst > * { transition: opacity .2s ease; }

.tst-icon { display: grid; place-items: center; width: 34px; height: 34px; border-radius: 50%; background: var(--tone-soft); color: var(--tone); position: relative; }
.tst-icon::after { content: ''; position: absolute; inset: 0; border-radius: inherit; box-shadow: 0 0 0 0 color-mix(in srgb, var(--tone) 45%, transparent); }
.tst.front .tst-icon::after { animation: tst-ring 1s ease-out .15s 1 both; }
.tst-icon svg { width: 20px; height: 20px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
/* The tick draws itself, the circle around it closes first. */
.tst-success .tst-icon circle { stroke-dasharray: 60; stroke-dashoffset: 60; animation: tst-draw .5s cubic-bezier(.65, 0, .35, 1) .1s forwards; }
.tst-success .tst-icon path { stroke-dasharray: 16; stroke-dashoffset: 16; animation: tst-draw .35s cubic-bezier(.65, 0, .35, 1) .45s forwards; }
.tst-error .tst-icon svg { animation: tst-nudge .45s ease .2s 1 both; }

.tst-copy { display: grid; gap: 3px; min-width: 0; padding-top: 1px; }
.tst-title { margin: 0; font-size: 14px; font-weight: 750; line-height: 1.45; letter-spacing: -.005em; overflow-wrap: anywhere; }
.tst-description { margin: 0; color: var(--muted); font-size: 12.5px; line-height: 1.5; overflow-wrap: anywhere; }

.tst-close { display: grid; place-items: center; width: 26px; height: 26px; margin: -2px -4px 0 0; padding: 0; border: 0; border-radius: 99px; background: transparent; color: var(--muted); cursor: pointer; opacity: .55; transition: opacity .15s ease, background .15s ease, color .15s ease, rotate .2s ease; }
html[dir="rtl"] .tst-close { margin: -2px 0 0 -4px; }
.tst-close svg { width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 2.2; stroke-linecap: round; }
.tst:hover .tst-close, .tst-close:focus-visible { opacity: 1; }
.tst-close:hover { background: var(--panel-3); color: var(--text); rotate: 90deg; }
.tst-close:focus-visible { outline: none; box-shadow: 0 0 0 3px color-mix(in srgb, var(--tone) 35%, transparent); }

.tst-progress { position: absolute; inset-inline: 0; inset-block-end: 0; height: 3px; background: linear-gradient(90deg, color-mix(in srgb, var(--tone) 55%, transparent), var(--tone)); transform-origin: left; animation: tst-life var(--life) linear forwards; }
html[dir="rtl"] .tst-progress { transform-origin: right; background: linear-gradient(270deg, color-mix(in srgb, var(--tone) 55%, transparent), var(--tone)); }
.tst.paused .tst-progress, .tst.paused .tst-icon * { animation-play-state: paused; }

/* Coming in: rises from below the screen edge with a soft spring. Going: slides out toward the end side (or the swipe). */
.tst-enter-active { transition: transform .5s cubic-bezier(.21, 1.02, .73, 1), opacity .3s ease, translate .42s cubic-bezier(.22, 1, .36, 1), scale .42s cubic-bezier(.22, 1, .36, 1); }
.tst-enter-from { opacity: 0; transform: translateY(120%) scale(.9); }
.tst-leave-active { transition: transform .32s cubic-bezier(.4, 0, 1, 1), opacity .26s ease; pointer-events: none; }
.tst-leave-to { opacity: 0; transform: translateX(var(--exit)) scale(.94); }

@keyframes tst-life { from { transform: scaleX(1); } to { transform: scaleX(0); } }
@keyframes tst-draw { to { stroke-dashoffset: 0; } }
@keyframes tst-ring { 0% { box-shadow: 0 0 0 0 color-mix(in srgb, var(--tone) 45%, transparent); } 100% { box-shadow: 0 0 0 12px transparent; } }
@keyframes tst-nudge { 0%, 100% { translate: 0; } 25% { translate: -2px; } 50% { translate: 2px; } 75% { translate: -1px; } }

@media (max-width: 620px) {
  .tst-region { inset-inline: 12px; inset-block-end: max(12px, env(safe-area-inset-bottom)); width: auto; }
}
/* Reduced motion: no slides or drawing; the progress line is hidden (toasts still close on time). */
@media (prefers-reduced-motion: reduce) {
  .tst, .tst-stack, .tst-enter-active, .tst-leave-active { transition: opacity .01ms !important; }
  .tst-enter-from, .tst-leave-to { transform: none; }
  .tst-progress { display: none; }
  .tst-success .tst-icon :is(circle, path) { stroke-dashoffset: 0; }
}
</style>
