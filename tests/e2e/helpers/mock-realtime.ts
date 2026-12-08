import type { Page, WebSocketRoute } from '@playwright/test'

export interface RealtimeCommand {
  type: string
  command_id?: string
  [key: string]: unknown
}

export type RealtimeHandler = (command: RealtimeCommand) => unknown | Promise<unknown>
export type RealtimeBroadcast = (event: Record<string, unknown>) => void

/** Mock the authenticated AI Warehouse RPC socket used by the Nuxt pages.
 * Commands receive the FastAPI acknowledgement envelope. Tests can also
 * broadcast server-pushed database events to every connected socket.
 */
export async function mockRealtime(page: Page, handle: RealtimeHandler): Promise<RealtimeBroadcast> {
  const clients = new Set<WebSocketRoute>()

  await page.routeWebSocket('**/api/v1/realtime/ws', (socket) => {
    clients.add(socket)
    socket.onClose(() => clients.delete(socket))
    socket.send(JSON.stringify({ type: 'ready', protocol: 'aiwarehouse.realtime.v1' }))
    socket.onMessage(async (raw) => {
      let command: RealtimeCommand
      try {
        command = JSON.parse(String(raw)) as RealtimeCommand
      } catch {
        socket.send(JSON.stringify({
          type: 'command_error',
          command_id: '',
          message: 'Invalid test command JSON',
        }))
        return
      }

      try {
        const result = await handle(command)
        socket.send(JSON.stringify({
          type: 'command_result',
          command_id: command.command_id ?? '',
          result,
        }))
      } catch (error) {
        socket.send(JSON.stringify({
          type: 'command_error',
          command_id: command.command_id ?? '',
          message: error instanceof Error ? error.message : String(error),
        }))
      }
    })
  })

  return (event) => {
    const encoded = JSON.stringify(event)
    for (const socket of clients) socket.send(encoded)
  }
}
