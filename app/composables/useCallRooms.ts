/**
 * Password-protected voice/video rooms (WebRTC mesh, up to 6 people).
 *
 * One shared state for the whole tab: the chat panel's Calls tab and the floating
 * call window read the same refs, so closing the chat panel does not end a call.
 * Media goes browser-to-browser; the server relays offers/answers/ICE candidates over
 * the internal-chat WebSocket and tracks who is in each room.
 */
import { computed, ref, shallowRef, triggerRef } from 'vue'
import { createWebSocketRpc, type WebSocketRpcConnection, type WebSocketRpcEvent } from '../utils/websocket-rpc'
import { say } from '../utils/friendlyError'

export interface CallRoomSummary {
  id: string
  name: string
  kind: 'voice' | 'video'
  max_participants: number
  participant_count: number
  created_by_email: string | null
  created_at: string | null
  can_close: boolean
}

export interface CallParticipant {
  peer_id: string
  user_id: string
  email: string
  audio_enabled: boolean
  video_enabled: boolean
  joined_at: string | null
}

interface JoinResult {
  room: CallRoomSummary
  peer_id: string
  participants: CallParticipant[]
  ice_servers: RTCIceServer[]
}

type SignalType = 'offer' | 'answer' | 'ice'
export type CallEndReason = 'closed' | 'removed' | 'left' | null

// ---------------------------------------------------------------- shared state
const connected = ref(false)
const rooms = ref<CallRoomSummary[]>([])
const roomsLoading = ref(false)
const activeRoom = ref<CallRoomSummary | null>(null)
const myPeerId = ref('')
const participants = ref<CallParticipant[]>([])
const localStream = shallowRef<MediaStream | null>(null)
const remoteStreams = shallowRef(new Map<string, MediaStream>())
const peerStates = ref<Record<string, RTCPeerConnectionState>>({})
const micOn = ref(true)
const camOn = ref(true)
const joining = ref(false)
const reconnecting = ref(false)
const expanded = ref(true)
const endReason = ref<CallEndReason>(null)
const callError = ref('')

let rpc: WebSocketRpcConnection | null = null
let apiBase = ''
let holders = 0
let iceServers: RTCIceServer[] = []
let rejoin: { roomId: string; password: string } | null = null
let roomsTimer: ReturnType<typeof setTimeout> | undefined
const peers = new Map<string, RTCPeerConnection>()
const pendingIce = new Map<string, RTCIceCandidateInit[]>()

const inCall = computed(() => !!activeRoom.value)
const others = computed(() => participants.value.filter(item => item.peer_id !== myPeerId.value))

// ---------------------------------------------------------------- socket
function ensureSocket() {
  if (rpc || typeof window === 'undefined') return
  rpc = createWebSocketRpc(apiBase, '/api/v1/internal-chat/ws', onEvent, onStatus)
  void loadRooms()
}

function stopSocketIfIdle() {
  if (holders > 0 || inCall.value || !rpc) return
  rpc.stop()
  rpc = null
  connected.value = false
}

async function request<T>(type: string, payload: Record<string, unknown> = {}, timeoutMs = 30_000): Promise<T> {
  ensureSocket()
  if (!rpc) throw new Error(say('err_live'))
  return rpc.request<T>(type, payload, timeoutMs)
}

function onStatus(value: boolean) {
  const wasConnected = connected.value
  connected.value = value
  if (!value && wasConnected && inCall.value) {
    // The server drops our seat when the socket closes; rejoin once it is back.
    reconnecting.value = true
    teardownPeers()
  }
  if (value && !wasConnected) {
    void loadRooms()
    if (reconnecting.value && rejoin) void rejoinAfterReconnect()
  }
}

function onEvent(event: WebSocketRpcEvent) {
  switch (event.type) {
    case 'call_rooms_changed':
      clearTimeout(roomsTimer)
      roomsTimer = setTimeout(() => { void loadRooms() }, 250)
      break
    case 'call_presence':
      if (event.room_id === activeRoom.value?.id) applyPresence(event.participants as CallParticipant[])
      break
    case 'call_signal':
      if (event.room_id === activeRoom.value?.id) void handleSignal(String(event.from_peer_id), event.signal_type as SignalType, event.data as Record<string, unknown>)
      break
    case 'call_ended':
      if (event.room_id === activeRoom.value?.id) endCall(event.reason === 'closed' ? 'closed' : 'removed')
      break
  }
}

