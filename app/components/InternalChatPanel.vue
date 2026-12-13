<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { AudioLines, FilePlus2, Image as ImageIcon, MessageCircle, Mic, Paperclip, Search, Send, Smile, Square, Users, Video, X } from '@lucide/vue'
import CallRoomsPanel from './CallRoomsPanel.vue'
import { useAppPreferences } from '../composables/useAppPreferences'
import { useAutosave } from '../composables/useAutosave'
import { useInternalChat, type InternalChatConnection, type InternalChatContact, type InternalChatMessage, type InternalChatRoom } from '../composables/useInternalChat'

const props = defineProps<{ open: boolean; currentUserId: string }>()
const emit = defineEmits<{ close: [] }>()
const { t, intlLocale, direction } = useAppPreferences()
const chat = useInternalChat()
const rooms = ref<InternalChatRoom[]>([])
const contacts = ref<InternalChatContact[]>([])
const messages = ref<InternalChatMessage[]>([])
const activeRoomId = ref('')
const activeTab = ref<'chats' | 'people' | 'calls'>('chats')
const search = ref('')
const draft = ref('')
// An unsent message and the contact search survive a page refresh (auto-save); sending clears the draft.
useAutosave('internalChat.composer', () => ({ draft: draft.value, search: search.value }), saved => {
  draft.value = typeof saved.draft === 'string' ? saved.draft : ''
  search.value = typeof saved.search === 'string' ? saved.search : ''
})
const selectedFile = ref<File | null>(null)
const loading = ref(false)
const loadingOlder = ref(false)
const hasMoreMessages = ref(false)
const sending = ref(false)
const error = ref('')
const connected = ref(false)
const emojiOpen = ref(false)
const recording = ref(false)
const unreadByRoom = ref<Record<string, number>>({})
const fileInput = ref<HTMLInputElement | null>(null)
const messageList = ref<HTMLElement | null>(null)
const recorderState = ref<{ recorder: MediaRecorder; stream: MediaStream; chunks: Blob[] } | null>(null)
let socketConnection: InternalChatConnection | null = null
let previewUrl = ''

const activeRoom = computed(() => rooms.value.find(room => room.id === activeRoomId.value) || null)
const filteredContacts = computed(() => {
  const query = search.value.trim().toLowerCase()
  return contacts.value.filter(contact => !query || contact.email.toLowerCase().includes(query) || contact.role.toLowerCase().includes(query))
})
const emojis = ['😀', '😂', '😊', '😍', '👍', '👏', '🙏', '🎉', '❤️', '🔥', '✅', '👋', '🤝', '💯', '🚀', '😎', '🤔', '😢', '🙌', '⭐', '📦', '💡', '🎯', '☕']
const maxAttachmentBytes = 100 * 1024 * 1024

function unreadCount(roomId: string): number {
  return unreadByRoom.value[roomId] ?? 0
}

function apiMedia(path: string) { return chat.attachmentUrl(path) }
function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}
function formatTime(value: string | null) {
  if (!value) return ''
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '' : new Intl.DateTimeFormat(intlLocale.value, { hour: '2-digit', minute: '2-digit' }).format(date)
}
function initials(value: string) {
  const name = value.split('@')[0] ?? value
  return name.slice(0, 2).toUpperCase()
}
function roomPreview(room: InternalChatRoom) {
  if (!room.last_message) return t('chatNoMessages')
  const senderName = room.last_message.sender_email?.split('@')[0] || ''
  const prefix = senderName ? `${senderName}: ` : ''
  return `${prefix}${room.last_message.content || (room.last_message.has_attachment ? t('chatAttachment') : '')}`
}

async function scrollBottom() {
  await nextTick()
  if (messageList.value) messageList.value.scrollTop = messageList.value.scrollHeight
}

async function refreshRooms() {
  if (!socketConnection) throw new Error(t('chatConnecting'))
  const response = await socketConnection.request<{ items: InternalChatRoom[] }>('rooms.list')
  rooms.value = response.items || []
  if (!activeRoomId.value) {
    const general = rooms.value.find(room => room.kind === 'all')
    const firstRoom = general ?? rooms.value[0]
    if (firstRoom) activeRoomId.value = firstRoom.id
  }
}

