<script setup lang="ts">
/**
 * Photos or videos of a product or a variant, shown as a small album.
 *
 * - One photo: the parent shows it as a plain image (this component is only used from two photos on).
 * - One video: a still frame with a play button; a click plays it in the viewer.
 * - Several: the thumbnails are grouped in a small square album that scrolls when there are many. A click opens the
 *   album like the iPhone Photos app (a sheet that grows out of the small album with a photo carousel or video grid); a click
 *   outside the sheet, the X or Escape closes it.
 * - A photo opened from the sheet opens in the normal lightbox (paging through the album's photos); a video opens in a
 *   player with the same paging.
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { ChevronLeft, ChevronRight, Play, X } from '@lucide/vue'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useLightbox } from '~/composables/useLightbox'

export interface AlbumItem { id: string; url: string; alt?: string }

const props = withDefaults(defineProps<{
  items: AlbumItem[]
  kind?: 'photo' | 'video'
  /** Names the album for screen readers and in the sheet's header. */
  label: string
  /** Side of the small album in px (a single video uses it as its size too). */
  size?: number
}>(), { kind: 'photo', size: 52 })

const { t, direction } = useAppPreferences()
const lightbox = useLightbox()
const root = ref<HTMLElement | null>(null)
const sheetOpen = ref(false)
const viewer = ref<number | null>(null)
const fromVars = ref<Record<string, string>>({})
const sheet = ref<HTMLElement | null>(null)
const viewerVideo = ref<HTMLVideoElement | null>(null)
let opener: HTMLElement | null = null

const count = computed(() => props.items.length)
const frame = (url: string) => `${url}#t=0.1` // shows a still frame instead of a black box before playing

const track = ref<HTMLElement | null>(null)
const position = ref(0)
function syncPosition() {
  const el = track.value
  if (el?.clientWidth) position.value = Math.round(Math.abs(el.scrollLeft) / el.clientWidth)
}
function move(delta: number) {
  const index = (position.value + delta + count.value) % count.value
  track.value?.children[index]?.scrollIntoView({ block: 'nearest', inline: 'start' })
}

function openSheet() {
  position.value = 0
  const box = root.value?.getBoundingClientRect()
  if (box) { // the sheet grows out of the small album, like the iPhone
    fromVars.value = {
      '--from-x': `${box.left + box.width / 2 - window.innerWidth / 2}px`,
      '--from-y': `${box.top + box.height / 2 - window.innerHeight / 2}px`,
    }
  }
  opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
  sheetOpen.value = true
}

function closeSheet() {
  sheetOpen.value = false
  nextTick(() => { opener?.focus?.(); opener = null })
}

/** A photo opens in the shared lightbox; a video in this component's player. */
function pick(index: number) {
  if (props.kind === 'photo') lightbox.open(props.items.map(item => ({ src: item.url, alt: item.alt || props.label })), index)
  else viewer.value = index
}

const stepViewer = (delta: number) => {
  if (viewer.value === null || count.value < 2) return
  viewer.value = (viewer.value + delta + count.value) % count.value
}

function onKey(event: KeyboardEvent) {
  if (viewer.value !== null) {
    if (event.key === 'Escape') { event.preventDefault(); event.stopImmediatePropagation(); viewer.value = null }
    else if (event.key === 'ArrowRight') { event.preventDefault(); stepViewer(1) }
    else if (event.key === 'ArrowLeft') { event.preventDefault(); stepViewer(-1) }
    return
  }
  if (lightbox.state.value) return // a photo is open: the lightbox owns Escape and the arrows
  if (sheetOpen.value && props.kind === 'photo' && ['ArrowLeft', 'ArrowRight'].includes(event.key)) {
    event.preventDefault()
    event.stopImmediatePropagation()
    move((event.key === 'ArrowRight') !== (direction.value === 'rtl') ? 1 : -1)
    return
  }
  if (event.key === 'Escape' && sheetOpen.value) {
    event.preventDefault()
    event.stopImmediatePropagation() // the dialog underneath must not close too
    closeSheet()
  }
}

