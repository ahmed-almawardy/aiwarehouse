<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { ChevronLeft, ChevronRight, ExternalLink, X, ZoomIn, ZoomOut } from '@lucide/vue'
import { useLightbox } from '~/composables/useLightbox'
import { useAppPreferences } from '~/composables/useAppPreferences'

/** The photo viewer: one per app (app.vue). Esc / backdrop closes, arrows or swipe page, click zooms. */
const { state, close, step, go } = useLightbox()
const { t, direction } = useAppPreferences()

const zoomed = ref(false)
const origin = ref('50% 50%')
const strip = ref<HTMLElement | null>(null)
const closeButton = ref<HTMLButtonElement | null>(null)
let returnFocus: HTMLElement | null = null
let touchStartX: number | null = null

const current = computed(() => state.value ? state.value.items[state.value.index] : null)
const many = computed(() => (state.value?.items.length || 0) > 1)
const rtl = computed(() => direction.value === 'rtl')

function onKey(event: KeyboardEvent) {
  if (!state.value) return
  const keys: Record<string, () => void> = {
    Escape: close,
    ArrowRight: () => step(rtl.value ? -1 : 1),
    ArrowLeft: () => step(rtl.value ? 1 : -1),
  }
  const action = keys[event.key]
  if (!action) return
  // Captured first so the modal underneath does not also close on Esc.
  event.preventDefault()
  event.stopImmediatePropagation()
  action()
}

function toggleZoom(event?: MouseEvent) {
  if (event && !zoomed.value) {
    const box = (event.currentTarget as HTMLElement).getBoundingClientRect()
    origin.value = `${((event.clientX - box.left) / box.width) * 100}% ${((event.clientY - box.top) / box.height) * 100}%`
  }
  zoomed.value = !zoomed.value
}
function pan(event: MouseEvent) {
  if (!zoomed.value) return
  const box = (event.currentTarget as HTMLElement).getBoundingClientRect()
  origin.value = `${((event.clientX - box.left) / box.width) * 100}% ${((event.clientY - box.top) / box.height) * 100}%`
}
function onTouchEnd(event: TouchEvent) {
  if (touchStartX === null || zoomed.value) return
  const delta = (event.changedTouches[0]?.clientX ?? touchStartX) - touchStartX
  touchStartX = null
  if (Math.abs(delta) > 50) step((delta < 0) !== rtl.value ? 1 : -1)
}

watch(() => state.value?.index, () => {
  zoomed.value = false
  strip.value?.querySelector('.active')?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
}, { flush: 'post' })
watch(() => Boolean(state.value), async (open) => {
  if (!import.meta.client) return
  if (open) {
    returnFocus = document.activeElement as HTMLElement | null
    document.documentElement.classList.add('lightbox-open')
    window.addEventListener('keydown', onKey, true)
    await nextTick()
    closeButton.value?.focus()
  } else {
    document.documentElement.classList.remove('lightbox-open')
    window.removeEventListener('keydown', onKey, true)
    zoomed.value = false
    returnFocus?.focus?.()
  }
})
</script>