async function refreshMessages() {
  if (!activeRoomId.value) return
  const roomId = activeRoomId.value
  if (!socketConnection) throw new Error(t('chatConnecting'))
  const response = await socketConnection.request<{ items: InternalChatMessage[] }>('messages.list', { room_id: roomId, limit: 100 })
  const latest = response.items || []
  if (roomId === activeRoomId.value) {
    messages.value = latest
    hasMoreMessages.value = latest.length === 100
    await scrollBottom()
  }
}

async function loadOlderMessages() {
  if (!activeRoomId.value || !messages.value.length || !hasMoreMessages.value || loadingOlder.value) return
  const roomId = activeRoomId.value
  const firstMessage = messages.value[0]
  if (!firstMessage) return
  const firstMessageId = firstMessage.id
  const previousHeight = messageList.value?.scrollHeight || 0
  const previousTop = messageList.value?.scrollTop || 0
  loadingOlder.value = true
  try {
    if (!socketConnection) throw new Error(t('chatConnecting'))
    const response = await socketConnection.request<{ items: InternalChatMessage[] }>('messages.list', { room_id: roomId, before_id: firstMessageId, limit: 100 })
    const older = response.items || []
    if (roomId !== activeRoomId.value) return
    messages.value = [...older, ...messages.value]
    hasMoreMessages.value = older.length === 100
    await nextTick()
    if (messageList.value) messageList.value.scrollTop = messageList.value.scrollHeight - previousHeight + previousTop
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('chatLoadFailed')
  } finally {
    loadingOlder.value = false
  }
}

async function chooseRoom(room: InternalChatRoom) {
  activeRoomId.value = room.id
  unreadByRoom.value[room.id] = 0
  messages.value = []
  error.value = ''
  try { await refreshMessages() }
  catch (cause) { error.value = cause instanceof Error ? cause.message : t('chatLoadFailed') }
}

async function startDirect(contact: InternalChatContact) {
  error.value = ''
  try {
    if (!socketConnection) throw new Error(t('chatConnecting'))
    const room = await socketConnection.request<InternalChatRoom>('rooms.create_direct', { other_user_id: contact.id })
    await refreshRooms()
    const existing = rooms.value.find(item => item.id === room.id)
    await chooseRoom(existing || room)
    activeTab.value = 'chats'
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('chatCouldNotStart')
  }
}

function handleSocketStatus(value: boolean) {
  connected.value = value
  if (value && props.open) {
    // Reload after reconnect so messages sent while the socket was offline are recovered.
    void refreshRooms().then(() => refreshMessages()).catch(() => undefined)
  }
}

function receiveEvent(event: { type?: string; room_id?: string; sender_user_id?: string }) {
  if (event.type !== 'message_created' || !event.room_id) return
  void refreshRooms().catch(() => undefined)
  if (event.room_id === activeRoomId.value) {
    void refreshMessages().catch(cause => { error.value = cause instanceof Error ? cause.message : t('chatLoadFailed') })
  } else if (event.sender_user_id !== props.currentUserId) {
    unreadByRoom.value[event.room_id] = (unreadByRoom.value[event.room_id] || 0) + 1
  }
}

async function initialize() {
  loading.value = true
  error.value = ''
  try {
    // Establish the database-backed event stream before loading message history
    // so messages committed during initial load are not missed.
    socketConnection?.stop()
    socketConnection = chat.connect(receiveEvent, handleSocketStatus)
    if (!socketConnection) throw new Error(t('chatConnecting'))
    const [roomsResponse, loadedContacts] = await Promise.all([
      socketConnection.request<{ items: InternalChatRoom[] }>('rooms.list'),
      socketConnection.request<InternalChatContact[]>('contacts.list'),
    ])
    rooms.value = roomsResponse.items || []
    contacts.value = loadedContacts
    if (!activeRoomId.value || !rooms.value.some(room => room.id === activeRoomId.value)) {
      const general = rooms.value.find(room => room.kind === 'all')
      activeRoomId.value = (general || rooms.value[0])?.id || ''
    }
    if (activeRoomId.value) await refreshMessages()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('chatLoadFailed')
  } finally {
    loading.value = false
  }
}

