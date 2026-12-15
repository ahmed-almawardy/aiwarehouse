<script setup lang="ts">
/**
 * Photos and videos of a product or of one variant, with a small Photos | Videos switcher.
 *
 * - Photos are required (at least one; the first is the main one); videos are optional. Both can be added in any
 *   number and both are saved, whichever tab is open.
 * - Every item can be previewed, before saving (the chosen file) and after (the saved file): photos open in the
 *   viewer, videos play right in the grid with the browser's controls.
 * - Removing an item asks for confirmation first. A saved item is deleted on the server only after the user confirms;
 *   a chosen file that is not saved yet is only dropped from the draft.
 *
 * State and rules live in the draft store (addMedia / removePending / deleteSaved).
 */
import { computed, ref, watch } from 'vue'
import { ImagePlus, Plus, Trash2, TriangleAlert, Video } from '@lucide/vue'
import { useAdminApi } from '~/composables/useAdminApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useConfirm } from '~/composables/useConfirm'
import { previewOf, releasePreview } from '~/composables/useFilePreviews'
import { useProductDraftStore } from '~/stores/productDraft'
import { ApiError } from '~/utils/apiError'
import { mediaFiles, savedMedia, type MediaKind, type MediaOwner, type SavedMedia, type Scope } from '~/utils/inventoryDraft'

const props = defineProps<{
  scope: Scope
  owner: MediaOwner
  /** The reason the photos are wrong (e.g. none yet), already translated. */
  photoError: string
  videoError: string
  /** Names the photos for screen readers and the viewer. */
  label: string
}>()

const api = useAdminApi()
const { t } = useAppPreferences()
const store = useProductDraftStore()
const { confirm } = useConfirm()
const kind = ref<MediaKind>('photo')
const deleting = ref<string | null>(null)
const deleteError = ref('')

interface Item { key: string; url: string; name: string; saved?: SavedMedia; file?: File }
const items = computed<Item[]>(() => [
  ...savedMedia(props.owner, kind.value).map((media, index) => ({
    key: `saved:${media.id}`, url: api.apiUrl(media.url), name: `${props.label} ${index + 1}`, saved: media,
  })),
  ...mediaFiles(props.owner, kind.value).map((file, index) => ({
    key: `new:${index}:${file.name}:${file.size}`, url: previewOf(file), name: file.name, file,
  })),
])
const count = (which: MediaKind) => mediaFiles(props.owner, which).length + savedMedia(props.owner, which).length
const photoCount = computed(() => count('photo'))
const videoCount = computed(() => count('video'))
const error = computed(() => (kind.value === 'photo' ? props.photoError : props.videoError) || deleteError.value)

// A photo problem (e.g. no photo yet) is shown on the Photos tab, even if the Videos tab is open.
watch(() => props.photoError, message => { if (message && !props.videoError) kind.value = 'photo' })
watch(kind, () => { deleteError.value = '' })

function pick(event: Event) {
  const input = event.target as HTMLInputElement
  const files = [...(input.files ?? [])]
  input.value = '' // choosing the same file again still fires change
  deleteError.value = ''
  if (files.length) store.addMedia(props.scope, kind.value, files)
}

async function remove(item: Item) {
  const photo = kind.value === 'photo'
  deleteError.value = ''
  if (item.saved) {
    if (!await confirm({ message: t(photo ? 'confirmDeletePhoto' : 'confirmDeleteVideo') })) return
    deleting.value = item.key
    try {
      await store.deleteSaved(props.scope, kind.value, item.saved)
    } catch (cause) {
      deleteError.value = cause instanceof ApiError && cause.detail?.reason === 'photo_required'
        ? t('invPhotoRequired') : cause instanceof Error ? cause.message : t('mediaDeleteFailed')
    } finally {
      deleting.value = null
    }
  } else if (item.file) {
    if (!await confirm({ message: t(photo ? 'confirmRemovePhoto' : 'confirmRemoveVideo'), confirmLabel: t('invRemoveMedia') })) return
    releasePreview(store.removePending(props.scope, kind.value, item.file))
  }
}
</script>

<template>
  <div :class="['mp', { invalid: photoError }]" :data-invalid="photoError ? 'true' : undefined">
    <div class="mp-head">
      <span class="mp-title">{{ t('invMediaSwitch') }}</span>
      <div class="mp-switch" role="tablist" :aria-label="t('invMediaSwitch')">
        <button
          type="button" role="tab" :aria-selected="kind === 'photo'"
          :class="['mp-tab', { active: kind === 'photo', invalid: photoError }]" @click="kind = 'photo'"
        >
          <ImagePlus :size="14" />{{ t('invPhotos') }} *<b>{{ photoCount }}</b>
        </button>
        <button
          type="button" role="tab" :aria-selected="kind === 'video'"
          :class="['mp-tab', { active: kind === 'video', invalid: videoError }]" @click="kind = 'video'"
        >
          <Video :size="14" />{{ t('invVideos') }}<em>{{ t('invVideoOptional') }}</em><b>{{ videoCount }}</b>
        </button>
      </div>
    </div>

    <p class="mp-hint">{{ kind === 'photo' ? t('invPhotosHint') : t('invVideoHint') }}</p>

    <div role="tabpanel">
    <ul :class="['mp-grid', kind]">
      <li v-for="(item, index) in items" :key="item.key" :class="['mp-item', { busy: deleting === item.key }]">
        <img v-if="kind === 'photo'" v-lightbox :title="t('lightboxHint')" :src="item.url" :alt="item.name">
        <video v-else controls playsinline preload="metadata" :src="`${item.url}#t=0.1`" :aria-label="item.name" />
        <span :class="['mp-badge', { cover: kind === 'photo' && index === 0 }]">
          {{ kind === 'photo' && index === 0 ? t('invCoverPhoto') : item.saved ? t('invMediaSaved') : t('invMediaNew') }}
        </span>
        <button
          type="button" class="mp-remove" :disabled="deleting === item.key"
          :aria-label="`${t('invRemoveMedia')}: ${item.name}`" :title="t('invRemoveMedia')" @click="remove(item)"
        >
          <Trash2 :size="14" />
        </button>
        <small class="mp-name" dir="auto">{{ item.name }}</small>
      </li>
      <li class="mp-add-cell">
        <label class="mp-add">
          <Plus :size="18" />
          <span>{{ kind === 'photo' ? t('invAddPhotos') : t('invAddVideos') }}</span>
          <input
            :key="kind" type="file" multiple class="mp-file" :aria-label="kind === 'photo' ? t('invAddPhotos') : t('invAddVideos')"
            :accept="kind === 'photo' ? 'image/jpeg,image/png,image/webp' : 'video/mp4,video/webm,video/quicktime,.mov'" @change="pick"
          >
        </label>
      </li>
    </ul>
    </div>
    <p v-if="kind === 'video' && !videoCount && !error" class="mp-empty">{{ t('invNoVideos') }}</p>
    <small v-if="error" class="mp-error" role="alert"><TriangleAlert :size="13" />{{ error }}</small>
  </div>
