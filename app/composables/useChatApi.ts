import { createWebSocketRpc, type WebSocketRpcConnection, type WebSocketRpcEvent } from '../utils/websocket-rpc'
import type {
  AdminUser,
  ChatTurnResponse,
  ConversationDetail,
  ConversationSummary,
  CurrentUser,
  MemorySettings,
  SearchMode,
  SearchResponse,
  UserMemory,
  UserRole
} from '../types/catalog'

interface ApiErrorBody {
  detail?: string
  message?: string
}
export function useChatApi() {
  const config = useRuntimeConfig()
  const apiBase = String(config.public.apiBase ?? '').replace(/\/$/, '')
  let realtimeConnection: WebSocketRpcConnection | null = null

  function connectRealtime(onEvent: (event: WebSocketRpcEvent) => void, onStatus: (connected: boolean) => void) {
    realtimeConnection?.stop()
    realtimeConnection = createWebSocketRpc(apiBase, '/api/v1/realtime/ws', onEvent, onStatus)
    const current = realtimeConnection
    return {
      request: current.request,
      stop: () => {
        current.stop()
        if (realtimeConnection === current) realtimeConnection = null
      },
    }
  }

  function realtimeRequest<T>(type: string, payload: Record<string, unknown> = {}, timeoutMs = 120_000): Promise<T> {
    if (!realtimeConnection) throw new Error('The realtime connection is not established yet.')
    return realtimeConnection.request<T>(type, payload, timeoutMs)
  }

  function apiUrl(path: string): string {
    if (/^(https?:|blob:|data:)/i.test(path)) return path
    return `${apiBase}${path.startsWith('/') ? path : `/${path}`}`
  }

  async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const url = apiUrl(path)
    let response: Response
    try {
      response = await fetch(url, {
        ...init,
        credentials: 'include',
        headers: {
          ...(init.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
          ...init.headers
        }
      })
    } catch (cause) {
      const reason = cause instanceof Error ? cause.message : String(cause)
      throw new Error(
        `Cannot reach the AI Warehouse API at ${url}. Check that FastAPI is running and ` +
        `NUXT_PUBLIC_API_BASE points to an address reachable from this browser, and ` +
        `FastAPI FRONTEND_ORIGINS includes this frontend origin. (${reason})`
      )
    }
    const data = await response.json().catch(() => ({})) as T & ApiErrorBody
    if (!response.ok) {
      throw new Error(data.detail || data.message || `Request failed (${response.status})`)
    }
    return data
  }

  async function getCurrentUser(): Promise<CurrentUser> {
    return request<CurrentUser>('/api/v1/auth/me')
  }

  async function logout(): Promise<boolean> {
    try {
      await request<void>('/api/v1/auth/logout', { method: 'POST' })
      return true
    } catch (cause) {
      // The session cookie is HttpOnly and can only be revoked by the API.
      // The caller redirects to the login page with a retry marker so this is
      // retried as soon as the API becomes reachable again.
      console.warn('AI Warehouse server-side logout could not be confirmed:', cause)
      return false
    }
  }

  async function listAdminUsers(): Promise<AdminUser[]> {
    return realtimeRequest<AdminUser[]>('users.list')
  }

  async function updateUserRole(userId: string, role: UserRole): Promise<AdminUser> {
    return realtimeRequest<AdminUser>('users.update_role', { user_id: userId, role })
  }

  async function updateUserSuperadmin(userId: string, isSuperadmin: boolean): Promise<AdminUser> {
    return realtimeRequest<AdminUser>('users.update_superadmin', { user_id: userId, is_superadmin: isSuperadmin })
  }

  async function listConversations(): Promise<ConversationSummary[]> {
    const data = await realtimeRequest<{ items?: ConversationSummary[]; conversations?: ConversationSummary[] }>(
      'conversation.list', { limit: 50 }
    )
    return data.items ?? data.conversations ?? []
  }

  async function createConversation(title = 'New conversation'): Promise<ConversationSummary> {
    const data = await realtimeRequest<{ conversation?: ConversationSummary } | ConversationSummary>(
      'conversation.create', { title }
    )
    return 'conversation' in data && data.conversation ? data.conversation : data as ConversationSummary
  }

  async function getConversation(id: string): Promise<ConversationDetail> {
    const data = await realtimeRequest<{ conversation?: ConversationDetail } | ConversationDetail>(
      'conversation.get', { conversation_id: id }
    )
    return 'conversation' in data && data.conversation ? data.conversation : data as ConversationDetail
  }

  async function transcribeDevAudio(file: File, language: 'ar' | 'en'): Promise<{ text: string; language: 'ar' | 'en' }> {
    const form = new FormData()
    form.append('audio', file)
    form.append('language', language)
    return request('/api/v1/dev-assistant/transcribe', { method: 'POST', body: form })
  }

  async function sendDevAssistantCommand(
    command: string,
    language: 'ar' | 'en',
    conversationId?: string | null
  ): Promise<{
    conversation: ConversationSummary
    user_message: ConversationDetail['messages'][number]
    assistant_message: ConversationDetail['messages'][number]
    result: SearchResponse
  }> {
    return realtimeRequest('dev_assistant.command', {
      command, language, conversation_id: conversationId || undefined,
    }, 120_000)
  }

  async function sendMessage(
    conversationId: string,
    payload: { message: string; mode: SearchMode; barcode?: string; file?: File | null; messageId?: string }
  ): Promise<ChatTurnResponse> {
    if (!payload.file) {
      return realtimeRequest<ChatTurnResponse>('conversation.send_text', {
        conversation_id: conversationId,
        message: payload.message,
        mode: payload.mode,
        barcode: payload.barcode,
        message_id: payload.messageId,
      }, 300_000)
    }
    // Binary uploads use multipart HTTP to avoid base64 expansion and WebSocket
    // memory spikes. The database trigger still publishes their committed turn
    // to the owner's WebSocket subscribers.
    const form = new FormData()
    form.append('message', payload.message)
    form.append('mode', payload.mode)
    if (payload.barcode) form.append('barcode', payload.barcode)
    form.append('file', payload.file)
    if (payload.messageId) form.append('message_id', payload.messageId)
    return request<ChatTurnResponse>(
      `/api/v1/chat/conversations/${encodeURIComponent(conversationId)}/messages`,
      { method: 'POST', body: form }
    )
  }

  async function deleteConversation(id: string): Promise<void> {
    await realtimeRequest('conversation.delete', { conversation_id: id })
  }

  async function getMemorySettings(): Promise<MemorySettings> {
    return realtimeRequest<MemorySettings>('memory.settings.get')
  }

  async function updateMemorySettings(enabled: boolean): Promise<MemorySettings> {
    return realtimeRequest<MemorySettings>('memory.settings.update', { enabled })
  }

  async function listMemories(): Promise<UserMemory[]> {
    const data = await realtimeRequest<{ items?: UserMemory[]; memories?: UserMemory[] }>('memory.list')
    return data.items ?? data.memories ?? []
  }

  async function deleteMemory(id: string): Promise<void> {
    await realtimeRequest('memory.delete', { memory_id: id })
  }

  async function clearMemories(): Promise<void> {
    await realtimeRequest('memory.clear')
  }

  return {
    apiBase,
    apiUrl,
    connectRealtime,
    requestRealtime: realtimeRequest,
    getCurrentUser,
    logout,
    listAdminUsers,
    updateUserRole,
    updateUserSuperadmin,
    listConversations,
    createConversation,
    getConversation,
    sendMessage,
    sendDevAssistantCommand,
    transcribeDevAudio,
    deleteConversation,
    getMemorySettings,
    updateMemorySettings,
    listMemories,
    deleteMemory,
    clearMemories
  }
}