watch(() => sheetOpen.value || viewer.value !== null, active => {
  if (active) window.addEventListener('keydown', onKey, true)
  else window.removeEventListener('keydown', onKey, true)
})
watch(sheetOpen, async open => { if (open) { await nextTick(); sheet.value?.focus() } })
watch(viewer, async index => {
  if (index === null) return
  await nextTick()
  void viewerVideo.value?.play().catch(() => { /* autoplay can be blocked: the controls still work */ })
})
onBeforeUnmount(() => window.removeEventListener('keydown', onKey, true))
</script>

<template>
  <div v-if="count" ref="root" :class="['ma', kind]" :style="{ '--ma-size': `${size}px` }">
    <!-- one video: its first frame and a play button -->
    <button v-if="count === 1 && kind === 'video'" type="button" class="ma-one" :aria-label="`${t('albumPlay')}: ${label}`" :title="t('albumPlay')" @click="pick(0)">
      <video :src="frame(items[0]!.url)" muted preload="metadata" playsinline tabindex="-1" aria-hidden="true" />
      <span class="ma-play" aria-hidden="true"><Play :size="16" fill="currentColor" /></span>
    </button>

    <!-- several: a small album that scrolls; a click opens the big one -->
    <template v-else>
      <div
        class="ma-mini" role="button" tabindex="0" aria-haspopup="dialog" :aria-label="`${t('albumOpen')}: ${label} (${count})`"
        :title="t('albumOpen')" @click="openSheet" @keydown.enter.prevent="openSheet" @keydown.space.prevent="openSheet"
      >
        <span v-for="item in items" :key="item.id" class="ma-cell">
          <img v-if="kind === 'photo'" :src="item.url" alt="" loading="lazy" draggable="false">
          <video v-else :src="frame(item.url)" muted preload="metadata" playsinline tabindex="-1" aria-hidden="true" />
        </span>
      </div>
      <span class="ma-count" aria-hidden="true">{{ count }}</span>
    </template>
  </div>

  <ClientOnly>
    <Teleport to="body">
      <!-- the big album: click outside it, X or Escape closes it -->
      <div v-if="sheetOpen" class="ma-backdrop" @click.self="closeSheet">
        <section ref="sheet" class="ma-sheet" role="dialog" aria-modal="true" :aria-label="label" tabindex="-1" :style="fromVars">
          <header class="ma-head">
            <strong dir="auto">{{ label }}</strong>
            <span dir="ltr" aria-live="polite">{{ kind === 'photo' ? (position + 1) + ' / ' + count : count }}</span>
            <button type="button" class="ma-close" :aria-label="t('lightboxClose')" :title="t('lightboxClose')" @click="closeSheet"><X :size="18" /></button>
          </header>
          <div ref="track" :class="['ma-grid', kind]" @scroll.passive="syncPosition">
            <button
              v-for="(item, index) in items" :key="item.id" type="button" class="ma-tile"
              :tabindex="kind === 'video' || index === position ? 0 : -1"
              :aria-label="`${label} ${index + 1}`" @click="pick(index)"
            >
              <img v-if="kind === 'photo'" :src="item.url" :alt="`${label} ${index + 1}`" loading="lazy" draggable="false">
              <template v-else>
                <video :src="frame(item.url)" muted preload="metadata" playsinline tabindex="-1" aria-hidden="true" />
                <span class="ma-play" aria-hidden="true"><Play :size="20" fill="currentColor" /></span>
              </template>
            </button>
          </div>
          <footer v-if="kind === 'photo' && count > 1" class="ma-controls">
            <button type="button" :aria-label="t('lightboxPrev')" @click="move(-1)"><ChevronLeft class="flip-rtl" :size="20" /></button>
            <button type="button" :aria-label="t('lightboxNext')" @click="move(1)"><ChevronRight class="flip-rtl" :size="20" /></button>
          </footer>
        </section>
      </div>

      <!-- the video player (photos use the shared lightbox) -->
      <div v-if="viewer !== null" class="ma-viewer" role="dialog" aria-modal="true" :aria-label="label" @click.self="viewer = null">
        <button type="button" class="ma-viewer-close" :aria-label="t('lightboxClose')" :title="t('lightboxClose')" @click="viewer = null"><X :size="22" /></button>
        <button v-if="count > 1" type="button" class="ma-nav prev" :aria-label="t('lightboxPrev')" @click="stepViewer(-1)"><ChevronLeft class="flip-rtl" :size="26" /></button>
        <video :key="items[viewer]!.id" ref="viewerVideo" :src="items[viewer]!.url" controls playsinline />
        <button v-if="count > 1" type="button" class="ma-nav next" :aria-label="t('lightboxNext')" @click="stepViewer(1)"><ChevronRight class="flip-rtl" :size="26" /></button>
        <span v-if="count > 1" class="ma-viewer-count">{{ viewer + 1 }} / {{ count }}</span>
      </div>
    </Teleport>
  </ClientOnly>
