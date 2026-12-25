<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Eye, EyeOff, LoaderCircle, Lock, Maximize2, Phone, Plus, Trash2, Video, X } from '@lucide/vue'
import { useAppPreferences } from '../composables/useAppPreferences'
import { useConfirm } from '../composables/useConfirm'
import { useAutosave } from '../composables/useAutosave'
import { useCallRooms, type CallRoomSummary } from '../composables/useCallRooms'
import { useFieldErrors } from '../composables/useFieldErrors'

const { t, intlLocale } = useAppPreferences()
const { confirm } = useConfirm()
const calls = useCallRooms()
const creating = ref(false)
const createForm = ref({ name: '', kind: 'video' as 'voice' | 'video', password: '' })
// The room name and type survive a page refresh (auto-save). Passwords are never stored on the device.
useAutosave('callRooms.create', () => ({ name: createForm.value.name, kind: createForm.value.kind }), saved => {
  createForm.value.name = typeof saved.name === 'string' ? saved.name : ''
  createForm.value.kind = saved.kind === 'voice' ? 'voice' : 'video'
})
const showPassword = ref(false)
const openRoomId = ref('')
const joinPassword = ref('')
const busy = ref(false)
const error = ref('') // about no form: closing a room
const createErrors = useFieldErrors(() => {
  const { name, password } = createForm.value
  return {
    name: [name, t(!name.trim() ? 'invRequired' : name.trim().length < 2 ? 'nameShort' : '')],
    password: [password, t(!password ? 'invRequired' : password.length < 4 ? 'roomPasswordShort' : '')],
  }
})
const joinErrors = useFieldErrors(() => ({ password: [joinPassword.value, t(joinPassword.value ? '' : 'invRequired')] }))
const problem = computed(() => error.value || createErrors.rest() || joinErrors.rest())
const notice = ref('')
const secure = ref(true)

const sortedRooms = computed(() => calls.rooms.value)
const formatNumber = (value: number) => value.toLocaleString(intlLocale.value)

function friendlyError(cause: unknown, fallback: string) {
  if (cause instanceof DOMException && ['NotAllowedError', 'SecurityError'].includes(cause.name)) return t('callMediaDenied')
  if (cause instanceof Error && cause.message === 'media-unavailable') return t('callHttpsRequired')
  const message = cause instanceof Error ? cause.message : ''
  // Translate the server's known call errors; anything else is shown as sent.
  const known: Array<[string, string]> = [
    ['Wrong room password', 'callWrongPassword'], ['Too many wrong passwords', 'callTooManyAttempts'],
    ['This room is full', 'callRoomFull'], ['no longer exists', 'callRoomGone'],
  ]
  const match = known.find(([text]) => message.includes(text))
  return match ? t(match[1]) : message || fallback
}

function toggleCreate() {
  creating.value = !creating.value
  error.value = ''
  createErrors.reset()
}

function toggleRoom(room: CallRoomSummary) {
  error.value = ''
  joinErrors.reset()
  joinPassword.value = ''
  openRoomId.value = openRoomId.value === room.id ? '' : room.id
}

async function submitCreate() {
  if (busy.value || !createErrors.check()) return
  error.value = ''
  busy.value = true
  try {
    const room = await calls.createRoom({ ...createForm.value, name: createForm.value.name.trim() })
    const password = createForm.value.password
    creating.value = false
    createErrors.reset()
    createForm.value = { name: '', kind: createForm.value.kind, password: '' }
    // The creator joins straight away with the password just chosen.
    const joined = await calls.joinRoom(room, password)
    notice.value = joined?.cameraMissing ? t('callNoCamera') : ''
  } catch (cause) {
    const text = friendlyError(cause, t('callCreateFailed'))
    if (creating.value) createErrors.refuse(new Error(text), text)
    else error.value = text // the room is there: joining it failed
  } finally {
    busy.value = false
  }
}

async function submitJoin(room: CallRoomSummary) {
  if (busy.value || !joinErrors.check()) return
  error.value = ''
  busy.value = true
  try {
    const joined = await calls.joinRoom(room, joinPassword.value)
    notice.value = joined?.cameraMissing ? t('callNoCamera') : ''
    openRoomId.value = ''
    joinPassword.value = ''
    joinErrors.reset()
  } catch (cause) {
    const text = friendlyError(cause, t('callJoinFailed'))
    joinErrors.refuse(new Error(text), text)
  } finally {
    busy.value = false
  }
}

async function closeRoom(room: CallRoomSummary) {
  if (!await confirm({ title: t('confirmCloseTitle'), message: t('callConfirmClose'), confirmLabel: t('confirmCloseAction') })) return
  error.value = ''
  try { await calls.closeRoom(room.id) } catch (cause) { error.value = friendlyError(cause, t('callJoinFailed')) }
}

onMounted(() => {
  secure.value = window.isSecureContext && !!navigator.mediaDevices?.getUserMedia
  calls.retain()
})
onBeforeUnmount(() => calls.release())
</script>