<template>
  <Teleport to="body">
    <Transition name="lightbox">
      <div v-if="state && current" class="lightbox" role="dialog" aria-modal="true" :aria-label="t('lightboxTitle')" @click.self="close">
        <header class="lightbox-bar">
          <span v-if="many" class="lightbox-count" dir="ltr">{{ state.index + 1 }} / {{ state.items.length }}</span>
          <p class="lightbox-caption" dir="auto">{{ current.alt }}</p>
          <div class="lightbox-actions">
            <button type="button" :aria-label="zoomed ? t('lightboxZoomOut') : t('lightboxZoomIn')" :title="zoomed ? t('lightboxZoomOut') : t('lightboxZoomIn')" @click="toggleZoom()">
              <ZoomOut v-if="zoomed" :size="18" /><ZoomIn v-else :size="18" />
            </button>
            <a :href="current.src" target="_blank" rel="noopener" :aria-label="t('lightboxOpenOriginal')" :title="t('lightboxOpenOriginal')"><ExternalLink class="rtl-flip" :size="18" /></a>
            <button ref="closeButton" type="button" :aria-label="t('lightboxClose')" :title="t('lightboxClose')" @click="close"><X :size="20" /></button>
          </div>
        </header>

        <figure class="lightbox-stage" @click.self="close" @touchstart.passive="touchStartX = $event.touches[0]?.clientX ?? null" @touchend="onTouchEnd">
          <img
            :key="current.src"
            :src="current.src"
            :alt="current.alt || ''"
            :class="{ zoomed }"
            :style="{ transformOrigin: origin }"
            draggable="false"
            @click="toggleZoom"
            @mousemove="pan"
          >
        </figure>

        <button v-if="many" type="button" class="lightbox-nav prev" :aria-label="t('lightboxPrev')" @click="step(-1)"><ChevronLeft class="flip-rtl" :size="26" /></button>
        <button v-if="many" type="button" class="lightbox-nav next" :aria-label="t('lightboxNext')" @click="step(1)"><ChevronRight class="flip-rtl" :size="26" /></button>

        <nav v-if="many" ref="strip" class="lightbox-strip" :aria-label="t('lightboxTitle')">
          <button v-for="(item, index) in state.items" :key="item.src" type="button" :class="{ active: index === state.index }" :aria-label="item.alt || `${index + 1}`" :aria-current="index === state.index" @click="go(index)">
            <img :src="item.src" alt="" loading="lazy">
          </button>
        </nav>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.lightbox { position: fixed; inset: 0; z-index: 10000; display: grid; grid-template-columns: minmax(0, 1fr); grid-template-rows: auto minmax(0, 1fr) auto; background: rgb(6 7 10 / .92); backdrop-filter: blur(6px); color: #f4f2ec; }
.lightbox-bar { display: flex; align-items: center; gap: 14px; padding: 12px 16px; }
.lightbox-count { flex: none; padding: 3px 10px; border-radius: 99px; background: rgb(255 255 255 / .1); font-size: 12.5px; font-weight: 650; }
.lightbox-caption { flex: 1; min-width: 0; margin: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-size: 14px; font-weight: 600; }
.lightbox-actions { display: flex; gap: 6px; margin-inline-start: auto; }
.lightbox-actions > *, .lightbox-nav { display: inline-grid; place-items: center; width: 40px; height: 40px; border: 1px solid rgb(255 255 255 / .16); border-radius: 12px; background: rgb(255 255 255 / .08); color: inherit; cursor: pointer; transition: background .15s; }
.lightbox-actions > *:hover, .lightbox-nav:hover { background: rgb(255 255 255 / .18); }
.lightbox-actions > *:focus-visible, .lightbox-nav:focus-visible, .lightbox-strip button:focus-visible { outline: 2px solid #f4f2ec; outline-offset: 2px; }
.lightbox-stage { position: relative; min-height: 0; margin: 0; overflow: hidden; }
/* The whole photo always fits the stage (never cropped), keeping its proportions; small photos are enlarged. */
.lightbox-stage img { position: absolute; inset: 8px 72px; width: calc(100% - 144px); height: calc(100% - 16px); object-fit: contain; image-rendering: auto; filter: drop-shadow(0 20px 40px rgb(0 0 0 / .45)); cursor: zoom-in; transition: transform .25s ease; user-select: none; }
.lightbox-stage img.zoomed { transform: scale(2.2); cursor: zoom-out; }
/* Each photo (opened or paged to) eases in; `scale` leaves `transform` free for the zoom. */
.lightbox-stage img { animation: lightbox-in .26s ease-out both; }
@keyframes lightbox-in { from { opacity: 0; scale: .95; } to { opacity: 1; scale: 1; } }
.lightbox-nav { position: absolute; top: 50%; width: 46px; height: 46px; transform: translateY(-50%); border-radius: 50%; }
.lightbox-nav.prev { inset-inline-start: 14px; }
.lightbox-nav.next { inset-inline-end: 14px; }
.lightbox-strip { display: flex; justify-content: safe center; gap: 8px; padding: 10px 16px 16px; overflow-x: auto; }
.lightbox-strip button { flex: none; width: 54px; height: 54px; padding: 0; border: 2px solid transparent; border-radius: 10px; overflow: hidden; background: none; opacity: .55; cursor: pointer; transition: opacity .15s, border-color .15s; }
.lightbox-strip button.active, .lightbox-strip button:hover { opacity: 1; border-color: #f4f2ec; }
.lightbox-strip img { width: 100%; height: 100%; object-fit: cover; }
.lightbox-enter-active, .lightbox-leave-active { transition: opacity .18s ease; }
.lightbox-enter-from, .lightbox-leave-to { opacity: 0; }
@media (max-width: 640px) {
  .lightbox-stage img { inset: 4px 8px; width: calc(100% - 16px); height: calc(100% - 8px); }
  .lightbox-nav { top: auto; bottom: 86px; transform: none; width: 40px; height: 40px; }
  .lightbox-strip button { width: 44px; height: 44px; }
}
@media (prefers-reduced-motion: reduce) { .lightbox-stage img { animation: none; } .lightbox-stage img, .lightbox-enter-active, .lightbox-leave-active { transition: none; } }
</style>
