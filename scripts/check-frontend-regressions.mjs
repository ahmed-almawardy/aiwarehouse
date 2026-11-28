#!/usr/bin/env node
/** Regression checks for Nuxt type auto-imports and API/logout behavior. */
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const projectRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const read = relative => fs.readFileSync(path.join(projectRoot, relative), 'utf8')

const exportedAdminUserDefinitions = []
function walk(directory) {
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const absolute = path.join(directory, entry.name)
    if (entry.isDirectory()) walk(absolute)
    else if (/\.(?:ts|vue)$/.test(entry.name)) {
      const source = fs.readFileSync(absolute, 'utf8')
      if (/export\s+(?:interface|type)\s+AdminUser\b/.test(source)) {
        exportedAdminUserDefinitions.push(path.relative(projectRoot, absolute))
      }
    }
  }
}
walk(path.join(projectRoot, 'app'))
assert.deepEqual(exportedAdminUserDefinitions, ['app/types/catalog.ts'], 'AdminUser must have one canonical exported definition')

const adminApi = read('app/composables/useAdminApi.ts')
assert.match(adminApi, /import type \{ AdminUser \} from '\.\.\/types\/catalog'/)
assert.doesNotMatch(adminApi, /export\s+(?:interface|type)\s+AdminUser\b/)

const reviewModal = read('app/components/UserRegistrationReviewModal.vue')
assert.match(reviewModal, /import type \{ AdminUser \} from '\.\.\/types\/catalog'/)

const chatApi = read('app/composables/useChatApi.ts')
assert.match(chatApi, /Cannot reach the CatalogAI API at/)
assert.match(chatApi, /async function logout\(\): Promise<boolean>/)

const adminShell = read('app/components/AdminShell.vue')
assert.match(adminShell, /query: \{ logout_pending: '1' \}/)

const workspace = read('app/pages/index.vue')
assert.match(workspace, /query: \{ logout_pending: '1' \}/)

const login = read('app/pages/login.vue')
assert.match(login, /route\.query\.logout_pending !== '1'/)
assert.match(login, /api\/v1\/auth\/logout/)
assert.match(login, /route\.query\.logout_pending === '1'/)

const nuxt = read('nuxt.config.ts')
assert.match(nuxt, /http:\/\/localhost:8000/)

const internalChat = read('app/components/InternalChatPanel.vue')
assert.match(internalChat, /const name = value\.split\('@'\)\[0\] \?\? value/, 'initials must handle split results that may be undefined')
assert.match(internalChat, /function unreadCount\(roomId: string\): number \{\s*return unreadByRoom\.value\[roomId\] \?\? 0\s*\}/, 'unread room counts must index the value inside the Vue ref')
assert.doesNotMatch(internalChat, /return unreadByRoom\[roomId\]/, 'do not index the Ref wrapper directly')

const adminNotifications = read('app/composables/useAdminNotifications.ts')
assert.match(adminNotifications, /async function command<T>\(type: string, payload: Record<string, unknown> = \{\}, timeoutMs = 120_000\)/, 'WebSocket RPC timeout must be forwarded')
assert.match(adminNotifications, /ensureConnection\(\)\.request<T>\(type, payload, timeoutMs\)/, 'WebSocket RPC must honor caller timeout')
assert.match(internalChat, /const firstRoom = general \?\? rooms\.value\[0\][\s\S]*?if \(firstRoom\) activeRoomId\.value = firstRoom\.id/, 'room selection must handle an empty room list')
assert.match(internalChat, /const firstMessage = messages\.value\[0\][\s\S]*?if \(!firstMessage\) return[\s\S]*?const firstMessageId = firstMessage\.id/, 'pagination must guard an empty message list')

console.log('Frontend regression checks passed: type exports, API/logout behavior, internal-chat strict guards, and ref indexing.')