</template>

<style scoped>
.ma { position: relative; flex: none; width: var(--ma-size); height: var(--ma-size); }
/* the small album: two columns of thumbnails, scrolling when there are more than fit */
.ma-mini { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); grid-auto-rows: calc((var(--ma-size) - 8px) / 2); gap: 2px; width: 100%; height: 100%; padding: 2px; overflow-y: auto; overscroll-behavior: contain; border: 1px solid var(--line); border-radius: 12px; background: var(--panel-2); box-shadow: 2px 2px 0 -1px var(--panel-3), 4px 4px 0 -2px var(--line); cursor: pointer; scrollbar-width: thin; }
.ma-mini:hover, .ma-mini:focus-visible { border-color: var(--accent); outline: none; box-shadow: 2px 2px 0 -1px var(--panel-3), 4px 4px 0 -2px var(--accent-border, var(--line)), 0 0 0 3px color-mix(in srgb, var(--accent) 22%, transparent); }
.ma-cell { display: block; min-width: 0; min-height: 0; overflow: hidden; border-radius: 7px; background: var(--panel-3); }
.ma-cell img, .ma-cell video { display: block; width: 100%; height: 100%; object-fit: cover; pointer-events: none; }
.ma-count { position: absolute; inset-block-end: 5px; inset-inline-end: 5px; min-width: 20px; padding: 1px 6px; border-radius: 999px; background: var(--accent); color: var(--accent-contrast, #fff); font-size: 11px; font-weight: 800; text-align: center; font-variant-numeric: tabular-nums; pointer-events: none; box-shadow: 0 1px 4px rgb(0 0 0 / .25); }
.ma-one { position: relative; display: block; width: 100%; height: 100%; padding: 0; overflow: hidden; border: 1px solid var(--line); border-radius: 12px; background: #000; cursor: pointer; }
.ma-one video { width: 100%; height: 100%; object-fit: cover; pointer-events: none; }
.ma-one:hover, .ma-one:focus-visible { border-color: var(--accent); outline: none; }
.ma-play { position: absolute; inset: 0; display: grid; place-items: center; color: #fff; background: rgb(0 0 0 / .22); pointer-events: none; }

/* the big album */
.ma-backdrop { position: fixed; inset: 0; z-index: 350; display: grid; grid-template-columns: minmax(0, 1fr); grid-template-rows: minmax(0, 1fr); place-items: center; padding: 16px; background: rgb(8 10 14 / .46); backdrop-filter: blur(10px) saturate(1.1); animation: ma-fade var(--dur-base, .18s) ease-out; }
.ma-sheet { display: grid; grid-template-columns: minmax(0, 1fr); grid-template-rows: auto minmax(0, 1fr) auto; width: min(720px, 100%); max-height: 100%; overflow: hidden; border: 1px solid var(--line); border-radius: 22px; background: var(--panel); color: var(--text); box-shadow: var(--shadow, 0 24px 70px rgb(0 0 0 / .35)); animation: ma-grow .3s cubic-bezier(.2, .85, .25, 1); outline: none; }
.ma-head { display: flex; align-items: center; gap: 10px; padding: 14px 16px 12px; border-bottom: 1px solid var(--line); }
.ma-head strong { flex: 1; min-width: 0; overflow: hidden; font-size: 15px; text-overflow: ellipsis; white-space: nowrap; }
.ma-head span { color: var(--muted); font-size: 13px; font-weight: 700; font-variant-numeric: tabular-nums; }
.ma-close { display: grid; place-items: center; width: 32px; height: 32px; border: 0; border-radius: 50%; background: var(--panel-3); color: var(--text); cursor: pointer; }
.ma-close:hover { background: var(--panel-2); }
.ma-close:focus-visible, .ma-tile:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.ma-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 3px; padding: 3px; overflow-y: auto; overscroll-behavior: contain; }
.ma-grid.photo { display: flex; min-height: 0; height: min(62dvh, 640px); gap: 0; padding: 0; overflow: auto hidden; scroll-snap-type: x mandatory; scrollbar-width: thin; }
.ma-grid.photo .ma-tile { flex: 0 0 100%; width: 100%; height: 100%; aspect-ratio: auto; scroll-snap-align: start; background: var(--panel-2); cursor: zoom-in; }
.ma-grid.photo .ma-tile img { object-fit: contain; transform: none; }
.ma-controls { display: flex; justify-content: space-between; padding: 8px 16px; border-top: 1px solid var(--line); }
.ma-controls button { display: grid; place-items: center; width: 44px; height: 44px; color: var(--accent); background: var(--panel-2); border: 1px solid var(--line); border-radius: 50%; cursor: pointer; }
.ma-controls button:hover { border-color: var(--accent); }
.ma-grid.video { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; padding: 8px; }
.ma-tile { position: relative; display: block; aspect-ratio: 1; padding: 0; overflow: hidden; border: 0; border-radius: 4px; background: var(--panel-3); cursor: pointer; }
.ma-grid.video .ma-tile { aspect-ratio: 16 / 9; border-radius: 10px; background: #000; }
.ma-tile img, .ma-tile video { display: block; width: 100%; height: 100%; object-fit: cover; transition: transform .2s ease; pointer-events: none; }
.ma-tile:hover img, .ma-tile:hover video { transform: scale(1.04); }

/* the video player */
.ma-viewer { position: fixed; inset: 0; z-index: 10000; display: grid; place-items: center; padding: 56px 64px; background: rgb(6 7 10 / .92); backdrop-filter: blur(6px); animation: ma-fade .18s ease-out; }
.ma-viewer video { max-width: 100%; max-height: 100%; border-radius: 10px; background: #000; box-shadow: 0 20px 60px rgb(0 0 0 / .5); }
.ma-viewer-close, .ma-nav { position: absolute; display: grid; place-items: center; border: 0; border-radius: 50%; background: rgb(255 255 255 / .14); color: #f4f2ec; cursor: pointer; }
.ma-viewer-close { inset-block-start: 14px; inset-inline-end: 14px; width: 40px; height: 40px; }
.ma-nav { inset-block-start: 50%; width: 44px; height: 44px; transform: translateY(-50%); }
.ma-nav.prev { inset-inline-start: 12px; }
.ma-nav.next { inset-inline-end: 12px; }
.ma-viewer-close:hover, .ma-nav:hover { background: rgb(255 255 255 / .24); }
.ma-viewer-count { position: absolute; inset-block-end: 16px; inset-inline: 0; color: #f4f2ec; font-size: 13px; font-weight: 700; text-align: center; font-variant-numeric: tabular-nums; }

@keyframes ma-fade { from { opacity: 0; } to { opacity: 1; } }
/* grows out of the small album (--from-x / --from-y: where it sits relative to the screen centre) */
@keyframes ma-grow { from { opacity: 0; transform: translate(var(--from-x, 0), var(--from-y, 18px)) scale(.12); } to { opacity: 1; transform: none; } }
@media (max-width: 560px) {
  .ma-viewer { padding: 56px 12px; }
  .ma-nav { inset-block-start: auto; inset-block-end: 12px; transform: none; }
}
@media (prefers-reduced-motion: reduce) { .ma-backdrop, .ma-sheet, .ma-viewer { animation: none; } .ma-tile img, .ma-tile video { transition: none; } }
</style>
