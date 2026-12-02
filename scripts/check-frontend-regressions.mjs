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

const productsPage = read('app/pages/admin/products.vue')
assert.match(productsPage, /v-if="canStock" class="add-product-button"/, 'new-product creation must be Admin/Dev only')
assert.match(productsPage, /function addProductBatch\(\)[\s\S]*?if \(!canStock\.value\) return[\s\S]*?batchDrafts\.value\.push/, 'only Admin/Dev may add batch rows')
assert.match(productsPage, /watch\(\(\) => productForm\.value\.price[\s\S]*?if \(!batch\.priceManuallySet\) batch\.price = normalizeBatchDraftValue\(price\)/, 'main price must auto-fill batch prices unless manually overridden')
assert.match(productsPage, /:key="batch\.key" class="product-batch-draft"/, 'batch form rows must keep stable identity when rows are removed')
assert.match(productsPage, /:placeholder="t\('batchPriceAutoFromMain'\)"/, 'batch price autofill hint must be localized')
assert.match(productsPage, /v-model="batch\.quantity" type="number"[^>]*required/, 'each batch quantity must be required')
assert.match(productsPage, /function normalizeBatchDraftValue\(value: unknown\): string \{[\s\S]*?String\(value\)\.trim\(\)/, 'numeric v-model values must be normalized before string operations')
assert.doesNotMatch(productsPage, /batch\.(?:quantity|price)\.trim\(\)/, 'batch quantity/price may be numbers at runtime; do not call trim directly')
const normalizerBody = productsPage.match(/function normalizeBatchDraftValue\(value: unknown\): string \{([\s\S]*?)\n\}/)?.[1]
assert.ok(normalizerBody, 'batch draft value normalizer must be present')
const normalizeBatchDraftValue = new Function('value', normalizerBody)
assert.equal(normalizeBatchDraftValue(12), '12')
assert.equal(normalizeBatchDraftValue(0), '0')
assert.equal(normalizeBatchDraftValue('  4.50  '), '4.50')
assert.equal(normalizeBatchDraftValue(null), '')
assert.equal(normalizeBatchDraftValue(undefined), '')
assert.match(productsPage, /v-model="batch\.colorName" required/, 'each batch color must be required')
assert.match(productsPage, /onBatchPhotoSelected\(index, \$event\)/, 'batch photo must be attached to the corresponding row')
assert.match(productsPage, /api\.uploadProductBatchImage\(productId, batchId, photo\)/, 'batch photos must be persisted against their batch IDs')
const adminApiComposable = read('app/composables/useAdminApi.ts')
assert.match(adminApiComposable, /uploadProductBatchImage\(productId: string, batchId: string, file: File\)/, 'batch photo upload API helper is required')

console.log('Frontend regression checks passed: type exports, API/logout behavior, internal-chat guards, batch numeric normalization, and batch creation behavior.')