<template>
  <div class="call-rooms">
    <div class="call-rooms-head">
      <strong>{{ t('callRooms') }}</strong>
      <button type="button" class="call-new" :aria-expanded="creating" @click="toggleCreate">
        <X v-if="creating" :size="15" /><Plus v-else :size="15" />{{ creating ? t('cancel') : t('callNewRoom') }}
      </button>
    </div>

    <p v-if="!secure" class="call-warning">{{ t('callHttpsRequired') }}</p>

    <CollapseTransition>
    <form v-if="creating" class="call-form" novalidate @submit.prevent="submitCreate" @focusout="createErrors.leave">
      <div class="call-item"><label><span>{{ t('callRoomName') }}</span><input v-model="createForm.name" v-bind="createErrors.field('name')" required maxlength="80" :placeholder="t('callRoomNamePlaceholder')"></label><FieldError :errors="createErrors" name="name" /></div>
      <div class="call-kind" role="radiogroup" :aria-label="t('callRoomType')">
        <button type="button" role="radio" :aria-checked="createForm.kind === 'voice'" :class="{ active: createForm.kind === 'voice' }" @click="createForm.kind = 'voice'"><Phone :size="15" />{{ t('callVoice') }}</button>
        <button type="button" role="radio" :aria-checked="createForm.kind === 'video'" :class="{ active: createForm.kind === 'video' }" @click="createForm.kind = 'video'"><Video :size="15" />{{ t('callVideo') }}</button>
      </div>
      <div class="call-item"><label>
        <span>{{ t('callPassword') }}</span>
        <span class="call-password">
          <input v-model="createForm.password" v-bind="createErrors.field('password')" :type="showPassword ? 'text' : 'password'" dir="ltr" required maxlength="128" autocomplete="new-password">
          <button type="button" :aria-label="showPassword ? t('callHidePassword') : t('callShowPassword')" @click="showPassword = !showPassword"><EyeOff v-if="showPassword" :size="15" /><Eye v-else :size="15" /></button>
        </span>
      </label>
        <FieldError :errors="createErrors" name="password" />
        <small>{{ t('callPasswordHint') }}</small></div>
      <button type="submit" class="call-primary" :disabled="busy || !secure">
        <LoaderCircle v-if="busy" class="spin" :size="15" />{{ t('callCreateAndJoin') }}
      </button>
    </form>
    </CollapseTransition>

    <p v-if="problem" class="call-error" role="alert">{{ problem }}</p>
    <p v-if="notice" class="call-notice" role="status">{{ notice }}</p>

    <div class="call-list">
      <p v-if="!calls.connected.value && !sortedRooms.length" class="call-empty"><LoaderCircle class="spin" :size="16" />{{ t('chatConnecting') }}</p>
      <p v-else-if="!sortedRooms.length" class="call-empty">{{ t('callNoRooms') }}</p>
      <article v-for="room in sortedRooms" :key="room.id" :class="['call-room', { open: openRoomId === room.id, live: calls.activeRoom.value?.id === room.id }]">
        <button type="button" class="call-room-row" :aria-expanded="openRoomId === room.id" @click="toggleRoom(room)">
          <span :class="['call-room-icon', room.kind]"><Video v-if="room.kind === 'video'" :size="17" /><Phone v-else :size="17" /></span>
          <span class="call-room-copy">
            <strong>{{ room.name }}</strong>
            <small>{{ formatNumber(room.participant_count) }}/{{ formatNumber(room.max_participants) }} · {{ room.kind === 'video' ? t('callVideo') : t('callVoice') }}<template v-if="room.created_by_email"> · {{ room.created_by_email.split('@')[0] }}</template></small>
          </span>
          <span v-if="calls.activeRoom.value?.id === room.id" class="call-live-badge">{{ t('callInCall') }}</span>
          <Lock v-else :size="14" class="call-lock" />
        </button>
        <CollapseTransition>
        <div v-if="openRoomId === room.id" class="call-room-actions">
          <button v-if="calls.activeRoom.value?.id === room.id" type="button" class="call-primary" @click="calls.expanded.value = true"><Maximize2 :size="15" />{{ t('callOpen') }}</button>
          <form v-else class="call-join" novalidate @submit.prevent="submitJoin(room)">
            <input v-model="joinPassword" v-bind="joinErrors.field('password')" type="password" dir="ltr" required :placeholder="t('callPassword')" :aria-label="t('callPassword')" autocomplete="off">
            <button type="submit" class="call-primary" :disabled="busy || !secure || room.participant_count >= room.max_participants">
              <LoaderCircle v-if="busy" class="spin" :size="15" />{{ room.participant_count >= room.max_participants ? t('callFull') : t('callJoin') }}
            </button>
            <FieldError :errors="joinErrors" name="password" />
          </form>
          <button v-if="room.can_close" type="button" class="call-close" @click="closeRoom(room)"><Trash2 :size="14" />{{ t('callClose') }}</button>
        </div>
        </CollapseTransition>
      </article>
    </div>
  </div>