// ---------------------------------------------------------------- rooms
async function loadRooms() {
  if (!rpc) return
  roomsLoading.value = true
  try {
    rooms.value = (await request<{ items: CallRoomSummary[] }>('calls.list')).items || []
  } catch {
    /* the lobby shows the connection state; the next change event retries */
  } finally {
    roomsLoading.value = false
  }
}

async function createRoom(input: { name: string; kind: 'voice' | 'video'; password: string }) {
  const room = await request<CallRoomSummary>('calls.create', input)
  await loadRooms()
  return room
}

async function closeRoom(roomId: string) {
  await request('calls.close', { room_id: roomId })
  await loadRooms()
}

// ---------------------------------------------------------------- media + peers
async function openMedia(kind: 'voice' | 'video'): Promise<{ stream: MediaStream; cameraMissing: boolean }> {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error('media-unavailable')
  if (kind === 'voice') return { stream: await navigator.mediaDevices.getUserMedia({ audio: true }), cameraMissing: false }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: 'user' } })
    return { stream, cameraMissing: false }
  } catch (cause) {
    // No camera (or camera busy): still join with the microphone.
    if (cause instanceof DOMException && ['NotFoundError', 'NotReadableError', 'OverconstrainedError'].includes(cause.name)) {
      return { stream: await navigator.mediaDevices.getUserMedia({ audio: true }), cameraMissing: true }
    }
    throw cause
  }
}

function setRemoteStream(peerId: string, stream: MediaStream | null) {
  const next = remoteStreams.value
  if (stream) next.set(peerId, stream)
  else next.delete(peerId)
  triggerRef(remoteStreams)
}

function sendSignal(toPeerId: string, signalType: SignalType, data: unknown) {
  return request('calls.signal', { to_peer_id: toPeerId, signal_type: signalType, data }).catch(() => undefined)
}

function createPeer(peerId: string): RTCPeerConnection {
  const existing = peers.get(peerId)
  if (existing) return existing
  const pc = new RTCPeerConnection({ iceServers })
  peers.set(peerId, pc)
  localStream.value?.getTracks().forEach(track => pc.addTrack(track, localStream.value!))
  pc.onicecandidate = event => { if (event.candidate) void sendSignal(peerId, 'ice', event.candidate.toJSON()) }
  pc.ontrack = event => setRemoteStream(peerId, event.streams[0] || new MediaStream([event.track]))
  pc.onconnectionstatechange = () => { peerStates.value = { ...peerStates.value, [peerId]: pc.connectionState } }
  return pc
}

function closePeer(peerId: string) {
  peers.get(peerId)?.close()
  peers.delete(peerId)
  pendingIce.delete(peerId)
  setRemoteStream(peerId, null)
  const { [peerId]: _removed, ...rest } = peerStates.value
  peerStates.value = rest
}

function teardownPeers() {
  for (const peerId of [...peers.keys()]) closePeer(peerId)
}

async function callPeer(peerId: string) {
  // The newcomer always makes the offer, so two peers never offer to each other at once.
  const pc = createPeer(peerId)
  const offer = await pc.createOffer()
  await pc.setLocalDescription(offer)
  await sendSignal(peerId, 'offer', pc.localDescription?.toJSON())
}

async function flushIce(peerId: string, pc: RTCPeerConnection) {
  for (const candidate of pendingIce.get(peerId) || []) await pc.addIceCandidate(candidate).catch(() => undefined)
  pendingIce.delete(peerId)
}

async function handleSignal(fromPeerId: string, signalType: SignalType, data: Record<string, unknown>) {
  try {
    if (signalType === 'offer') {
      const pc = createPeer(fromPeerId)
      await pc.setRemoteDescription(data as unknown as RTCSessionDescriptionInit)
      await flushIce(fromPeerId, pc)
      await pc.setLocalDescription(await pc.createAnswer())
      await sendSignal(fromPeerId, 'answer', pc.localDescription?.toJSON())
    } else if (signalType === 'answer') {
      const pc = peers.get(fromPeerId)
      if (pc && pc.signalingState === 'have-local-offer') {
        await pc.setRemoteDescription(data as unknown as RTCSessionDescriptionInit)
        await flushIce(fromPeerId, pc)
      }
    } else {
      const pc = peers.get(fromPeerId)
      if (pc?.remoteDescription) await pc.addIceCandidate(data as RTCIceCandidateInit).catch(() => undefined)
      else pendingIce.set(fromPeerId, [...(pendingIce.get(fromPeerId) || []), data as RTCIceCandidateInit])
    }
  } catch {
    /* a failed negotiation shows as "connecting"; leaving and rejoining retries */
  }
}

