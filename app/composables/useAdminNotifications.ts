import { createWebSocketRpc, type WebSocketRpcConnection, type WebSocketRpcEvent } from '../utils/websocket-rpc'
import type { AdminDashboardMetrics } from './useAdminApi'
import type { AdminUser } from '../types/catalog'
import { LEGACY_PREFIX } from '../utils/legacyName'


export interface AdminNotification {
  id: string
  event_type: 'product.created' | 'product.out_of_stock' | 'product.sold' | string
  title: string
  message: string
  resource_type: string
  resource_id: string | null
  payload: Record<string, unknown>
  created_at: string | null
  read_at: string | null
}

interface NotificationResponse {
  items: AdminNotification[]
  unread_count: number
  cursor: string
}

interface DashboardSnapshot {
  generated_at: string
  products: { total: number; new_last_30_days: number; in_stock: number; sold_out: number }
  users?: { total: number; admins: number; developers: number; moderators: number; normal: number }
  inventory_value_by_currency?: Array<{ currency: string; amount: string }>
  [key: string]: unknown
}

// The AdminShell and its current page share one socket and one notification state.
// These refs are populated only after client-side start(), never during SSR.
const notifications = ref<AdminNotification[]>([])
const unreadCount = ref(0)
const connected = ref(false)
const loading = ref(false)
const soundEnabled = ref(false)
let connection: WebSocketRpcConnection | null = null
let started = false
let startPromise: Promise<void> | null = null
let wasReady = false
let audioContext: AudioContext | null = null
let apiBase = ''

function dispatch(name: string, detail: unknown) {
  if (typeof window !== 'undefined') window.dispatchEvent(new CustomEvent(name, { detail }))
}

