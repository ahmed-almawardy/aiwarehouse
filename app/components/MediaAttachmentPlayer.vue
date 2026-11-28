<script setup lang="ts">
import { ref, watch } from 'vue'
import { useAppPreferences } from '../composables/useAppPreferences'

const { t } = useAppPreferences()

const props = withDefaults(defineProps<{
  src: string
  title: string
  kind: 'audio' | 'video'
  mimeType: string
}>(), {
  kind: 'video',
  mimeType: '',
})

// Internal chat attachment URLs deliberately do not include filenames or
// extensions. The browser's native media element sniffs the format from the
// response Content-Type, so the URL is passed straight through. `mimeType` is
// kept as a prop for API compatibility and only resets the error state.
const playbackError = ref(false)

watch(() => [props.src, props.mimeType] as const, () => {
  playbackError.value = false
})

function onMediaError() {
  playbackError.value = true
}
</script>

<template>
  <div
    class="media-attachment-player"
    :class="{ 'media-attachment-player--audio': kind === 'audio' }"
    @contextmenu.prevent
  >
    <!-- Video.js skins have no download control. `controlslist="nodownload"`
         is kept on the media element as defense in depth. -->
    <video-player v-if="kind === 'video'" class="media-attachment-player__root" :content-title="title">
      <video-skin>
        <video
          :key="src"
          :src="src"
          crossorigin="use-credentials"
          controlslist="nodownload"
          playsinline
          preload="metadata"
          @error="onMediaError"
        ></video>
      </video-skin>
    </video-player>
    <audio-player v-else class="media-attachment-player__root" :content-title="title">
      <audio-skin>
        <audio
          :key="src"
          :src="src"
          crossorigin="use-credentials"
          controlslist="nodownload"
          preload="metadata"
          @error="onMediaError"
        ></audio>
      </audio-skin>
    </audio-player>
    <p v-if="playbackError" class="media-attachment-player__error" role="status">
      {{ t('chatPlaybackUnavailable') }}
    </p>
  </div>
</template>

<style scoped>
.media-attachment-player {
  width: min(450px, 100%);
  max-width: 100%;
  margin-top: 5px;
  overflow: hidden;
  border: 1px solid var(--line, #e5eaf2);
  border-radius: 10px;
  background: #111827;
}

.media-attachment-player__root {
  display: block;
  width: 100%;
  color-scheme: dark;
}

/* Video.js sets no default box, so give the video skin a 16:9 ratio. */
.media-attachment-player__root video-skin {
  display: block;
  width: 100%;
  aspect-ratio: 16 / 9;
  --media-border-radius: 0;
}

.media-attachment-player--audio .media-attachment-player__root audio-skin {
  display: block;
  width: 100%;
  --media-border-radius: 0;
}

.media-attachment-player__error {
  margin: 0;
  padding: 6px 10px;
  color: #fecaca;
  background: #401d25;
  font-size: 11px;
  line-height: 1.4;
}
</style>
