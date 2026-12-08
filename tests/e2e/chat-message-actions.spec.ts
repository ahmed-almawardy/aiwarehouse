import { expect, test, type Page } from '@playwright/test'
import { mockRealtime, type RealtimeCommand } from './helpers/mock-realtime'

const conversationId = '1cc1a5cf-7d52-4c7b-a5f5-8f7e9c1f43a1'
const userMessageId = '2dd2a6df-8e63-4d8c-b6a6-9f8e0d2a54b2'
const originalAssistantId = '3ee3b7e0-9f74-4e9d-87b7-a09f1e3b65c3'

const conversation = {
  id: conversationId,
  title: 'Catalog question',
  created_at: '2026-11-14T10:00:00+00:00',
  updated_at: '2026-11-14T10:01:00+00:00'
}

/** The assistant page reads chats over the realtime socket (conversation.*, memory.*) and sends text edits with
 *  `conversation.send_text` + `message_id`; only the session check is plain HTTP. */
async function mockChatApi(page: Page, role: 'admin' | 'dev' | 'moderator' | 'normal') {
  const editRequests: RealtimeCommand[] = []
  let responseNumber = 0

  await page.route(/\/api\/v1\/auth\/me$/, route => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ id: 'user-1', email: `${role}@example.test`, role, is_active: true })
  }))

  await mockRealtime(page, command => {
    switch (command.type) {
      case 'conversation.list':
        return { items: [{ ...conversation, preview: 'Find the product price' }] }
      case 'conversation.get':
        return {
          conversation: {
            ...conversation,
            messages: [
              { id: userMessageId, role: 'user', content: 'Find the product price', mode: 'database', created_at: '2026-11-14T10:00:00+00:00' },
              {
                id: originalAssistantId, role: 'assistant', content: 'Original response',
                response: { type: 'database_answer', answer: 'Original response' }, created_at: '2026-11-14T10:01:00+00:00'
              }
            ]
          }
        }
      case 'memory.settings.get':
        return { enabled: false }
      case 'conversation.send_text': {
        editRequests.push(command)
        responseNumber += 1
        const answer = `Regenerated response ${responseNumber}`
        return {
          conversation: { ...conversation, updated_at: `2026-11-14T10:0${responseNumber + 1}:00+00:00` },
          user_message: {
            id: userMessageId, role: 'user', content: String(command.message || 'Updated prompt'), mode: 'database',
            created_at: `2026-11-14T10:0${responseNumber}:00+00:00`
          },
          assistant_message: {
            id: `4ff4c8f1-af85-4f0e-98c8-b1a02f4c76d${responseNumber}`, role: 'assistant', content: answer,
            response: { type: 'database_answer', answer }, created_at: `2026-11-14T10:0${responseNumber + 1}:00+00:00`
          },
          result: { type: 'database_answer', answer }
        }
      }
      default:
        return { items: [] } // memory.list, notifications and other reads the page makes on load
    }
  })

  // Arabic is the default language; these checks read the English labels.
  await page.context().addCookies([{ name: 'aiwarehouse_locale', value: 'en', url: test.info().project.use.baseURL || 'http://127.0.0.1:3000' }])
  await page.goto('/assistant')
  await page.getByRole('button', { name: /Catalog question/ }).click()
  await expect(page.getByText('Original response')).toBeVisible()

  return { editRequests }
}

test('Admin can resend and edit a sent message, regenerating its following answer', async ({ page }) => {
  const { editRequests } = await mockChatApi(page, 'admin')

  await expect(page.getByRole('button', { name: 'Resend message and regenerate answer' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Edit', exact: true })).toBeVisible()

  await page.getByRole('button', { name: 'Resend message and regenerate answer' }).click()
  await expect(page.getByText('Regenerated response 1')).toBeVisible()
  await expect(page.getByText('Original response')).toHaveCount(0)

  await page.getByRole('button', { name: 'Edit', exact: true }).click()
  const editor = page.getByRole('textbox', { name: 'Edit sent message' })
  await editor.fill('Find the updated product price')
  await page.getByRole('button', { name: 'Save & regenerate' }).click()

  await expect(page.getByText('Regenerated response 2')).toBeVisible()
  await expect(page.getByText('Find the updated product price')).toBeVisible()
  expect(editRequests).toHaveLength(2)
  for (const command of editRequests) expect(command.message_id).toBe(userMessageId)
  expect(editRequests[1]?.message).toBe('Find the updated product price')
})

test('Dev can edit and regenerate sent chat messages', async ({ page }) => {
  await mockChatApi(page, 'dev')
  await expect(page.getByRole('button', { name: 'Resend message and regenerate answer' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Edit', exact: true })).toBeVisible()
})

for (const role of ['moderator'] as const) {
  test(`${role} can read chat history but cannot edit or regenerate sent messages`, async ({ page }) => {
    await mockChatApi(page, role)
    await expect(page.getByText('Find the product price')).toBeVisible()
    await expect(page.getByText('Original response')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Resend message and regenerate answer' })).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Edit', exact: true })).toHaveCount(0)
  })
}

test('normal users are sent to Products instead of the assistant (staff only)', async ({ page }) => {
  await page.route(/\/api\/v1\/auth\/me$/, route => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ id: 'user-1', email: 'normal@example.test', role: 'normal', is_active: true })
  }))
  await mockRealtime(page, () => ({ items: [] }))
  await page.goto('/assistant')
  await expect(page).toHaveURL(/\/admin\/products/)
})