function setFile(file: File | null) {
  error.value = ''
  if (previewUrl) URL.revokeObjectURL(previewUrl)
  previewUrl = ''
  if (file && file.size > maxAttachmentBytes) {
    error.value = t('chatFileTooLarge')
    selectedFile.value = null
    return
  }
  selectedFile.value = file
  if (file && (file.type.startsWith('image/') || file.type.startsWith('video/') || file.type.startsWith('audio/'))) {
    previewUrl = URL.createObjectURL(file)
  }
}

function onFileSelected(event: Event) {
  const target = event.target as HTMLInputElement
  setFile(target.files?.[0] || null)
  target.value = ''
}

function appendEmoji(emoji: string) {
  draft.value += emoji
  emojiOpen.value = false
}

async function send() {
  if (sending.value || (!draft.value.trim() && !selectedFile.value) || !activeRoomId.value) return
  sending.value = true
  error.value = ''
  const text = draft.value.trim()
  const file = selectedFile.value
  try {
    if (file) {
      // Multipart HTTP is used for binary payloads so the server can stream and
      // enforce the 100 MiB per-file limit. The DB trigger publishes the WS event.
      const message = await chat.uploadMessage(activeRoomId.value, text, file)
      if (!messages.value.some(item => item.id === message.id)) messages.value.push(message)
      await refreshRooms()
      await scrollBottom()
    } else {
      if (!socketConnection) throw new Error(t('chatConnecting'))
      await socketConnection.sendTextMessage(activeRoomId.value, text)
    }
    draft.value = ''
    setFile(null)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('chatSendFailed')
  } finally {
    sending.value = false
  }
}

function onComposerKeydown(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    void send()
  }
}

async function startRecording() {
  error.value = ''
  try {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      throw new Error(t('chatAudioUnsupported'))
    }
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    const options: MediaRecorderOptions = {}
    if (MediaRecorder.isTypeSupported('audio/webm;codecs=opus')) options.mimeType = 'audio/webm;codecs=opus'
    const recorder = new MediaRecorder(stream, options)
    const chunks: Blob[] = []
    recorder.ondataavailable = event => { if (event.data.size) chunks.push(event.data) }
    recorder.onstop = () => {
      const blob = new Blob(chunks, { type: recorder.mimeType || 'audio/webm' })
      const extension = blob.type.includes('ogg') ? 'ogg' : blob.type.includes('mp4') ? 'm4a' : 'webm'
      setFile(new File([blob], `voice-message-${Date.now()}.${extension}`, { type: blob.type }))
      stream.getTracks().forEach(track => track.stop())
      recorderState.value = null
      recording.value = false
    }
    recorderState.value = { recorder, stream, chunks }
    recorder.start(250)
    recording.value = true
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('chatAudioUnsupported')
  }
}

function stopRecording() {
  if (recorderState.value?.recorder.state === 'recording') recorderState.value.recorder.stop()
}

watch(() => props.open, async value => {
  if (value) await initialize()
  else {
    socketConnection?.stop()
    socketConnection = null
    connected.value = false
    if (recorderState.value?.recorder.state === 'recording') stopRecording()
  }
})

