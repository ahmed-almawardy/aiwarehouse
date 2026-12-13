<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { LoaderCircle, Maximize2, Mic, MicOff, Minimize2, Phone, PhoneOff, Video, VideoOff } from '@lucide/vue'
import { useAppPreferences } from '../composables/useAppPreferences'
import { useCallRooms } from '../composables/useCallRooms'

const { t, direction } = useAppPreferences()
const calls = useCallRooms()
const toast = ref('')
let toastTimer: ReturnType<typeof setTimeout> | undefined

interface Tile { key: string; label: string; stream: MediaStream | null; audio: boolean; video: boolean; self: boolean; state: string }

const isVideoRoom = computed(() => calls.activeRoom.value?.kind === 'video')
const tiles = computed<Tile[]>(() => {
  const me = calls.participants.value.find(item => item.peer_id === calls.myPeerId.value)
  const self: Tile = {
    key: 'self', label: t('callYou'), stream: calls.localStream.value, audio: calls.micOn.value,
    video: isVideoRoom.value && calls.camOn.value, self: true, state: 'connected',
  }
  const remote = calls.others.value.map(item => ({
    key: item.peer_id, label: item.email.split('@')[0] || item.email, stream: calls.remoteStreams.value.get(item.peer_id) || null,
    audio: item.audio_enabled, video: isVideoRoom.value && item.video_enabled, self: false,
    state: calls.peerStates.value[item.peer_id] || 'new',
  }))
  return me || calls.inCall.value ? [self, ...remote] : remote
})
const remoteAudio = computed(() => calls.others.value
  .map(item => ({ key: item.peer_id, stream: calls.remoteStreams.value.get(item.peer_id) || null }))
  .filter(item => item.stream))

function bindStream(element: unknown, stream: MediaStream | null) {
  const media = element as HTMLMediaElement | null
  if (media && media.srcObject !== stream) media.srcObject = stream
}
const initials = (label: string) => label.slice(0, 2).toUpperCase()

watch(calls.endReason, reason => {
  if (reason !== 'closed' && reason !== 'removed') return
  toast.value = reason === 'closed' ? t('callEndedClosed') : t('callEndedRemoved')
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => { toast.value = '' }, 6000)
})
onBeforeUnmount(() => clearTimeout(toastTimer))
</script>

<template>
  <Teleport to="body">
    <div v-if="calls.inCall.value" :class="['call-dock', { expanded: calls.expanded.value }]" :dir="direction" role="region" :aria-label="calls.activeRoom.value?.name">
      <!-- Remote audio keeps playing in both layouts; video elements below are always muted. -->
      <audio v-for="item in remoteAudio" :key="`a-${item.key}`" :ref="el => bindStream(el, item.stream)" autoplay class="call-hidden-audio" />

      <header class="call-dock-head">
        <span :class="['call-dock-icon', calls.activeRoom.value?.kind]"><Video v-if="isVideoRoom" :size="16" /><Phone v-else :size="16" /></span>
        <span class="call-dock-title">
          <strong>{{ calls.activeRoom.value?.name }}</strong>
          <small>
            <template v-if="calls.reconnecting.value"><LoaderCircle class="spin" :size="12" /> {{ t('callReconnecting') }}</template>
            <template v-else>{{ calls.participants.value.length }}/{{ calls.activeRoom.value?.max_participants }} {{ t('callParticipants') }}</template>
          </small>
        </span>
        <button type="button" class="call-icon-button" :aria-label="calls.expanded.value ? t('callMinimize') : t('callExpand')" @click="calls.expanded.value = !calls.expanded.value">
          <Minimize2 v-if="calls.expanded.value" :size="16" /><Maximize2 v-else :size="16" />
        </button>
      </header>

      <CollapseTransition>
      <div v-if="calls.expanded.value" :class="['call-grid', `count-${Math.min(tiles.length, 6)}`]">
        <figure v-for="tile in tiles" :key="tile.key" :class="['call-tile', { self: tile.self, 'no-video': !tile.video }]">
          <video v-if="isVideoRoom && tile.stream" v-show="tile.video" :ref="el => bindStream(el, tile.stream)" autoplay playsinline muted :class="{ mirror: tile.self }" />
          <div v-if="!tile.video" class="call-avatar"><span>{{ initials(tile.label) }}</span></div>
          <figcaption>
            <MicOff v-if="!tile.audio" :size="13" class="call-muted" />
            <span>{{ tile.label }}</span>
          </figcaption>
          <span v-if="!tile.self && tile.state !== 'connected'" class="call-tile-state"><LoaderCircle class="spin" :size="13" />{{ t('callConnectingPeer') }}</span>
        </figure>
        <p v-if="tiles.length === 1" class="call-waiting">{{ t('callWaiting') }}</p>
      </div>
      </CollapseTransition>

      <footer class="call-controls">
        <button type="button" :class="['call-control', { off: !calls.micOn.value }]" :aria-pressed="!calls.micOn.value" :title="calls.micOn.value ? t('callMute') : t('callUnmute')" @click="calls.toggleMic()">
          <Mic v-if="calls.micOn.value" :size="18" /><MicOff v-else :size="18" />
        </button>
        <button v-if="isVideoRoom" type="button" :class="['call-control', { off: !calls.camOn.value }]" :aria-pressed="!calls.camOn.value" :disabled="!calls.localStream.value?.getVideoTracks().length" :title="calls.camOn.value ? t('callCameraOff') : t('callCameraOn')" @click="calls.toggleCamera()">
          <Video v-if="calls.camOn.value" :size="18" /><VideoOff v-else :size="18" />
        </button>
        <button type="button" class="call-control leave" :title="t('callLeave')" @click="calls.leaveCall()">
          <PhoneOff :size="18" /><span>{{ t('callLeave') }}</span>
        </button>
      </footer>
    </div>
    <p v-if="toast && !calls.inCall.value" class="call-toast" role="status">{{ toast }}</p>
  </Teleport>