</template>

<style scoped>
.mp { display: grid; gap: 10px; padding: 12px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); }
.mp.invalid { border-color: var(--danger); background: color-mix(in srgb, var(--danger-soft) 45%, var(--panel-2)); }
.mp-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
.mp-title { color: var(--muted); font-size: 13px; font-weight: 650; }
.mp.invalid .mp-title { color: var(--danger); }
.mp-switch { display: inline-flex; padding: 3px; gap: 3px; border: 1px solid var(--line); border-radius: 999px; background: var(--input-bg); }
.mp-tab { display: inline-flex; align-items: center; gap: 6px; height: 30px; padding: 0 12px; border: 0; border-radius: 999px; background: transparent; color: var(--muted); font: inherit; font-size: 12.5px; font-weight: 700; cursor: pointer; transition: background var(--dur-fast), color var(--dur-fast); }
.mp-tab:hover { color: var(--text); }
.mp-tab.active { background: var(--accent-soft); color: var(--accent-text); box-shadow: inset 0 0 0 1px var(--accent); }
.mp-tab.invalid { color: var(--danger); box-shadow: inset 0 0 0 1px var(--danger); }
.mp-tab em { color: var(--muted-2); font-size: 11px; font-style: normal; font-weight: 600; }
.mp-tab b { min-width: 18px; padding: 1px 5px; border-radius: 999px; background: color-mix(in srgb, currentColor 14%, transparent); font-size: 11px; text-align: center; font-variant-numeric: tabular-nums; }
.mp-tab:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.mp-hint, .mp-empty { margin: 0; color: var(--muted); font-size: 12px; }
.mp-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(104px, 1fr)); gap: 10px; margin: 0; padding: 0; list-style: none; }
.mp-grid.video { grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); }
.mp-item { position: relative; display: grid; gap: 4px; min-width: 0; }
.mp-item.busy { opacity: .5; pointer-events: none; }
.mp-item img, .mp-item video { width: 100%; aspect-ratio: 1; border: 1px solid var(--line); border-radius: 10px; background: var(--panel-3); object-fit: cover; }
.mp-grid.video .mp-item video { aspect-ratio: 16 / 9; object-fit: contain; background: #000; }
.mp-badge { position: absolute; inset-block-start: 6px; inset-inline-start: 6px; padding: 2px 7px; border-radius: 999px; background: color-mix(in srgb, var(--panel) 88%, transparent); color: var(--muted); font-size: 10.5px; font-weight: 750; pointer-events: none; backdrop-filter: blur(4px); }
.mp-badge.cover { background: var(--accent); color: var(--accent-contrast, #fff); }
.mp-remove { position: absolute; inset-block-start: 6px; inset-inline-end: 6px; display: grid; place-items: center; width: 28px; height: 28px; border: 1px solid color-mix(in srgb, var(--danger) 40%, var(--line)); border-radius: 8px; background: color-mix(in srgb, var(--panel) 90%, transparent); color: var(--danger); cursor: pointer; backdrop-filter: blur(4px); }
.mp-remove:hover:not(:disabled) { background: var(--danger); color: #fff; }
.mp-remove:focus-visible { outline: 2px solid var(--danger); outline-offset: 1px; }
.mp-name { overflow: hidden; color: var(--muted); font-size: 11.5px; text-overflow: ellipsis; white-space: nowrap; }
.mp-add-cell { display: grid; }
.mp-add { position: relative; display: grid; place-content: center; justify-items: center; gap: 4px; min-height: 104px; padding: 8px; border: 1px dashed var(--line-strong); border-radius: 10px; color: var(--accent-text); font-size: 12.5px; font-weight: 700; text-align: center; cursor: pointer; transition: border-color var(--dur-fast), background var(--dur-fast); }
.mp-add:hover, .mp-add:focus-within { border-color: var(--accent); background: var(--accent-soft); }
.mp-file { position: absolute; inset: 0; opacity: 0; cursor: pointer; }
.mp-error { display: flex; align-items: flex-start; gap: 5px; color: var(--danger); font-size: 12.5px; font-weight: 650; }
</style>