function applyPresence(list: CallParticipant[]) {
  participants.value = list
  const present = new Set(list.map(item => item.peer_id))
  for (const peerId of [...peers.keys()]) if (!present.has(peerId)) closePeer(peerId)
}

// ---------------------------------------------------------------- join / leave
async function joinRoom(room: CallRoomSummary, password: string) {
  if (joining.value) return
  callError.value = ''
  endReason.value = null
  if (inCall.value) await leaveCall()
  joining.value = true
  let media: { stream: MediaStream; cameraMissing: boolean } | null = null
  try {
    media = await openMedia(room.kind)
    const result = await request<JoinResult>('calls.join', { room_id: room.id, password })
    localStream.value = media.stream
    micOn.value = true
    camOn.value = room.kind === 'video' && !media.cameraMissing
    iceServers = result.ice_servers || []
    rejoin = { roomId: room.id, password }
    activeRoom.value = result.room
    myPeerId.value = result.peer_id
    participants.value = result.participants
    expanded.value = true
    if (room.kind === 'video' && media.cameraMissing) void request('calls.media', { video: false })
    await Promise.all(others.value.map(item => callPeer(item.peer_id).catch(() => undefined)))
    return { cameraMissing: media.cameraMissing }
  } catch (cause) {
    media?.stream.getTracks().forEach(track => track.stop())
    throw cause
  } finally {
    joining.value = false
  }
}

async function rejoinAfterReconnect() {
  const target = rejoin
  if (!target || !activeRoom.value) return
  try {
    const result = await request<JoinResult>('calls.join', target)
    myPeerId.value = result.peer_id
    participants.value = result.participants
    activeRoom.value = result.room
    if (!micOn.value || (activeRoom.value.kind === 'video' && !camOn.value)) {
      void request('calls.media', { audio: micOn.value, video: activeRoom.value.kind === 'video' && camOn.value })
    }
    await Promise.all(others.value.map(item => callPeer(item.peer_id).catch(() => undefined)))
  } catch {
    endCall('removed')
  } finally {
    reconnecting.value = false
  }
}

function endCall(reason: CallEndReason) {
  teardownPeers()
  localStream.value?.getTracks().forEach(track => track.stop())
  localStream.value = null
  activeRoom.value = null
  participants.value = []
  myPeerId.value = ''
  rejoin = null
  reconnecting.value = false
  endReason.value = reason
  stopSocketIfIdle()
}

async function leaveCall() {
  if (!inCall.value) return
  try { await request('calls.leave', {}, 8000) } catch { /* the server also drops us when the socket closes */ }
  endCall('left')
}

function toggleMic() {
  const track = localStream.value?.getAudioTracks()[0]
  if (!track) return
  micOn.value = !micOn.value
  track.enabled = micOn.value
  void request('calls.media', { audio: micOn.value }).catch(() => undefined)
}

function toggleCamera() {
  const track = localStream.value?.getVideoTracks()[0]
  if (!track) return
  camOn.value = !camOn.value
  track.enabled = camOn.value
  void request('calls.media', { video: camOn.value }).catch(() => undefined)
}

if (typeof window !== 'undefined') {
  // Closing or reloading the tab ends the call cleanly for everyone else.
  window.addEventListener('pagehide', () => { if (inCall.value) endCall('left') })
}

export function useCallRooms() {
  const config = useRuntimeConfig()
  apiBase = String(config.public.apiBase ?? '').replace(/\/$/, '')

  /** Keep the call socket open while a view needs the room list. */
  function retain() {
    holders += 1
    ensureSocket()
  }
  function release() {
    holders = Math.max(0, holders - 1)
    stopSocketIfIdle()
  }

  return {
    connected, rooms, roomsLoading, activeRoom, myPeerId, participants, others, localStream, remoteStreams,
    peerStates, micOn, camOn, joining, reconnecting, expanded, endReason, callError, inCall,
    retain, release, loadRooms, createRoom, closeRoom, joinRoom, leaveCall, toggleMic, toggleCamera,
  }
}