</template>

<style scoped>
.call-dock { position: fixed; z-index: 260; inset-block-end: 20px; inset-inline-end: 20px; width: 300px; display: flex; flex-direction: column; border: 1px solid var(--line-strong); border-radius: var(--radius-xl); background: var(--panel); color: var(--text); box-shadow: var(--shadow), 0 24px 70px rgba(0, 0, 0, .35); overflow: hidden; font-family: var(--font-sans); animation: call-pop var(--dur-base) var(--ease-out); }
.call-dock.expanded { inset: 24px; width: auto; margin: auto; max-width: 1180px; max-height: 760px; background: #0b0d12; color: #f3f4f6; border-color: rgba(255, 255, 255, .08); }
.call-hidden-audio { display: none; }
.call-dock-head { display: flex; align-items: center; gap: 10px; padding: 12px 14px; border-bottom: 1px solid var(--line); }
.call-dock.expanded .call-dock-head { border-color: rgba(255, 255, 255, .08); }
.call-dock-icon { width: 32px; height: 32px; flex: none; display: grid; place-items: center; border-radius: 10px; background: var(--accent-soft); color: var(--accent-text); }
.call-dock-title { flex: 1; min-width: 0; display: grid; gap: 2px; }
.call-dock-title strong { font-size: 14px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.call-dock-title small { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; opacity: .7; }
.call-icon-button { width: 32px; height: 32px; display: grid; place-items: center; border: 0; border-radius: 9px; background: color-mix(in srgb, currentColor 10%, transparent); color: inherit; cursor: pointer; }
.call-grid { flex: 1; min-height: 0; display: grid; gap: 10px; padding: 12px; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); grid-auto-rows: minmax(0, 1fr); position: relative; }
.call-grid.count-1 { grid-template-columns: 1fr; }
.call-grid.count-2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.call-tile { position: relative; margin: 0; min-height: 150px; border-radius: 16px; overflow: hidden; background: #161a22; display: grid; place-items: center; }
.call-tile video { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
.call-tile video.mirror { transform: scaleX(-1); }
.call-avatar { width: 84px; height: 84px; border-radius: 50%; display: grid; place-items: center; background: linear-gradient(135deg, var(--accent), var(--chart-3)); color: #0b0d12; font-size: 28px; font-weight: 800; }
.call-tile figcaption { position: absolute; inset-block-end: 10px; inset-inline-start: 10px; display: inline-flex; align-items: center; gap: 6px; max-width: calc(100% - 20px); padding: 4px 10px; border-radius: 99px; background: rgba(0, 0, 0, .55); color: #fff; font-size: 12.5px; font-weight: 650; backdrop-filter: blur(6px); }
.call-tile figcaption span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.call-muted { color: #ff8a8a; flex: none; }
.call-tile-state { position: absolute; inset-block-start: 10px; inset-inline-end: 10px; display: inline-flex; align-items: center; gap: 6px; padding: 3px 9px; border-radius: 99px; background: rgba(0, 0, 0, .55); color: #fff; font-size: 11.5px; }
.call-waiting { position: absolute; inset-inline: 0; inset-block-end: 18px; margin: 0; text-align: center; font-size: 13px; opacity: .65; pointer-events: none; }
.call-controls { display: flex; justify-content: center; gap: 10px; padding: 12px; border-top: 1px solid var(--line); }
.call-dock.expanded .call-controls { border-color: rgba(255, 255, 255, .08); padding: 16px; }
.call-control { height: 44px; min-width: 44px; padding-inline: 12px; display: inline-flex; align-items: center; justify-content: center; gap: 8px; border: 0; border-radius: 99px; background: color-mix(in srgb, currentColor 12%, transparent); color: inherit; font: inherit; font-size: 13.5px; font-weight: 700; cursor: pointer; transition: background-color var(--dur-fast) var(--ease-out), transform var(--dur-fast) var(--ease-out); }
.call-control:hover:not(:disabled) { background: color-mix(in srgb, currentColor 20%, transparent); }
.call-control:disabled { opacity: .45; cursor: not-allowed; }
.call-control.off { background: #f8e3e3; color: #b42318; }
.call-control.leave { background: #d92d20; color: #fff; padding-inline: 18px; }
.call-control.leave:hover { background: #b42318; }
.call-dock:not(.expanded) .call-control.leave span { display: none; }
.call-toast { position: fixed; z-index: 260; inset-block-end: 20px; inset-inline-end: 20px; margin: 0; max-width: 340px; padding: 12px 16px; border-radius: 12px; background: var(--ink); color: var(--on-ink); box-shadow: var(--shadow); font-size: 13.5px; }
.spin { animation: call-spin 1s linear infinite; }
@keyframes call-spin { to { transform: rotate(360deg); } }
@keyframes call-pop { from { opacity: 0; transform: translateY(10px) scale(.98); } to { opacity: 1; transform: none; } }
@media (max-width: 640px) {
  .call-dock { inset-inline: 12px; inset-block-end: 12px; width: auto; }
  .call-dock.expanded { inset: 0; border-radius: 0; max-height: none; }
  .call-grid { grid-template-columns: 1fr 1fr; }
  .call-grid.count-1, .call-grid.count-2 { grid-template-columns: 1fr; }
}
</style>
