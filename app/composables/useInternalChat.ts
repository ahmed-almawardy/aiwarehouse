import { createWebSocketRpc, type WebSocketRpcConnection, type WebSocketRpcEvent } from '../utils/websocket-rpc'

export interface InternalChatContact {
  id: string
  email: string
  role: string
}

export interface InternalChatRoom {
  id: string
  kind: 'all' | 'direct'
  title: string
  other_user: InternalChatContact | null
  updated_at: string | null
  last_message: { content: string; sender_email: string | null; created_at: string | null; has_attachment: boolean } | null
}

export interface InternalChatAttachment {
  filename: string
  content_type: string
  size_bytes: number
  url: string
}

export interface InternalChatMessage {
  id: string
  room_id: string
  sender_user_id: string
  sender_email: string
  content: string
  created_at: string | null
  attachment: InternalChatAttachment | null
}

export type InternalChatEvent = WebSocketRpcEvent & {
  room_id?: string
  message_id?: string
  sender_user_id?: string
  command_id?: string
  message?: string
}

export interface InternalChatConnection {
  request<T>(type: string, payload?: Record<string, unknown>, timeoutMs?: number): Promise<T>
  stop: () => void
  sendTextMessage: (roomId: string, content: string) => Promise<void>
}

export function useInternalChat() {
  const config = useRuntimeConfig()
  const apiBase = String(config.public.apiBase ?? '').replace(/\/$/, '')

  function apiUrl(path: string): string {
    return `${apiBase}${path.startsWith('/') ? path : `/${path}`}`
  }

  async function uploadMessage(roomId: string, content: string, file: File): Promise<InternalChatMessage> {
    const form = new FormData()
    form.append('content', content)
    form.append('file', file, file.name)
    let response: Response
    try {
      response = await fetch(apiUrl(`/api/v1/internal-chat/rooms/${encodeURIComponent(roomId)}/messages`), {
        method: 'POST', credentials: 'include', cache: 'no-store', body: form,
      })
    } catch (cause) {
      throw new Error(`Cannot upload chat attachment: ${cause instanceof Error ? cause.message : String(cause)}`)
    }
    const data = await response.json().catch(() => ({})) as { message?: InternalChatMessage; detail?: string }
    if (!response.ok || !data.message) throw new Error(data.detail || `Internal chat upload failed (${response.status})`)
    return data.message
  }

  function attachmentUrl(path: string): string {
    return apiUrl(path)
  }

  function connect(onEvent: (event: InternalChatEvent) => void, onStatus: (connected: boolean) => void): InternalChatConnection {
    const rpc: WebSocketRpcConnection = createWebSocketRpc(
      apiBase,
      '/api/v1/internal-chat/ws',
      event => onEvent(event as InternalChatEvent),
      onStatus,
    )
    return {
      request: rpc.request,
      sendTextMessage: async (roomId, content) => {
        await rpc.request<{ message_id: string }>('send_text', { room_id: roomId, content }, 30_000)
      },
      stop: () => rpc.stop(),
    }
  }

  return { apiUrl, uploadMessage, attachmentUrl, connect }
}