onBeforeUnmount(() => {
  socketConnection?.stop()
  if (recorderState.value?.recorder.state === 'recording') recorderState.value.recorder.stop()
  recorderState.value?.stream.getTracks().forEach(track => track.stop())
  if (previewUrl) URL.revokeObjectURL(previewUrl)
})
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="internal-chat-overlay" @click.self="emit('close')">
      <section class="internal-chat-panel" role="dialog" aria-modal="true" aria-labelledby="internal-chat-title" :dir="direction">
        <header class="internal-chat-header">
          <div class="internal-chat-heading-icon"><MessageCircle :size="22" /></div>
          <div class="internal-chat-heading-copy"><h2 id="internal-chat-title">{{ t('chatTitle') }}</h2><p>{{ t('chatSubtitle') }}</p></div>
          <span :class="['internal-chat-live', { connected }]"><i />{{ connected ? t('chatConnected') : t('chatConnecting') }}</span>
          <button class="internal-chat-close" type="button" :aria-label="t('close')" @click="emit('close')"><X :size="20" /></button>
        </header>

        <div :class="['internal-chat-body', { 'calls-mode': activeTab === 'calls' }]">
          <aside class="internal-chat-sidebar">
            <div class="internal-chat-tabs">
              <button :class="{ active: activeTab === 'chats' }" @click="activeTab = 'chats'">{{ t('chatConversations') }}</button>
              <button :class="{ active: activeTab === 'people' }" @click="activeTab = 'people'">{{ t('chatPeople') }}</button>
              <button :class="{ active: activeTab === 'calls' }" @click="activeTab = 'calls'">{{ t('callsTab') }}</button>
            </div>
            <label v-if="activeTab !== 'calls'" class="internal-chat-search"><Search :size="15" /><input v-model="search" :placeholder="activeTab === 'people' ? t('chatSearchPeople') : t('chatSearchChats')" /></label>

            <div v-if="activeTab === 'chats'" class="internal-chat-room-list">
              <button v-for="room in rooms.filter(item => !search || item.title.toLowerCase().includes(search.toLowerCase()))" :key="room.id" :class="['internal-chat-room', { selected: activeRoomId === room.id }]" @click="chooseRoom(room)">
                <span class="internal-chat-avatar" :class="{ team: room.kind === 'all' }"><Users v-if="room.kind === 'all'" :size="18" /><template v-else>{{ initials(room.title) }}</template></span>
                <span class="internal-chat-room-copy"><strong>{{ room.kind === 'all' ? t('chatAllUsers') : room.title }}</strong><small>{{ roomPreview(room) }}</small></span>
                <span v-if="unreadCount(room.id) > 0" class="internal-chat-unread">{{ unreadCount(room.id) > 99 ? '99+' : unreadCount(room.id) }}</span>
              </button>
              <p v-if="!rooms.length && !loading" class="internal-chat-empty">{{ t('chatNoConversations') }}</p>
            </div>

            <div v-else-if="activeTab === 'people'" class="internal-chat-room-list">
              <button v-for="contact in filteredContacts" :key="contact.id" class="internal-chat-room" @click="startDirect(contact)">
                <span class="internal-chat-avatar">{{ initials(contact.email) }}</span>
                <span class="internal-chat-room-copy"><strong>{{ contact.email }}</strong><small>{{ t(contact.role) }}</small></span>
                <MessageCircle :size="16" class="internal-chat-contact-action" />
              </button>
              <p v-if="!filteredContacts.length" class="internal-chat-empty">{{ t('chatNoPeople') }}</p>
            </div>
            <CallRoomsPanel v-else />
            <p class="internal-chat-sidebar-note">{{ activeTab === 'calls' ? t('callPrivateNote') : t('chatPrivateNote') }}</p>
          </aside>

          <section class="internal-chat-conversation">
            <header v-if="activeRoom" class="internal-chat-room-header">
              <span class="internal-chat-avatar" :class="{ team: activeRoom.kind === 'all' }"><Users v-if="activeRoom.kind === 'all'" :size="18" /><template v-else>{{ initials(activeRoom.title) }}</template></span>
              <div><strong>{{ activeRoom.kind === 'all' ? t('chatAllUsers') : activeRoom.title }}</strong><small>{{ activeRoom.kind === 'all' ? t('chatEveryoneCanJoin') : t('chatDirectOnly') }}</small></div>
            </header>
            <div ref="messageList" class="internal-chat-messages">
              <button v-if="hasMoreMessages && !loading" type="button" class="internal-chat-load-older" :disabled="loadingOlder" @click="loadOlderMessages">{{ loadingOlder ? t('loading') : t('chatLoadOlder') }}</button>
              <div v-if="loading" class="internal-chat-state">{{ t('loading') }}</div>
              <div v-else-if="!messages.length" class="internal-chat-state"><MessageCircle :size="30" /><strong>{{ t('chatStartConversation') }}</strong><span>{{ t('chatSendFirstMessage') }}</span></div>
              <article v-for="message in messages" :key="message.id" :class="['internal-chat-message', { mine: message.sender_user_id === currentUserId }]">
                <span v-if="message.sender_user_id !== currentUserId" class="internal-chat-message-avatar">{{ initials(message.sender_email) }}</span>
                <div class="internal-chat-message-body">
                  <div class="internal-chat-message-meta"><strong>{{ message.sender_user_id === currentUserId ? t('chatYou') : message.sender_email }}</strong><time>{{ formatTime(message.created_at) }}</time></div>
                  <div class="internal-chat-bubble">
                    <p v-if="message.content" class="internal-chat-message-text">{{ message.content }}</p>
                    <template v-if="message.attachment">
                      <img v-if="message.attachment.content_type.startsWith('image/')" class="internal-chat-image" :src="apiMedia(message.attachment.url)" :alt="message.attachment.filename" crossorigin="use-credentials" loading="lazy" />
                      <video v-else-if="message.attachment.content_type.startsWith('video/')" class="internal-chat-video" :src="apiMedia(message.attachment.url)" crossorigin="use-credentials" controls controlsList="nodownload"  @contextmenu.prevent  preload="metadata" />
                      <audio v-else-if="message.attachment.content_type.startsWith('audio/')" class="w-full"   :src="apiMedia(message.attachment.url)" crossorigin="use-credentials" controls preload="metadata"   controlsList="nodownload"  @contextmenu.prevent />
                      <a v-else class="internal-chat-file" :href="apiMedia(message.attachment.url)" target="_blank" rel="noopener"><Paperclip :size="16" /><span>{{ message.attachment.filename }}</span><small>{{ formatBytes(message.attachment.size_bytes) }}</small></a>
                    </template>
                  </div>
                </div>
              </article>
            </div>

            <p v-if="error" class="internal-chat-error" role="alert">{{ error }}</p>
            <div v-if="selectedFile" class="internal-chat-file-preview">
              <span><ImageIcon v-if="selectedFile.type.startsWith('image/')" :size="17" /><Video v-else-if="selectedFile.type.startsWith('video/')" :size="17" /><AudioLines v-else-if="selectedFile.type.startsWith('audio/')" :size="17" /><Paperclip v-else :size="17" /></span>
              <span class="internal-chat-file-preview-copy"><strong>{{ selectedFile.name }}</strong><small>{{ formatBytes(selectedFile.size) }}</small></span>
              <button type="button" :aria-label="t('chatRemoveAttachment')" @click="setFile(null)"><X :size="16" /></button>
            </div>
            <div class="internal-chat-composer-wrap">
              <div class="internal-chat-composer-tools">
                <div class="internal-chat-emoji-wrap">
                  <button type="button" class="chat-tool-button" :aria-label="t('chatEmoji')" @click="emojiOpen = !emojiOpen"><Smile :size="19" /></button>
                  <CollapseTransition cascade-selector="button">
                  <div v-if="emojiOpen" class="internal-chat-emoji-picker"><button v-for="emoji in emojis" :key="emoji" type="button" @click="appendEmoji(emoji)">{{ emoji }}</button></div>
                  </CollapseTransition>
                </div>
                <button type="button" class="chat-tool-button" :aria-label="t('chatAttach')" :title="t('chatAttach')" @click="fileInput?.click()"><FilePlus2 :size="19" /></button>
                <input ref="fileInput" type="file" class="internal-chat-hidden-input" @change="onFileSelected" />
                <button v-if="!recording" type="button" class="chat-tool-button" :aria-label="t('chatRecordAudio')" :title="t('chatRecordAudio')" @click="startRecording"><Mic :size="19" /></button>
                <button v-else type="button" class="chat-tool-button recording" :aria-label="t('chatStopRecording')" @click="stopRecording"><Square :size="17" /></button>
                <span v-if="recording" class="internal-chat-recording-label">{{ t('chatRecording') }}</span>
                <small v-else class="internal-chat-size-hint">{{ t('chatAttachmentLimit') }}</small>
              </div>
              <div class="internal-chat-composer">
                <textarea v-model="draft" :placeholder="t('chatWriteMessage')" rows="2" @keydown="onComposerKeydown" />
                <button type="button" class="internal-chat-send" :disabled="sending || (!draft.trim() && !selectedFile)" :aria-label="t('send')" @click="send"><Send :size="18" /></button>
              </div>
              <small class="internal-chat-enter-hint">{{ t('chatEnterHint') }}</small>
            </div>
          </section>
        </div>
      </section>
    </div>
  </Teleport>