</template>

<style scoped>
.call-rooms { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 8px; padding: 0 10px 10px; overflow: auto; }
.call-rooms-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 2px 4px; }
.call-rooms-head strong { font-size: 13px; color: var(--muted); }
.call-new { display: inline-flex; align-items: center; gap: 5px; height: 30px; padding-inline: 10px; border: 1px solid var(--accent-border); border-radius: 9px; background: var(--accent-soft); color: var(--accent-text); font: inherit; font-size: 12.5px; font-weight: 700; cursor: pointer; }
.call-form { display: grid; gap: 10px; padding: 12px; border: 1px solid var(--line); border-radius: 12px; background: var(--panel-2); }
.call-form :is(label, .call-item) { display: grid; gap: 5px; font-size: 12.5px; font-weight: 650; color: var(--muted); }
.call-form small { font-weight: 500; color: var(--muted-2); line-height: 1.45; }
.call-form input, .call-join input { width: 100%; height: 36px; padding-inline: 10px; border: 1px solid var(--line); border-radius: 9px; background: var(--input-bg); color: var(--text); font: inherit; font-size: 13.5px; }
.call-password { position: relative; display: block; }
.call-password input { padding-inline-end: 36px; }
.call-password button { position: absolute; inset-block: 0; inset-inline-end: 4px; border: 0; background: transparent; color: var(--muted); cursor: pointer; display: grid; place-items: center; width: 30px; }
.call-kind { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
.call-kind button { display: inline-flex; align-items: center; justify-content: center; gap: 6px; height: 34px; border: 1px solid var(--line); border-radius: 9px; background: var(--panel); color: var(--muted); font: inherit; font-size: 13px; font-weight: 650; cursor: pointer; }
.call-kind button.active { border-color: var(--accent); background: var(--accent-soft); color: var(--accent-text); }
.call-primary { display: inline-flex; align-items: center; justify-content: center; gap: 6px; height: 36px; padding-inline: 12px; border: 1px solid var(--accent-dark); border-radius: 9px; background: var(--accent); color: var(--accent-contrast); font: inherit; font-size: 13px; font-weight: 700; cursor: pointer; white-space: nowrap; }
.call-primary:disabled { opacity: .5; cursor: not-allowed; }
.call-error, .call-notice, .call-warning { margin: 0; padding: 8px 10px; border-radius: 9px; font-size: 12.5px; line-height: 1.45; }
.call-error { color: var(--danger); background: var(--danger-soft); }
.call-notice { color: var(--accent-text); background: var(--accent-soft); }
.call-warning { color: var(--warning); background: var(--warning-soft); }
.call-list { display: grid; gap: 4px; }
.call-empty { display: flex; align-items: center; justify-content: center; gap: 8px; margin: 0; padding: 22px 8px; color: var(--muted-2); font-size: 13.5px; text-align: center; line-height: 1.5; }
.call-room { border-radius: 11px; }
.call-room.open { background: var(--panel-2); }
.call-room.live .call-room-icon { box-shadow: 0 0 0 2px var(--success); }
.call-room-row { width: 100%; display: flex; align-items: center; gap: 10px; padding: 9px 8px; border: 0; border-radius: 11px; background: transparent; color: inherit; font: inherit; text-align: start; cursor: pointer; }
.call-room-row:hover { background: var(--panel-2); }
.call-room-icon { width: 36px; height: 36px; flex: none; display: grid; place-items: center; border-radius: 12px; background: var(--accent-soft); color: var(--accent-text); }
.call-room-icon.voice { background: color-mix(in srgb, var(--chart-2) 16%, var(--panel)); color: var(--chart-2); }
.call-room-copy { flex: 1; min-width: 0; display: grid; gap: 3px; }
.call-room-copy strong, .call-room-copy small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.call-room-copy strong { font-size: 13.5px; color: var(--text); }
.call-room-copy small { font-size: 12px; color: var(--muted-2); }
.call-lock { color: var(--muted-2); flex: none; }
.call-live-badge { flex: none; padding: 2px 8px; border-radius: 99px; background: var(--success-soft); color: var(--success); font-size: 11px; font-weight: 750; }
.call-room-actions { display: grid; gap: 8px; padding: 2px 8px 10px; }
.call-join { display: flex; flex-wrap: wrap; gap: 6px; }
.call-join .field-error { flex-basis: 100%; }
.call-join input { flex: 1; min-width: 0; }
.call-close { display: inline-flex; align-items: center; gap: 6px; width: fit-content; border: 0; background: transparent; color: var(--danger); font: inherit; font-size: 12.5px; font-weight: 650; cursor: pointer; padding: 2px 0; }
.spin { animation: call-spin 1s linear infinite; }
@keyframes call-spin { to { transform: rotate(360deg); } }
</style>