function playAlert() {
  if (!soundEnabled.value || typeof window === 'undefined') return
  try {
    const Context = window.AudioContext || (window as typeof window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
    if (!Context) return
    audioContext ||= new Context()
    if (audioContext.state === 'suspended') void audioContext.resume()
    const now = audioContext.currentTime
    ;[880, 1174].forEach((frequency, index) => {
      const oscillator = audioContext!.createOscillator()
      const gain = audioContext!.createGain()
      oscillator.type = 'sine'
      oscillator.frequency.value = frequency
      gain.gain.setValueAtTime(0.0001, now + index * 0.13)
      gain.gain.exponentialRampToValueAtTime(0.12, now + index * 0.13 + 0.015)
      gain.gain.exponentialRampToValueAtTime(0.0001, now + index * 0.13 + 0.12)
      oscillator.connect(gain)
      gain.connect(audioContext!.destination)
      oscillator.start(now + index * 0.13)
      oscillator.stop(now + index * 0.13 + 0.13)
    })
  } catch {
    // Browsers may block audio until the user interacts with the page.
  }
}

function activateSound() {
  if (!soundEnabled.value || typeof window === 'undefined') return
  try {
    const Context = window.AudioContext || (window as typeof window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
    if (Context) {
      audioContext ||= new Context()
      if (audioContext.state === 'suspended') void audioContext.resume()
    }
  } catch { /* Audio is optional when unsupported by the browser. */ }
}

function setSoundEnabled(enabled: boolean) {
  soundEnabled.value = enabled
  if (typeof window !== 'undefined') {
    try { window.localStorage.setItem('aiwarehouse-admin-sound', enabled ? 'on' : 'off') }
    catch { /* The in-memory preference still works if storage is blocked. */ }
  }
  if (enabled) activateSound()
}

function receive(item: AdminNotification) {
  const index = notifications.value.findIndex(existing => existing.id === item.id)
  if (index >= 0) {
    notifications.value[index] = item
    return
  }
  notifications.value = [item, ...notifications.value].slice(0, 50)
  if (!item.read_at) unreadCount.value += 1
  playAlert()
}

function handleEvent(event: WebSocketRpcEvent) {
  if (event.type === 'ready') {
    if (wasReady && started) void loadNotifications().catch(() => undefined)
    wasReady = true
  } else if (event.type === 'notification' && event.notification && typeof event.notification === 'object') {
    receive(event.notification as AdminNotification)
  } else if (event.type === 'notifications.snapshot' && event.result && typeof event.result === 'object') {
    const result = event.result as NotificationResponse
    notifications.value = Array.isArray(result.items) ? result.items : []
    unreadCount.value = Number(result.unread_count || 0)
  } else if (event.type === 'dashboard.snapshot' && event.metrics && typeof event.metrics === 'object') {
    dispatch('aiwarehouse:dashboard-snapshot', event.metrics as DashboardSnapshot)
  } else if (event.type === 'users.snapshot' && Array.isArray(event.users)) {
    dispatch('aiwarehouse:users-snapshot', event.users)
  } else if (event.type === 'products.changed') {
    dispatch('aiwarehouse:products-changed', event)
  } else if (event.type === 'merchants.changed') {
    dispatch('aiwarehouse:merchants-changed', event)
  } else if (event.type === 'product_approvals.changed') {
    dispatch('aiwarehouse:product-approvals-changed', event)
  } else if (event.type === 'dashboard_changed') {
    // Compatibility signal for other UI modules; updated values arrive as WS payloads.
    dispatch('aiwarehouse:dashboard-refresh', event)
  } else if (event.type === 'notification.updated' && event.notification && typeof event.notification === 'object') {
    const item = event.notification as AdminNotification
    const index = notifications.value.findIndex(existing => existing.id === item.id)
    if (index >= 0) notifications.value[index] = item
    unreadCount.value = Math.max(0, unreadCount.value - (item.read_at ? 1 : 0))
  }
}

function ensureConnection() {
  if (connection) return connection
  if (typeof window === 'undefined') throw new Error('Realtime connections are available only in the browser.')
  const config = useRuntimeConfig()
  apiBase = String(config.public.apiBase ?? '').replace(/\/$/, '')
  connection = createWebSocketRpc(apiBase, '/api/v1/realtime/ws', handleEvent, value => {
    connected.value = value
    dispatch('aiwarehouse:realtime-status', { connected: value })
  })
  return connection
}

async function command<T>(type: string, payload: Record<string, unknown> = {}, timeoutMs = 120_000): Promise<T> {
  return ensureConnection().request<T>(type, payload, timeoutMs)
}

async function loadNotifications() {
  loading.value = true
  try {
    const response = await command<NotificationResponse>('notifications.list', { limit: 50 })
    notifications.value = response.items || []
    unreadCount.value = response.unread_count || 0
  } finally {
    loading.value = false
  }
}

async function request<T>(type: string, payload: Record<string, unknown> = {}, timeoutMs = 120_000): Promise<T> {
  return command<T>(type, payload, timeoutMs)
}

async function getDashboardSnapshot() {
  return command<DashboardSnapshot>('dashboard.snapshot')
}

async function getUsers() {
  return command<Array<{
    id: string; email: string; phone?: string | null; role: string
    is_superadmin: boolean; is_active: boolean; created_at?: string | null
  }>>('users.list')
}

async function markRead(id: string) {
  const item = notifications.value.find(notification => notification.id === id)
  if (!item || item.read_at) return
  const response = await command<{ notification: AdminNotification }>('notifications.mark_read', { notification_id: id })
  const index = notifications.value.findIndex(notification => notification.id === id)
  if (index >= 0) notifications.value[index] = response.notification
  if (response.notification.read_at) unreadCount.value = Math.max(0, unreadCount.value - 1)
}

async function markAllRead() {
  const response = await command<{ unread_count: number }>('notifications.read_all')
  notifications.value = notifications.value.map(item => ({ ...item, read_at: item.read_at || new Date().toISOString() }))
  unreadCount.value = response.unread_count ?? 0
}

async function start() {
  if (started && startPromise) return startPromise
  started = true
  if (typeof window !== 'undefined') {
    try {
      const saved = window.localStorage.getItem('aiwarehouse-admin-sound') ?? window.localStorage.getItem(`${LEGACY_PREFIX}-admin-sound`)
      soundEnabled.value = saved !== 'off'
    }
    catch { soundEnabled.value = true }
  }
  startPromise = (async () => {
    await loadNotifications()
  })()
  try {
    await startPromise
  } catch (error) {
    startPromise = null
    throw error
  }
}

function stop() {
  started = false
  startPromise = null
  wasReady = false
  connection?.stop()
  connection = null
  connected.value = false
  dispatch('aiwarehouse:realtime-status', { connected: false })
  if (audioContext) {
    void audioContext.close()
    audioContext = null
  }
}

export function useAdminNotifications() {
  return {
    notifications, unreadCount, connected, loading, soundEnabled,
    start, stop, request, loadNotifications, getDashboardSnapshot, getUsers,
    markRead, markAllRead, setSoundEnabled, activateSound,
  }
}