</template>

<style scoped>
.internal-chat-overlay{position:fixed;inset:0;z-index:200;background:color-mix(in srgb, var(--ink) 66%, transparent);backdrop-filter:blur(5px);display:grid;place-items:center;padding:22px}.internal-chat-panel{width:min(1120px,100%);height:min(790px,calc(100dvh - 44px));background:var(--panel-2);border:1px solid var(--line);border-radius:20px;box-shadow:0 28px 90px #08152b55;display:flex;flex-direction:column;overflow:hidden;color:var(--text);font-family:var(--font-sans)}.internal-chat-header{height:76px;flex-shrink:0;background:var(--panel);border-bottom:1px solid var(--line);display:flex;align-items:center;gap:12px;padding:0 20px}.internal-chat-heading-icon{width:40px;height:40px;border-radius:13px;background:var(--accent-soft);color:var(--accent-text);display:grid;place-items:center}.internal-chat-heading-copy{flex:1}.internal-chat-heading-copy h2{font-size:18px;margin:0;font-weight:800}.internal-chat-heading-copy p{font-size:14px;color:var(--muted);margin:4px 0 0}.internal-chat-live{display:flex;align-items:center;gap:7px;color:var(--warning);font-size:13px;font-weight:750}.internal-chat-live i{width:7px;height:7px;background:color-mix(in srgb, var(--warning) 60%, var(--panel));border-radius:50%}.internal-chat-live.connected{color:var(--success)}.internal-chat-live.connected i{background:var(--success);box-shadow:0 0 0 3px color-mix(in srgb, color-mix(in srgb, var(--success) 100%, transparent) 13%, transparent)}.internal-chat-close{width:35px;height:35px;border:0;border-radius:10px;background:var(--panel-2);color:var(--muted);display:grid;place-items:center;cursor:pointer}.internal-chat-body{flex:1;min-height:0;display:grid;grid-template-columns:290px minmax(0,1fr)}.internal-chat-sidebar{min-height:0;background:var(--panel);border-inline-end:1px solid var(--line);display:flex;flex-direction:column}.internal-chat-tabs{display:grid;grid-template-columns:1fr 1fr;padding:14px 14px 10px;gap:5px}.internal-chat-tabs button{height:34px;border:0;border-radius:9px;background:transparent;color:var(--muted);font-size:14px;font-weight:750;cursor:pointer}.internal-chat-tabs button.active{background:var(--accent-soft);color:var(--accent-text)}.internal-chat-search{height:36px;margin:0 14px 10px;padding:0 10px;border:1px solid var(--line);border-radius:9px;display:flex;align-items:center;gap:8px;color:var(--muted-2)}.internal-chat-search input{border:0;outline:0;min-width:0;width:100%;font-size:14px;background:transparent;color:var(--text)}.internal-chat-room-list{overflow:auto;flex:1;padding:0 9px 10px}.internal-chat-room{width:100%;min-height:62px;padding:9px 8px;display:flex;align-items:center;gap:10px;border:0;border-radius:11px;background:transparent;text-align:start;cursor:pointer;color:inherit}.internal-chat-room:hover{background:var(--panel-2)}.internal-chat-room.selected{background:var(--accent-soft)}.internal-chat-avatar{width:37px;height:37px;flex-shrink:0;border-radius:13px;background:var(--panel-3);color:var(--muted);display:grid;place-items:center;font-size:13px;font-weight:800}.internal-chat-avatar.team{background:var(--accent-soft);color:var(--accent-text)}.internal-chat-room-copy{flex:1;min-width:0;display:grid;gap:4px}.internal-chat-room-copy strong{font-size:13px;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.internal-chat-room-copy small{font-size:12.5px;color:var(--muted-2);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.internal-chat-unread{min-width:18px;height:18px;border-radius:20px;background:color-mix(in srgb, var(--accent) 55%, var(--panel));color:var(--accent-contrast);display:grid;place-items:center;padding:0 4px;font-size:12.5px;font-weight:800}.internal-chat-contact-action{color:var(--accent-text)}.internal-chat-empty{padding:20px 10px;color:var(--muted-2);font-size:14px;text-align:center}.internal-chat-sidebar-note{margin:0;padding:11px 14px;border-top:1px solid var(--line);color:var(--muted-2);font-size:12.5px;line-height:1.5}.internal-chat-conversation{display:flex;flex-direction:column;min-width:0;min-height:0}.internal-chat-room-header{height:62px;flex-shrink:0;padding:0 20px;background:var(--panel);border-bottom:1px solid var(--line);display:flex;align-items:center;gap:10px}.internal-chat-room-header>div{display:grid;gap:4px}.internal-chat-room-header strong{font-size:15px;color:var(--text)}.internal-chat-room-header small{font-size:12.5px;color:var(--muted-2)}.internal-chat-load-older{align-self:center;padding:7px 12px;border:1px solid var(--line);border-radius:8px;background:var(--panel);color:var(--muted);font-size:13px;font-weight:700;cursor:pointer}.internal-chat-load-older:disabled{opacity:.55;cursor:wait}.internal-chat-messages{flex:1;min-height:0;overflow:auto;padding:22px 24px;display:flex;flex-direction:column;gap:15px}.internal-chat-state{margin:auto;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:8px;color:var(--muted-2);font-size:14px;text-align:center}.internal-chat-state strong{color:var(--muted);font-size:15.5px}.internal-chat-message{display:flex;align-items:flex-end;gap:8px;max-width:82%}.internal-chat-message.mine{align-self:flex-end;flex-direction:row-reverse}.internal-chat-message-avatar{width:27px;height:27px;flex-shrink:0;border-radius:9px;background:var(--panel-3);color:var(--muted);display:grid;place-items:center;font-size:11.5px;font-weight:800}.internal-chat-message-body{min-width:0;display:grid;gap:5px}.internal-chat-message-meta{display:flex;gap:9px;align-items:center;color:var(--muted-2);font-size:12.5px}.internal-chat-message.mine .internal-chat-message-meta{justify-content:flex-end}.internal-chat-message-meta strong{font-weight:750;color:var(--muted)}.internal-chat-bubble{max-width:100%;padding:10px 12px;background:var(--panel);border:1px solid var(--line);border-radius:13px 13px 13px 4px;box-shadow:0 2px 7px #263a5b08}.internal-chat-message.mine .internal-chat-bubble{background:var(--accent-soft);border-color:var(--accent-border);border-radius:13px 13px 4px 13px}.internal-chat-message-text{white-space:pre-wrap;overflow-wrap:anywhere;margin:0;font-size:15px;line-height:1.6;color:var(--text)}.internal-chat-image,.internal-chat-video{display:block;max-width:min(450px,100%);max-height:340px;border-radius:9px;margin-top:5px;object-fit:contain;background:var(--panel-3)}.internal-chat-audio{display:block;width:min(350px,100%);max-width:100%;margin-top:4px}.internal-chat-file{display:flex;align-items:center;gap:9px;min-width:230px;color:var(--accent-text);text-decoration:none;font-size:14px}.internal-chat-file span{flex:1;overflow-wrap:anywhere}.internal-chat-file small{color:var(--muted)}.internal-chat-error{margin:0 18px 8px;color:var(--danger);font-size:13px}.internal-chat-file-preview{margin:0 18px 8px;padding:9px 11px;background:var(--panel);border:1px solid var(--line);border-radius:10px;display:flex;align-items:center;gap:9px;color:var(--muted)}.internal-chat-file-preview-copy{display:grid;gap:3px;flex:1;min-width:0}.internal-chat-file-preview-copy strong{font-size:13px;overflow-wrap:anywhere}.internal-chat-file-preview-copy small{font-size:12.5px;color:var(--muted-2)}.internal-chat-file-preview button{border:0;background:transparent;color:var(--muted);cursor:pointer}.internal-chat-composer-wrap{flex-shrink:0;padding:12px 18px 14px;background:var(--panel);border-top:1px solid var(--line)}.internal-chat-composer-tools{display:flex;align-items:center;gap:9px;margin-bottom:8px}.chat-tool-button{height:31px;width:31px;border:0;border-radius:8px;display:grid;place-items:center;background:transparent;color:var(--muted);cursor:pointer}.chat-tool-button:hover{background:var(--accent-soft);color:var(--accent-text)}.chat-tool-button.recording{background:var(--danger-soft);color:var(--danger)}.internal-chat-hidden-input{display:none}.internal-chat-emoji-wrap{position:relative}.internal-chat-emoji-picker{position:absolute;bottom:40px;inset-inline-start:0;width:220px;padding:8px;background:var(--panel);border:1px solid var(--line);border-radius:12px;box-shadow:0 12px 34px #21304b22;display:grid;grid-template-columns:repeat(6,1fr);gap:3px;z-index:5}.internal-chat-emoji-picker button{height:30px;border:0;border-radius:7px;background:transparent;font-size:20px;cursor:pointer}.internal-chat-emoji-picker button:hover{background:var(--panel-2)}.internal-chat-size-hint,.internal-chat-recording-label{font-size:12.5px;color:var(--muted-2)}.internal-chat-recording-label{color:var(--danger);font-weight:750}.internal-chat-composer{display:flex;align-items:flex-end;gap:10px;padding:10px 11px;border:1px solid var(--line);border-radius:13px;background:var(--panel)}.internal-chat-composer:focus-within{border-color:var(--accent-border);box-shadow:0 0 0 3px color-mix(in srgb, color-mix(in srgb, var(--accent) 100%, transparent) 6%, transparent)}.internal-chat-composer textarea{flex:1;min-width:0;resize:none;border:0;outline:0;background:transparent;color:var(--text);font-family:inherit;font-size:15px;line-height:1.55;max-height:110px}.internal-chat-send{height:35px;width:38px;flex-shrink:0;border:0;border-radius:10px;background:color-mix(in srgb, var(--accent) 54%, var(--panel));color:var(--accent-contrast);display:grid;place-items:center;cursor:pointer}.internal-chat-send:disabled{opacity:.45;cursor:not-allowed}.internal-chat-enter-hint{display:block;margin-top:7px;color:var(--muted-2);font-size:12.5px}.internal-chat-sidebar-note{direction:inherit}@media(max-width:760px){.internal-chat-overlay{padding:0}.internal-chat-panel{height:100dvh;width:100%;border-radius:0}.internal-chat-body{grid-template-columns:124px minmax(0,1fr)}.internal-chat-sidebar{min-width:0}.internal-chat-tabs{padding:9px 6px 7px;gap:2px}.internal-chat-tabs button{font-size:12.5px}.internal-chat-search{margin:0 6px 7px;padding:0 6px}.internal-chat-room{padding:8px 4px;gap:5px;min-height:57px}.internal-chat-avatar{width:28px;height:28px;border-radius:9px;font-size:11.5px}.internal-chat-room-copy strong{font-size:12.5px}.internal-chat-room-copy small{font-size:11.5px}.internal-chat-unread{min-width:15px;height:15px;font-size:11.5px}.internal-chat-sidebar-note{display:none}.internal-chat-header{padding:0 10px;gap:8px}.internal-chat-heading-copy h2{font-size:15.5px}.internal-chat-heading-copy p{font-size:12.5px}.internal-chat-live{font-size:11.5px}.internal-chat-messages{padding:14px 10px}.internal-chat-message{max-width:95%}.internal-chat-room-header{padding:0 12px}.internal-chat-composer-wrap{padding:9px}.internal-chat-file{min-width:0}}

/* Calls tab: three tabs; on small screens the call list takes the whole width. */
.internal-chat-tabs{grid-template-columns:repeat(3,1fr)}
@media(max-width:760px){.internal-chat-body.calls-mode{grid-template-columns:1fr}.internal-chat-body.calls-mode .internal-chat-conversation{display:none}}
</style>
