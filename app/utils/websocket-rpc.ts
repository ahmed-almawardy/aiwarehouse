import { ApiError } from './apiError'
import { friendlyError, say } from './friendlyError'
export interface WebSocketRpcEvent {
  type: string
  [key: string]: unknown
}

export interface WebSocketRpcConnection {
  request<T>(type: string, payload?: Record<string, unknown>, timeoutMs?: number): Promise<T>
  stop(): void
  isConnected(): boolean
}

interface PendingCommand {
  resolve: (value: unknown) => void
  reject: (error: Error) => void
  timer: ReturnType<typeof setTimeout>
}

/** Cookie-authenticated WebSocket RPC with acknowledgements and reconnects. */
export function createWebSocketRpc(
  apiBase: string,
  path: string,
  onEvent: (event: WebSocketRpcEvent) => void,
  onStatus: (connected: boolean) => void,
): WebSocketRpcConnection {
  let socket: WebSocket | null = null
  let reconnectTimer: ReturnType<typeof setTimeout> | undefined
  let stopped = false
  let ready = false
  let readyPromise: Promise<void> | null = null
  let resolveReady: (() => void) | null = null
  let rejectReady: ((error: Error) => void) | null = null
  const pending = new Map<string, PendingCommand>()

  function rejectPending(message: string) {
    for (const [id, command] of pending) {
      clearTimeout(command.timer)
      command.reject(new Error(message))
      pending.delete(id)
    }
  }

  function makeReadyPromise(): Promise<void> {
    if (!readyPromise) {
      readyPromise = new Promise<void>((resolve, reject) => {
        resolveReady = resolve
        rejectReady = reject
      })
    }
    return readyPromise
  }

  function buildUrl(): string {
    const origin = apiBase ? new URL(apiBase, window.location.origin) : new URL(window.location.origin)
    const url = new URL(path, origin)
    url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
    return url.toString()
  }

  function open() {
    if (stopped || typeof window === 'undefined') return
    if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) return
    ready = false
    readyPromise = null
    makeReadyPromise()
    socket = new WebSocket(buildUrl())
    socket.onopen = () => onStatus(true)
    socket.onmessage = (messageEvent) => {
      let event: WebSocketRpcEvent
      try {
        event = JSON.parse(String(messageEvent.data)) as WebSocketRpcEvent
      } catch {
        return
      }

      if (event.type === 'ready') {
        ready = true
        resolveReady?.()
        resolveReady = null
        rejectReady = null
      }

      const commandId = typeof event.command_id === 'string' ? event.command_id : ''
      if (commandId && (event.type === 'command_result' || event.type === 'message_accepted' || event.type === 'command_error')) {
        const command = pending.get(commandId)
        if (command) {
          clearTimeout(command.timer)
          pending.delete(commandId)
          if (event.type === 'command_error') {
            const status = typeof event.status === 'number' ? event.status : 400
            command.reject(new ApiError(friendlyError(status, typeof event.message === 'string' ? event.message : 'WebSocket command failed'), { status, detail: event.detail }))
          } else {
            command.resolve(event.type === 'command_result' ? event.result : event)
          }
        }
      }
      onEvent(event)
    }
    socket.onerror = () => onStatus(false)
    socket.onclose = (closeEvent) => {
      socket = null
      ready = false
      onStatus(false)
      rejectReady?.(new Error('Realtime connection closed before becoming ready.'))
      resolveReady = null
      rejectReady = null
      readyPromise = null
      rejectPending(say('err_live'))
      if (!stopped && closeEvent.code !== 4401 && closeEvent.code !== 4403) {
        reconnectTimer = setTimeout(open, 1800)
      }
    }
  }

  async function waitUntilReady() {
    if (ready && socket?.readyState === WebSocket.OPEN) return
    open()
    await makeReadyPromise()
    if (!ready || socket?.readyState !== WebSocket.OPEN) throw new Error(say('err_live'))
  }

  return {
    async request<T>(type: string, payload: Record<string, unknown> = {}, timeoutMs = 120_000): Promise<T> {
      if (!type.trim()) throw new Error('A WebSocket command type is required.')
      await waitUntilReady()
      if (!socket || socket.readyState !== WebSocket.OPEN) throw new Error(say('err_live'))
      const commandId = globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`
      return new Promise<T>((resolve, reject) => {
        const timer = setTimeout(() => {
          pending.delete(commandId)
          console.warn('[AI Warehouse] live command timed out:', type)
          reject(new Error(say('err_slow')))
        }, timeoutMs)
        pending.set(commandId, { resolve: value => resolve(value as T), reject, timer })
        try {
          socket!.send(JSON.stringify({ ...payload, type, command_id: commandId }))
        } catch (cause) {
          clearTimeout(timer)
          pending.delete(commandId)
          console.warn('[AI Warehouse] live command could not be sent:', cause)
          reject(new Error(say('err_live')))
        }
      })
    },
    stop() {
      stopped = true
      if (reconnectTimer) clearTimeout(reconnectTimer)
      reconnectTimer = undefined
      rejectPending('Realtime connection was closed.')
      if (socket) {
        socket.onclose = null
        socket.close()
        socket = null
      }
      ready = false
      onStatus(false)
    },
    isConnected: () => ready && socket?.readyState === WebSocket.OPEN,
  }
}



