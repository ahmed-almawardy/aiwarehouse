<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  ArrowUp,
  Barcode,
  Bot,
  BrainCircuit,
  ChevronRight,
  Database,
  FileImage,
  Image as ImageIcon,
  LoaderCircle,
  Menu,
  MessageSquarePlus,
  MessageSquareText,
  Paperclip,
  Pencil,
  RefreshCw,
  Check,
  Search,
  ShieldCheck,
  Sparkles,
  LayoutDashboard,
  PackageSearch,
  ChartColumn,
  CalendarDays,
  Mic,
  MicOff,
  Trash2,
  LogOut,
  X
} from '@lucide/vue'
import type {
  AdminUser,
  ChatMessage,
  ChatTurnResponse,
  ConversationDetail,
  CurrentUser,
  ConversationSummary,
  MemorySettings,
  SearchMode,
  SearchResponse,
  UserMemory,
  UserRole
} from '../types/catalog'
import { useChatApi } from '../composables/useChatApi'
import AppPreferencesControl from '../components/AppPreferencesControl.vue'
import { useAppPreferences } from '../composables/useAppPreferences'
import type { WebSocketRpcEvent } from '../utils/websocket-rpc'

useSeoMeta({
  title: 'AI Warehouse — Product Assistant',
  description: 'Search your product catalog using photos and barcodes, with personalized chat history.'
})

const api = useChatApi()
const route = useRoute()
const { locale, intlLocale, t } = useAppPreferences()
const {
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
} = api

function createInitialMessages(): ChatMessage[] {
  return [{ id: 'welcome', role: 'assistant', text: t('initialGreeting') }]
}

const mode = ref<SearchMode>('image')
const messages = ref<ChatMessage[]>(createInitialMessages())
const selectedFile = ref<File | null>(null)
const previewUrl = ref<string | undefined>()
const barcode = ref('')
const note = ref('')
const isSubmitting = ref(false)
const editingMessageId = ref<string | null>(null)
const editingMessageText = ref('')
const replayingMessageId = ref<string | null>(null)
const workspaceScrollShift = ref(0)
let lastChatScrollTop = 0
const mobileSidebarOpen = ref(false)
const fileInputRef = ref<HTMLInputElement | null>(null)
const bottomRef = ref<HTMLElement | null>(null)
const objectUrls: string[] = []

const conversations = ref<ConversationSummary[]>([])
const activeConversationId = ref<string | null>(null)
const activeConversationTitle = ref('')
const conversationsLoading = ref(false)
const historyError = ref('')
const loadingConversationId = ref<string | null>(null)

const memoryPanelOpen = ref(false)
const memoryEnabled = ref(false)
const memoryItems = ref<UserMemory[]>([])
const memoryLoading = ref(false)
const memorySaving = ref(false)
const memoryError = ref('')
const currentUser = ref<CurrentUser | null>(null)
const userRole = computed(() => currentUser.value?.role || 'normal')
const canManageUsers = computed(() => ['admin', 'dev'].includes(userRole.value))
const canAccessChatbot = computed(() =>
  ['dev', 'admin', 'moderator'].includes(userRole.value)
)
const accessChecked = ref(false)
const canEditChatMessages = computed(() => ['admin', 'dev'].includes(userRole.value))
const canGenerateReports = computed(() => ['admin', 'dev'].includes(userRole.value))
const customReportDate = ref('')
const reportDateMax = computed(() => new Intl.DateTimeFormat('en-CA', { timeZone: 'Africa/Cairo' }).format(new Date()))
const databaseAccessSummary = computed(() => {
  if (userRole.value === 'normal') return t('readOnlyCatalogAccess')
  if (['admin', 'dev'].includes(userRole.value)) return t('manageProductsAndRoles')
  return t('readOnlyProductsDashboard')
})
const rolePanelOpen = ref(false)
const voiceListening = ref(false)
const voiceBusy = ref(false)
const voiceStatus = ref('')
let activeRecorder: MediaRecorder | null = null
let activeMediaStream: MediaStream | null = null
let voiceChunks: Blob[] = []
let voiceComponentUnmounting = false
const voiceSupported = computed(() => import.meta.client && userRole.value === 'dev' &&
  typeof MediaRecorder !== 'undefined' && !!navigator.mediaDevices?.getUserMedia)
const voiceButtonTitle = computed(() => {
  if (!import.meta.client) return t('microphone')
  if (!window.isSecureContext) return t('voiceHttpsRequired')
  return voiceSupported.value ? t('microphone') : t('voiceUnsupported')
})
const adminUsers = ref<AdminUser[]>([])
const adminLoading = ref(false)
const adminError = ref('')
const roleSavingUserId = ref<string | null>(null)
const superadminSavingUserId = ref<string | null>(null)
let chatRealtimeConnection: ReturnType<typeof api.connectRealtime> | null = null
let conversationSyncTimer: ReturnType<typeof setTimeout> | undefined

function createId(): string {
  return globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`
}

function addAssistantMessage(text: string, error = false) {
  messages.value.push({ id: createId(), role: 'assistant', text, error })
}

function clearObjectUrls() {
  for (const url of objectUrls.splice(0)) URL.revokeObjectURL(url)
  previewUrl.value = undefined
}

onBeforeUnmount(() => {
  if (conversationSyncTimer) clearTimeout(conversationSyncTimer)
  conversationSyncTimer = undefined
  chatRealtimeConnection?.stop()
  chatRealtimeConnection = null
  clearObjectUrls()
  voiceComponentUnmounting = true
  if (activeRecorder && activeRecorder.state !== 'inactive') activeRecorder.stop()
  activeMediaStream?.getTracks().forEach(track => track.stop())
  activeMediaStream = null
  if (import.meta.client && 'speechSynthesis' in window) window.speechSynthesis.cancel()
})

watch([messages, isSubmitting], async () => {
  await nextTick()
  bottomRef.value?.scrollIntoView({ behavior: 'smooth', block: 'end' })
}, { deep: true })

watch(locale, () => {
  if (!activeConversationId.value && messages.value.length === 1 && messages.value[0]?.id === 'welcome') {
    messages.value[0] = { ...messages.value[0], text: t('initialGreeting') }
  }
})

const recentGroups = computed(() => {
  const now = new Date()
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const startYesterday = startToday - 24 * 60 * 60 * 1000
  const startLastWeek = startToday - 7 * 24 * 60 * 60 * 1000
  const groups = [
    { label: t('todayGroup'), items: [] as ConversationSummary[] },
    { label: t('yesterdayGroup'), items: [] as ConversationSummary[] },
    { label: t('lastSevenDays'), items: [] as ConversationSummary[] },
    { label: t('olderGroup'), items: [] as ConversationSummary[] }
  ]

  for (const conversation of conversations.value) {
    const timestamp = new Date(conversation.updated_at || conversation.created_at || Date.now()).getTime()
    if (timestamp >= startToday) groups[0]!.items.push(conversation)
    else if (timestamp >= startYesterday) groups[1]!.items.push(conversation)
    else if (timestamp >= startLastWeek) groups[2]!.items.push(conversation)
    else groups[3]!.items.push(conversation)
  }

  return groups.filter(group => group.items.length > 0)
})

function formatConversationTime(value?: string): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const today = new Date()
  if (date.toDateString() === today.toDateString()) {
    return date.toLocaleTimeString(intlLocale.value, { hour: 'numeric', minute: '2-digit' })
  }
  return date.toLocaleDateString(intlLocale.value, { month: 'short', day: 'numeric' })
}

function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return

  if (!file.type.startsWith('image/')) {
    addAssistantMessage('يرجى إرفاق صورة بصيغة PNG أو JPG أو WebP.', true)
    input.value = ''
    return
  }

  if (file.size > 15 * 1024 * 1024) {
    addAssistantMessage('حجم الصورة أكبر من 15 ميجابايت. يرجى إرفاق صورة أصغر.', true)
    input.value = ''
    return
  }

  if (previewUrl.value) {
    URL.revokeObjectURL(previewUrl.value)
    const previousIndex = objectUrls.indexOf(previewUrl.value)
    if (previousIndex >= 0) objectUrls.splice(previousIndex, 1)
  }
  const objectUrl = URL.createObjectURL(file)
  objectUrls.push(objectUrl)
  selectedFile.value = file
  previewUrl.value = objectUrl
}

function removeAttachment() {
  if (previewUrl.value) {
    URL.revokeObjectURL(previewUrl.value)
    const index = objectUrls.indexOf(previewUrl.value)
    if (index >= 0) objectUrls.splice(index, 1)
  }
  selectedFile.value = null
  previewUrl.value = undefined
  if (fileInputRef.value) fileInputRef.value.value = ''
}

function unwrapResponse(response: SearchResponse): SearchResponse {
  return response.result ?? response
}

function assistantReply(response?: SearchResponse): string {
  if (!response) return 'تم حفظ هذه الرسالة في المحادثة.'
  const data = unwrapResponse(response)
  if (data.type === 'barcode_match') return 'تم العثور على المنتج المطابق باستخدام الباركود.'
  if (data.type === 'barcode_scan') return 'قرأت الباركود من الصورة وبحثت عنه في الكتالوج.'
  if (data.type === 'image_match' || data.products?.length) return 'وجدت منتجات متطابقة بصرياً في الكتالوج.'
  if (data.type === 'product_creation_pending') return 'أنشأت وصف المنتج وثلاث صور. أرسل السعر والكمية لإكمال إنشاء المنتج.'
  if (data.type === 'product_created') return 'تم إنشاء المنتج كمسودة بعد تأكيد السعر والكمية.'
  if (data.type === 'product_approval_pending') return data.message || 'تم إرسال طلب إنشاء المنتج إلى المدير العام للموافقة.'
  if (data.type === 'product_approval_unavailable') return data.message || 'تعذر إرسال طلب الموافقة. لم يتم إنشاء المنتج.'
  if (data.type === 'product_activity_report') return 'تم إنشاء تقرير نشاط المنتجات. يمكنك تنزيل ملفات PDF وExcel والرسم البياني من المرفقات.'
  if (data.type === 'report_request_clarification' || data.type === 'report_permission_denied') return data.message || 'يرجى تحديد فترة التقرير.'
  if (data.type === 'generated') return 'لم أجد منتجاً مطابقاً، لذلك أنشأت ثلاث صور بديلة.'
  if (data.type === 'not_found') return 'لم أجد منتجاً مسجلاً بهذا الباركود.'
  if (data.type === 'existing') return 'وجدت صورة موجودة بالفعل في الكتالوج.'
  return 'إليك نتائج البحث.'
}

function mapServerMessage(message: ConversationDetail['messages'][number]): ChatMessage {
  return {
    id: message.id,
    role: message.role === 'user' ? 'user' : 'assistant',
    text: message.content || '',
    createdAt: message.created_at,
    mode: message.mode || undefined,
    barcode: message.barcode || undefined,
    attachmentName: message.attachment_name || undefined,
    attachmentUrl: message.attachment_url ? api.apiUrl(message.attachment_url) : undefined,
    response: message.response && !['dev_assistant_rejected', 'dev_assistant_clarification'].includes(message.response.type || '') ? message.response : undefined,
    error: message.error || false
  }
}

async function refreshConversations() {
  conversationsLoading.value = true
  historyError.value = ''
  try {
    conversations.value = await listConversations()
  } catch (error) {
    historyError.value = error instanceof Error ? error.message : 'تعذر تحميل المحادثات الأخيرة.'
  } finally {
    conversationsLoading.value = false
  }
}

async function syncActiveConversation() {
  if (!activeConversationId.value || isSubmitting.value || loadingConversationId.value) return
  const conversationId = activeConversationId.value
  try {
    const detail = await getConversation(conversationId)
    if (activeConversationId.value !== conversationId) return
    const serverMessages = detail.messages.filter(message => message.role !== 'system')
    const currentVisibleMessages = messages.value.filter(message => message.id !== 'welcome')
    const lastVisibleId = currentVisibleMessages[currentVisibleMessages.length - 1]?.id
    const lastServerId = serverMessages[serverMessages.length - 1]?.id
    if (serverMessages.length !== currentVisibleMessages.length || lastVisibleId !== lastServerId) {
      messages.value = serverMessages.map(mapServerMessage)
      if (messages.value.length === 0) messages.value = createInitialMessages()
      activeConversationTitle.value = detail.title || activeConversationTitle.value
    }
  } catch {
    // Reconnect and the next committed conversation event will retry the snapshot.
  }
}

function handleChatRealtimeEvent(event: WebSocketRpcEvent) {
  if (event.type !== 'conversation_changed') return
  const changedId = typeof event.conversation_id === 'string' ? event.conversation_id : ''
  void refreshConversations()
  if (changedId && changedId === activeConversationId.value) {
    if (event.operation === 'DELETE') {
      activeConversationId.value = null
      activeConversationTitle.value = ''
      messages.value = createInitialMessages()
      return
    }
    if (conversationSyncTimer) clearTimeout(conversationSyncTimer)
    // Coalesce the user + assistant row notifications from one AI turn.
    conversationSyncTimer = setTimeout(() => { void syncActiveConversation() }, 120)
  }
}

async function openConversation(conversation: ConversationSummary) {
  if (isSubmitting.value || loadingConversationId.value) return
  loadingConversationId.value = conversation.id
  historyError.value = ''
  try {
    const detail = await getConversation(conversation.id)
    clearObjectUrls()
    activeConversationId.value = detail.id
    activeConversationTitle.value = detail.title || conversation.title
    messages.value = detail.messages
      .filter(message => message.role !== 'system')
      .map(mapServerMessage)
    if (messages.value.length === 0) messages.value = createInitialMessages()
    mobileSidebarOpen.value = false
  } catch (error) {
    historyError.value = error instanceof Error ? error.message : 'تعذر فتح هذه المحادثة.'
  } finally {
    loadingConversationId.value = null
  }
}

function startNewChat() {
  if (isSubmitting.value) return
  clearObjectUrls()
  activeConversationId.value = null
  activeConversationTitle.value = ''
  messages.value = createInitialMessages()
  selectedFile.value = null
  barcode.value = ''
  note.value = ''
  mode.value = 'image'
  mobileSidebarOpen.value = false
  if (fileInputRef.value) fileInputRef.value.value = ''
}

async function removeConversation(conversation: ConversationSummary) {
  if (!window.confirm(t('confirmDeleteConversation').replace('{title}', conversation.title))) return
  try {
    await deleteConversation(conversation.id)
    conversations.value = conversations.value.filter(item => item.id !== conversation.id)
    if (activeConversationId.value === conversation.id) startNewChat()
  } catch (error) {
    historyError.value = error instanceof Error ? error.message : 'تعذر حذف هذه المحادثة.'
  }
}

function mapTurnMessage(
  message: NonNullable<ChatTurnResponse['assistant_message']>,
  fallbackResponse?: SearchResponse
): ChatMessage {
  const response = message.response || fallbackResponse
  return {
    id: message.id,
    role: message.role === 'user' ? 'user' : 'assistant',
    text: message.content || (message.role === 'assistant' ? assistantReply(response) : ''),
    createdAt: message.created_at,
    mode: message.mode || undefined,
    barcode: message.barcode || undefined,
    attachmentName: message.attachment_name || undefined,
    attachmentUrl: message.attachment_url ? api.apiUrl(message.attachment_url) : undefined,
    response: response || undefined,
    error: message.error || false
  }
}

async function submitSearch() {
  if (isSubmitting.value) return

  const messageText = note.value.trim()
  const reportIntent = /\b(report|reports|export|pdf|excel|xlsx|chart|charts|graph|activity|product\s+(?:activity|changes?|history)|(?:changes?|history)\s+(?:to|in|of)\s+products)\b|تقرير|تقارير|حركة المنتجات|تغييرات المنتجات|حركة المخزون|تغييرات المخزون|سجل المخزون|رسم بياني|مخطط/i.test(messageText)
  const productMutationIntent = /\b(restock|re-stock|replenish)\b|\bstock\s+(?:(?:the|this|a)\s+)?(?:product|item)\b|\b(make|mark)\b.{0,35}\b(?:product|item|it|this)\b.{0,25}\b(?:in\s+stock|stock)\b|\b(update|change|modify|edit|set|adjust|increase|decrease|raise|lower|boost|reduce)\b.{0,45}\b(price|cost|quantity|qty|stock|inventory)\b|\b(price|cost|quantity|qty|stock|inventory)\b.{0,35}\b(increase|decrease|raise|lower|restock|replenish|set|change|update)\b|أعد\s*تخزين|اعادة\s*تخزين|اعد\s*تخزين|خزن|خزّن|زود\s*(?:ال)?(?:كمية|مخزون|سعر)|زد\s*(?:ال)?(?:كمية|مخزون|سعر)|ارفع\s*(?:ال)?(?:كمية|مخزون|سعر)|خفض\s*(?:ال)?(?:كمية|مخزون|سعر)|قلل\s*(?:ال)?(?:كمية|مخزون|سعر)|حدّث\s*(?:ال)?(?:كمية|مخزون|سعر)|حدث\s*(?:ال)?(?:كمية|مخزون|سعر)|اجعل\s*(?:ال)?منتج\s*(?:متوفر|في\s*المخزون)/i.test(messageText)
  if ((reportIntent || productMutationIntent) && !selectedFile.value && !barcode.value.trim()) mode.value = 'database'

  if (mode.value === 'image' && !selectedFile.value && (!activeConversationId.value || !note.value.trim())) {
    addAssistantMessage('أرفق صورة للبحث، أو اكتب السعر والكمية رداً على سؤال إنشاء المنتج في المحادثة الحالية.', true)
    return
  }

  if (mode.value === 'barcode' && !barcode.value.trim() && !selectedFile.value) {
    addAssistantMessage('أدخل رقم الباركود أو أرفق صورة واضحة له.', true)
    return
  }

  if (mode.value === 'database' && !note.value.trim()) {
    addAssistantMessage('اكتب سؤالك عن الكتالوج أو صف التغيير المطلوب في قاعدة البيانات.', true)
    return
  }

  const fileForRequest = selectedFile.value
  const barcodeForRequest = barcode.value.trim()
  const attachmentUrl = previewUrl.value
  const requestMode = mode.value
  const userText = requestMode === 'image'
    ? (note.value.trim() || (fileForRequest ? 'Search the catalog using this product photo.' : 'Continue the pending product creation.'))
    : requestMode === 'database'
      ? note.value.trim()
      : (barcodeForRequest
          ? `Find barcode ${barcodeForRequest}`
          : (note.value.trim() || 'Read this barcode and find its product.'))

  isSubmitting.value = true
  try {
    if (!activeConversationId.value) {
      const conversation = await createConversation(userText.slice(0, 64) || 'Product search')
      activeConversationId.value = conversation.id
      activeConversationTitle.value = conversation.title || userText.slice(0, 64)
    }

    const optimisticId = createId()
    messages.value.push({
      id: optimisticId,
      role: 'user',
      text: userText,
      mode: requestMode,
      barcode: barcodeForRequest || undefined,
      attachmentName: fileForRequest?.name,
      attachmentUrl
    })

    selectedFile.value = null
    previewUrl.value = undefined
    barcode.value = ''
    note.value = ''

    const conversationId = activeConversationId.value
    if (!conversationId) throw new Error('تعذر إنشاء محادثة. يرجى المحاولة مرة أخرى.')

    const turn = await sendMessage(conversationId, {
      message: userText,
      mode: requestMode,
      barcode: barcodeForRequest || undefined,
      file: fileForRequest
    })

    const response = turn.assistant_message?.response || turn.result || turn.response
    if (turn.user_message) {
      const index = messages.value.findIndex(message => message.id === optimisticId)
      if (index >= 0) messages.value[index] = mapTurnMessage(turn.user_message)
    }

    if (turn.assistant_message) {
      messages.value.push(mapTurnMessage(turn.assistant_message, response))
    } else {
      messages.value.push({
        id: createId(),
        role: 'assistant',
        text: assistantReply(response),
        response
      })
    }

    if (turn.conversation) {
      activeConversationTitle.value = turn.conversation.title || activeConversationTitle.value
    }
    await refreshConversations()
  } catch (error) {
    const message = error instanceof Error ? error.message : 'حدث خطأ أثناء البحث. يرجى المحاولة مرة أخرى.'
    addAssistantMessage(message, true)
    await refreshConversations()
  } finally {
    isSubmitting.value = false
    if (fileInputRef.value) fileInputRef.value.value = ''
  }
}

function beginEditUserMessage(message: ChatMessage) {
  if (!canEditChatMessages.value || isSubmitting.value || message.role !== 'user') return
  editingMessageId.value = message.id
  editingMessageText.value = message.text
}

function cancelEditUserMessage() {
  editingMessageId.value = null
  editingMessageText.value = ''
}

function inferMessageMode(message: ChatMessage): SearchMode {
  if (message.mode) return message.mode
  if (/^find barcode\s+/i.test(message.text)) return 'barcode'
  const index = messages.value.findIndex(item => item.id === message.id)
  const previousAssistant = messages.value.slice(0, index).reverse().find(item => item.role === 'assistant')
  if (previousAssistant?.response?.type === 'product_creation_pending') return 'image'
  const nextAssistant = messages.value.slice(index + 1).find(item => item.role === 'assistant')
  if (nextAssistant?.response?.type === 'barcode_scan') return 'barcode'
  if (message.attachmentUrl) return 'image'
  return 'database'
}

async function replayUserMessage(message: ChatMessage, editedText = message.text) {
  if (!canEditChatMessages.value || isSubmitting.value || !activeConversationId.value) return
  const content = editedText.trim()
  if (!content) {
    addAssistantMessage('A message cannot be empty. Enter a message before regenerating the answer.', true)
    return
  }

  const messageIndex = messages.value.findIndex(item => item.id === message.id && item.role === 'user')
  if (messageIndex < 0) return

  const requestMode = inferMessageMode(message)
  const inferredBarcode = requestMode === 'barcode'
    ? (content.match(/^find barcode\s+(.+)$/i)?.[1]?.trim() || message.barcode)
    : undefined
  const conversationId = activeConversationId.value
  const updatedMessage: ChatMessage = { ...message, text: content, error: false }

  // Mirror the server's branch replacement immediately: hide the old answer
  // and every later turn while the selected prompt is being re-executed.
  messages.value = [...messages.value.slice(0, messageIndex), updatedMessage]
  cancelEditUserMessage()
  replayingMessageId.value = message.id
  isSubmitting.value = true

  try {
    const turn = await sendMessage(conversationId, {
      message: content,
      mode: requestMode,
      barcode: inferredBarcode,
      messageId: message.id
    })
    if (turn.user_message) {
      const refreshedUser = mapTurnMessage(turn.user_message)
      const currentIndex = messages.value.findIndex(item => item.id === message.id)
      if (currentIndex >= 0) messages.value[currentIndex] = refreshedUser
    }
    const response = turn.assistant_message?.response || turn.result || turn.response
    if (turn.assistant_message) {
      messages.value.push(mapTurnMessage(turn.assistant_message, response))
    } else {
      messages.value.push({ id: createId(), role: 'assistant', text: assistantReply(response), response })
    }
    if (turn.conversation) activeConversationTitle.value = turn.conversation.title || activeConversationTitle.value
    await refreshConversations()
  } catch (error) {
    addAssistantMessage(error instanceof Error ? error.message : 'Could not regenerate the answer. Please try again.', true)
    await refreshConversations()
  } finally {
    isSubmitting.value = false
    replayingMessageId.value = null
  }
}

function onChatScroll(event: Event) {
  const target = event.target as HTMLElement
  const nextScrollTop = target.scrollTop
  const delta = nextScrollTop - lastChatScrollTop
  if (Math.abs(delta) >= 8) {
    const direction = Math.sign(delta)
    workspaceScrollShift.value = Math.max(-42, Math.min(42, workspaceScrollShift.value + direction * 14))
    lastChatScrollTop = nextScrollTop
  }
}

function setMode(nextMode: SearchMode) {
  mode.value = nextMode
  if (nextMode === 'database') {
    removeAttachment()
    barcode.value = ''
  }
}

async function sendQuickReport(period: 'today' | 'week' | 'month' | 'year') {
  if (!canGenerateReports.value || isSubmitting.value) return
  const labels = {
    today: 'today',
    week: 'this week',
    month: 'this month',
    year: 'this year'
  }
  mode.value = 'database'
  note.value = `Generate a product activity report for ${labels[period]} in PDF, Excel and chart formats.`
  await nextTick()
  await submitSearch()
}

async function sendCustomDayReport() {
  const requestedDate = customReportDate.value.trim()
  if (!canGenerateReports.value || isSubmitting.value || !requestedDate || requestedDate > reportDateMax.value) return
  mode.value = 'database'
  note.value = `Generate a product activity report for ${requestedDate} in PDF, Excel and chart formats.`
  await nextTick()
  await submitSearch()
}

async function loadCurrentUser() {
  try {
    currentUser.value = await getCurrentUser()
  } catch {
    currentUser.value = null
  }
}

async function signOut() {
  const serverLogoutConfirmed = await logout()
  currentUser.value = null
  await navigateTo(
    serverLogoutConfirmed
      ? { path: '/login' }
      : { path: '/login', query: { logout_pending: '1' } },
    { replace: true }
  )
}

async function openRolePanel() {
  if (!canManageUsers.value) return
  rolePanelOpen.value = true
  adminError.value = ''
  adminLoading.value = true
  try {
    adminUsers.value = await listAdminUsers()
  } catch (error) {
    adminError.value = error instanceof Error ? error.message : 'Could not load user accounts.'
  } finally {
    adminLoading.value = false
  }
}

async function changeUserRole(user: AdminUser, event: Event) {
  const select = event.target as HTMLSelectElement
  const nextRole = select.value as UserRole
  const previousRole = user.role
  if (nextRole === previousRole) return

  roleSavingUserId.value = user.id
  adminError.value = ''
  try {
    const updated = await updateUserRole(user.id, nextRole)
    Object.assign(user, updated)
    if (currentUser.value && currentUser.value.id === updated.id) {
      currentUser.value = { ...currentUser.value, role: updated.role }
    }
  } catch (error) {
    select.value = previousRole
    adminError.value = error instanceof Error ? error.message : 'Could not update the user role.'
  } finally {
    roleSavingUserId.value = null
  }
}

async function changeUserSuperadmin(account: AdminUser, event: Event) {
  const checkbox = event.target as HTMLInputElement
  const nextValue = checkbox.checked
  const previousValue = account.is_superadmin
  if (account.role !== 'admin' || userRole.value !== 'dev') {
    checkbox.checked = previousValue
    return
  }
  superadminSavingUserId.value = account.id
  adminError.value = ''
  try {
    const updated = await updateUserSuperadmin(account.id, nextValue)
    Object.assign(account, updated)
  } catch (error) {
    checkbox.checked = previousValue
    adminError.value = error instanceof Error ? error.message : 'Could not update the superadmin flag.'
  } finally {
    superadminSavingUserId.value = null
  }
}

function handleComposerKeydown(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    void submitSearch()
  }
}

async function loadMemoryStatus() {
  try {
    const settings = await getMemorySettings()
    memoryEnabled.value = settings.enabled
  } catch {
    // The memory panel will show the API/authentication error when opened.
  }
}

async function openMemoryPanel() {
  memoryPanelOpen.value = true
  memoryError.value = ''
  memoryLoading.value = true
  try {
    const [settings, items] = await Promise.all([
      getMemorySettings(),
      listMemories()
    ])
    memoryEnabled.value = settings.enabled
    memoryItems.value = items
  } catch (error) {
    memoryError.value = error instanceof Error ? error.message : 'Could not load personalization memory.'
  } finally {
    memoryLoading.value = false
  }
}

async function toggleMemory() {
  memorySaving.value = true
  memoryError.value = ''
  try {
    const settings: MemorySettings = await updateMemorySettings(!memoryEnabled.value)
    memoryEnabled.value = settings.enabled
    // Keep showing saved items while disabled so the user can still inspect/delete them.
    memoryItems.value = await listMemories()
  } catch (error) {
    memoryError.value = error instanceof Error ? error.message : 'Could not update memory settings.'
  } finally {
    memorySaving.value = false
  }
}

async function removeSavedMemory(memory: UserMemory) {
  if (!window.confirm(t('confirmDeleteMemory'))) return
  try {
    await deleteMemory(memory.id)
    memoryItems.value = memoryItems.value.filter(item => item.id !== memory.id)
  } catch (error) {
    memoryError.value = error instanceof Error ? error.message : 'Could not delete this memory.'
  }
}

async function clearAllMemories() {
  if (!window.confirm(t('confirmClearMemories'))) return
  try {
    await clearMemories()
    memoryItems.value = []
  } catch (error) {
    memoryError.value = error instanceof Error ? error.message : 'Could not clear memories.'
  }
}


function speakVoiceAnswer(answer: string) {
  if (!import.meta.client || !('speechSynthesis' in window) || !answer.trim()) return
  try {
    window.speechSynthesis.cancel()
    const utterance = new SpeechSynthesisUtterance(answer)
    utterance.lang = intlLocale.value
    utterance.rate = 1
    window.speechSynthesis.speak(utterance)
  } catch {
    // Text response remains available when the browser has no speech engine.
  }
}

async function submitDevVoiceCommand(command: string) {
  if (userRole.value !== 'dev' || voiceBusy.value || isSubmitting.value) return
  const clean = command.trim()
  if (!clean) return
  voiceBusy.value = true
  isSubmitting.value = true
  voiceStatus.value = t('voiceWorking')
  try {
    const response = await sendDevAssistantCommand(clean, locale.value, activeConversationId.value)
    activeConversationId.value = response.conversation.id
    activeConversationTitle.value = response.conversation.title || clean.slice(0, 64)
    messages.value.push(mapServerMessage(response.user_message), mapServerMessage(response.assistant_message))
    const spokenAnswer = response.assistant_message.content || response.result.answer || ''
    speakVoiceAnswer(spokenAnswer)
    voiceStatus.value = ''
    await refreshConversations()
  } catch (error) {
    const message = error instanceof Error ? error.message : t('voicePermission')
    voiceStatus.value = message
    addAssistantMessage(message, true)
  } finally {
    voiceBusy.value = false
    isSubmitting.value = false
  }
}

function audioFileExtension(mimeType: string): string {
  if (mimeType.includes('mp4')) return 'm4a'
  if (mimeType.includes('ogg')) return 'ogg'
  if (mimeType.includes('wav')) return 'wav'
  if (mimeType.includes('mpeg') || mimeType.includes('mp3')) return 'mp3'
  return 'webm'
}

async function transcribeAndSubmitVoice(blob: Blob) {
  if (voiceComponentUnmounting) return
  if (!blob.size) {
    voiceStatus.value = t('voiceNoSpeech')
    return
  }
  voiceBusy.value = true
  isSubmitting.value = true
  voiceStatus.value = t('voiceTranscribing')
  try {
    const mimeType = blob.type || 'audio/webm'
    const file = new File([blob], `catalogai-voice.${audioFileExtension(mimeType)}`, { type: mimeType })
    const transcription = await transcribeDevAudio(file, locale.value)
    const command = transcription.text?.trim()
    if (!command) {
      voiceStatus.value = t('voiceNoSpeech')
      return
    }
    // Release the transcription busy state before the command handler takes ownership.
    voiceBusy.value = false
    isSubmitting.value = false
    await submitDevVoiceCommand(command)
  } catch (error) {
    const message = error instanceof Error ? error.message : t('voiceTranscriptionError')
    voiceStatus.value = `${t('voiceTranscriptionError')}: ${message}`
    addAssistantMessage(voiceStatus.value, true)
  } finally {
    voiceBusy.value = false
    isSubmitting.value = false
  }
}

async function startVoiceCommand() {
  if (userRole.value !== 'dev') {
    voiceStatus.value = t('voiceOnlyDev')
    return
  }
  if (activeRecorder && activeRecorder.state === 'recording') {
    voiceStatus.value = t('voiceTranscribing')
    activeRecorder.stop()
    voiceListening.value = false
    return
  }
  if (!voiceSupported.value) {
    voiceStatus.value = window.isSecureContext ? t('voiceUnsupported') : t('voiceHttpsRequired')
    return
  }

  try {
    voiceStatus.value = t('voiceRequestingMic')
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    })
    activeMediaStream = stream
    voiceChunks = []

    const mimeCandidates = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus']
    const selectedMime = mimeCandidates.find(type => MediaRecorder.isTypeSupported(type))
    const recorder = selectedMime ? new MediaRecorder(stream, { mimeType: selectedMime }) : new MediaRecorder(stream)
    activeRecorder = recorder

    recorder.ondataavailable = (event: BlobEvent) => {
      if (event.data.size > 0) voiceChunks.push(event.data)
    }
    recorder.onerror = () => {
      voiceStatus.value = t('voiceRecordingError')
      voiceListening.value = false
      activeMediaStream?.getTracks().forEach(track => track.stop())
      activeMediaStream = null
      activeRecorder = null
    }
    recorder.onstop = () => {
      const completedBlob = new Blob(voiceChunks, { type: recorder.mimeType || 'audio/webm' })
      voiceChunks = []
      activeMediaStream?.getTracks().forEach(track => track.stop())
      activeMediaStream = null
      activeRecorder = null
      voiceListening.value = false
      if (!voiceComponentUnmounting) void transcribeAndSubmitVoice(completedBlob)
    }

    recorder.start(300)
    voiceListening.value = true
    voiceStatus.value = t('voiceListening')
  } catch (error) {
    voiceListening.value = false
    const name = error instanceof DOMException ? error.name : ''
    voiceStatus.value = name === 'NotAllowedError' || name === 'SecurityError'
      ? t('voicePermission')
      : name === 'NotFoundError'
        ? t('voiceNoMicrophone')
        : `${t('voiceRecordingError')}: ${error instanceof Error ? error.message : t('voicePermission')}`
    activeMediaStream?.getTracks().forEach(track => track.stop())
    activeMediaStream = null
    activeRecorder = null
  }
}



// onMounted(() => {
//   chatRealtimeConnection = api.connectRealtime(handleChatRealtimeEvent, () => {
//     // The server replays committed conversation changes after reconnect; no polling timer is needed.
//   })
//   void refreshConversations().then(async () => {
//     const requestedConversationId = typeof route.query.conversation_id === 'string'
//       ? route.query.conversation_id : ''
//     if (!requestedConversationId) return
//     const summary = conversations.value.find(item => item.id === requestedConversationId)
//     if (summary) await openConversation(summary)
//   })
//   void loadMemoryStatus()
//   void loadCurrentUser()
// })
// onMounted(async () => {
//   await loadCurrentUser()
//   accessChecked.value = true
//
//   if (!canAccessChatbot.value) {
//     await navigateTo('/admin/products', { replace: true })
//     return
//   }
//
//   await refreshConversations()
//
//   const requestedConversationId = typeof route.query.conversation_id === 'string'
//     ? route.query.conversation_id
//     : ''
//
//   if (requestedConversationId) {
//     const summary = conversations.value.find(
//       item => item.id === requestedConversationId
//     )
//
//     if (summary) {
//       await openConversation(summary)
//     }
//   }
//
//   void loadMemoryStatus()
//
//   conversationSyncTimer = setInterval(() => {
//     void syncActiveConversation()
//   }, 3500)
// })


onMounted(async () => {
  // Load the authenticated user's role before initializing chatbot functionality.
  await loadCurrentUser()
  accessChecked.value = true

  // Unauthenticated users must sign in.
  if (!currentUser.value) {
    await navigateTo('/login', { replace: true })
    return
  }

  // Only admin, dev, and moderator can access the chatbot.
  // Normal users and any other unauthorized roles go to the dashboard.
  if (!canAccessChatbot.value) {
    await navigateTo('/admin/dashboard', { replace: true })
    return
  }

  // Initialize chatbot functionality only after authorization succeeds.
  chatRealtimeConnection = api.connectRealtime(handleChatRealtimeEvent, () => {
    // The server replays committed conversation changes after reconnect.
  })

  await refreshConversations()

  const requestedConversationId =
    typeof route.query.conversation_id === 'string'
      ? route.query.conversation_id
      : ''

  if (requestedConversationId) {
    const summary = conversations.value.find(
      item => item.id === requestedConversationId
    )

    if (summary) {
      await openConversation(summary)
    }
  }

  void loadMemoryStatus()
})
</script>


<template>
<main v-if="accessChecked && canAccessChatbot" class="app-shell">
<!--<main  class="app-shell">-->
  <aside :class="['sidebar', { 'sidebar-open': mobileSidebarOpen }]">
      <div class="brand-lockup">
        <div class="brand-mark"><Sparkles :size="20" /></div>
        <div>
          <strong>Catalog<span>AI</span></strong>
          <small>{{ t('productAssistantUpper') }}</small>
        </div>
        <button class="icon-button close-sidebar" aria-label="Close menu" @click="mobileSidebarOpen = false">
          <X :size="18" />
        </button>
      </div>

      <button class="new-chat-button" @click="startNewChat">
        <MessageSquarePlus :size="17" /> {{ t('newChat') }}
      </button>

      <div class="recent-heading">
        <div class="sidebar-label">{{ t('recentChats') }}</div>
        <span class="recent-count">{{ conversations.length }}</span>
      </div>
      <div class="recent-chat-list">
        <div v-if="conversationsLoading && conversations.length === 0" class="sidebar-empty">{{ t('loading') }}</div>
        <div v-else-if="recentGroups.length === 0" class="sidebar-empty">{{ t('emptyChats') }}</div>
        <section v-for="group in recentGroups" :key="group.label" class="recent-group">
          <div class="recent-group-label">{{ group.label }}</div>
          <div
            v-for="conversation in group.items"
            :key="conversation.id"
            :class="['recent-chat-row', { selected: activeConversationId === conversation.id }]"
          >
            <button class="recent-chat-button" :title="conversation.title" @click="openConversation(conversation)">
              <MessageSquareText :size="14" />
              <span class="recent-chat-copy">
                <strong>{{ conversation.title || t('productSearchDefault') }}</strong>
                <small>{{ formatConversationTime(conversation.updated_at) }}</small>
              </span>
              <LoaderCircle v-if="loadingConversationId === conversation.id" :size="13" class="spin recent-loading" />
            </button>
            <button class="delete-chat-button" :title="t('deleteConversation')" :aria-label="t('deleteConversation')" @click.stop="removeConversation(conversation)">
              <Trash2 :size="13" />
            </button>
          </div>
        </section>
        <p v-if="historyError" class="sidebar-error">{{ historyError }}</p>
      </div>

      <div class="sidebar-divider memory-divider" />
      <div class="memory-card">
        <div class="memory-card-icon"><BrainCircuit :size="17" /></div>
        <div class="memory-card-copy">
          <strong>{{ t('memory') }}</strong>
          <small>{{ memoryEnabled ? t('memoryOn') : t('memoryOff') }}</small>
        </div>
        <button class="memory-open-button" :aria-label="t('manageMemory')" :title="t('manageMemory')" @click="openMemoryPanel">
          <ChevronRight :size="16" />
        </button>
      </div>
      <NuxtLink
        v-if="currentUser"
        class="admin-workspace-link"
        :to="userRole === 'normal' ? '/admin/products' : '/admin/dashboard'"
      >
        <LayoutDashboard :size="15" /> {{ userRole === 'normal' ? t('products') : t('openWorkspace') }} <PackageSearch :size="14" />
      </NuxtLink>
      <button v-if="canManageUsers" class="role-management-button" @click="openRolePanel">
        <ShieldCheck :size="15" /> {{ t('manageRoles') }}
      </button>
      <div class="sidebar-footer">
        <ShieldCheck :size="15" /><span>{{ t('privateWorkspace') }}</span>
      </div>
    </aside>

    <button
      v-if="mobileSidebarOpen"
      class="mobile-backdrop"
      :aria-label="t('closeNavigation')"
      @click="mobileSidebarOpen = false"
    />

    <section class="main-panel">
      <header class="topbar">
        <div class="topbar-left">
          <button class="icon-button mobile-menu" :aria-label="t('openNavigation')" @click="mobileSidebarOpen = true">
            <Menu :size="19" />
          </button>
          <div>
            <div class="page-title">{{ activeConversationTitle || t('productAssistant') }}</div>
            <div class="page-subtitle"><span class="online-dot" /> {{ t('appSubtitle') }}</div>
          </div>
        </div>
        <div class="topbar-actions">
          <AppPreferencesControl />
          <button class="memory-status" @click="openMemoryPanel">
            <BrainCircuit :size="14" /> {{ t('memory') }} {{ memoryEnabled ? t('memoryOn') : t('memoryOff') }}
          </button>
          <span v-if="currentUser" class="role-chip" :data-role="userRole">{{ t(userRole) }}</span>
          <button v-if="currentUser" class="memory-status" type="button" @click="signOut"><LogOut :size="14" /> {{ t('signOut') }}</button>
          <span class="secure-label"><ShieldCheck :size="14" /> {{ t('privateWorkspace') }}</span>
          <button class="new-chat-compact" @click="startNewChat">
            <MessageSquarePlus :size="16" /><span>{{ t('newChat') }}</span>
          </button>
        </div>
      </header>

      <div class="chat-scroll-area" @scroll.passive="onChatScroll">
        <div class="chat-inner">
          <div class="conversation-heading">
            <div class="assistant-avatar large"><Bot :size="23" /></div>
            <div>
              <div class="eyebrow">{{ t('assistantEyebrow') }}</div>
              <h1>{{ activeConversationTitle || t('welcomeTitle') }}</h1>
              <p>{{ t('welcomeDescription') }}</p>
            </div>
          </div>

          <div class="messages-list">
            <div
              v-for="message in messages"
              :key="message.id"
              :class="['message-row', message.role === 'user' ? 'user-row' : 'assistant-row']"
            >
              <div v-if="message.role === 'assistant'" class="assistant-avatar"><Bot :size="17" /></div>
              <div :class="['message-content', { 'user-content': message.role === 'user' }]">
                <div :class="[
                  'message-bubble',
                  message.role === 'user' ? 'user-bubble' : 'assistant-bubble',
                  { 'error-bubble': message.error }
                ]">
                  <p dir="auto">{{ message.text }}</p>
                  <div v-if="message.attachmentUrl" class="message-attachment">
                    <img :src="message.attachmentUrl" alt="Attached search image">
                    <span><FileImage :size="13" /> {{ message.attachmentName || 'Attached image' }}</span>
                  </div>
                </div>
                <div v-if="message.response" class="response-content">
                  <SearchResult :response="message.response" />
                </div>
                <div v-if="message.role === 'user' && canEditChatMessages && activeConversationId && message.id !== 'welcome'" class="message-action-row">
                  <template v-if="editingMessageId === message.id">
                    <textarea
                      v-model="editingMessageText"
                      class="message-edit-input"
                      rows="2"
                      :disabled="isSubmitting"
                      :aria-label="t('editSentMessage')"
                      @keydown.esc.prevent="cancelEditUserMessage"
                    />
                    <button class="message-action-button message-action-save" type="button" :disabled="isSubmitting || !editingMessageText.trim()" :aria-label="t('saveRegenerate')" :title="t('saveRegenerate')" @click="replayUserMessage(message, editingMessageText)">
                      <Check :size="14" /><span>{{ t('saveRegenerate') }}</span>
                    </button>
                    <button class="message-action-button" type="button" :disabled="isSubmitting" :aria-label="t('cancelEditing')" :title="t('cancelEditing')" @click="cancelEditUserMessage"><X :size="14" /></button>
                  </template>
                  <template v-else>
                    <button class="message-action-button" type="button" :disabled="isSubmitting" :aria-label="t('resendRegenerate')" :title="t('resendRegenerate')" @click="replayUserMessage(message)">
                      <RefreshCw :size="14" /><span>{{ replayingMessageId === message.id ? t('regenerating') : t('resend') }}</span>
                    </button>
                    <button class="message-action-button" type="button" :disabled="isSubmitting" :aria-label="t('edit')" :title="t('edit')" @click="beginEditUserMessage(message)">
                      <Pencil :size="14" /><span>{{ t('edit') }}</span>
                    </button>
                  </template>
                </div>
              </div>
            </div>

            <div v-if="isSubmitting" class="message-row assistant-row">
              <div class="assistant-avatar"><Bot :size="17" /></div>
              <div class="message-bubble assistant-bubble thinking-bubble">
                <LoaderCircle :size="16" class="spin" /><span>{{ voiceBusy ? t('voiceWorking') : t('searching') }}</span>
              </div>
            </div>
            <div ref="bottomRef" />
          </div>

          <div v-if="messages.length === 1" class="suggestion-row">
            <button @click="setMode('image')"><ImageIcon :size="15" /> {{ t('findPhoto') }}</button>
            <button @click="setMode('barcode')"><Barcode :size="15" /> {{ t('lookupBarcode') }}</button>
            <button @click="setMode('database')"><Database :size="15" /> {{ t('askDatabase') }}</button>
          </div>
        </div>
      </div>

      <div class="composer-area">
        <form class="composer" @submit.prevent="submitSearch">
          <div class="mode-switch" role="tablist" aria-label="Search method">
            <button
              type="button"
              role="tab"
              :aria-selected="mode === 'image'"
              :class="['mode-tab', { selected: mode === 'image' }]"
              @click="setMode('image')"
            >
              <ImageIcon :size="15" /> {{ t('photoSearch') }}
            </button>
            <button
              type="button"
              role="tab"
              :aria-selected="mode === 'barcode'"
              :class="['mode-tab', { selected: mode === 'barcode' }]"
              @click="setMode('barcode')"
            >
              <Barcode :size="16" /> {{ t('barcodeSearch') }}
            </button>
            <button v-if="userRole == 'dev'"
              type="button"
              role="tab"
              :aria-selected="mode === 'database'"
              :class="['mode-tab', { selected: mode === 'database' }]"
              @click="setMode('database')"
            >
              <Database :size="15" /> {{ t('databaseAssistant') }}
            </button>
          </div>

          <div v-if="canGenerateReports" class="report-quick-actions" :aria-label="t('reports')">
            <span><ChartColumn :size="13" /> {{ t('reports') }}</span>
            <button type="button" :disabled="isSubmitting" @click="sendQuickReport('today')">{{ t('today') }}</button>
            <button type="button" :disabled="isSubmitting" @click="sendQuickReport('week')">{{ t('thisWeek') }}</button>
            <button type="button" :disabled="isSubmitting" @click="sendQuickReport('month')">{{ t('thisMonth') }}</button>
            <button type="button" :disabled="isSubmitting" @click="sendQuickReport('year')">{{ t('thisYear') }}</button>
            <label class="report-date-picker">
              <CalendarDays :size="13" />
              <input v-model="customReportDate" type="date" :max="reportDateMax" :aria-label="t('chooseReportDay')">
            </label>
            <button type="button" class="report-date-submit" :disabled="isSubmitting || !customReportDate || customReportDate > reportDateMax" @click="sendCustomDayReport">{{ t('generateDay') }}</button>
          </div>

          <div v-if="mode === 'barcode'" class="barcode-input-row">
            <Barcode :size="17" />
            <input
              v-model="barcode"
              :placeholder="t('enterBarcode')"
              :aria-label="t('barcode')"
              autocomplete="off"
            >
            <span class="or-divider">{{ t('attachOrPhoto') }}</span>
          </div>

          <div v-if="selectedFile && previewUrl" class="attachment-preview">
            <img :src="previewUrl" alt="Selected attachment preview">
            <div class="attachment-details">
              <strong>{{ selectedFile.name }}</strong>
              <span>{{ (selectedFile.size / 1024 / 1024).toFixed(2) }} MB</span>
            </div>
            <button type="button" class="remove-attachment" :aria-label="t('removeAttachment')" @click="removeAttachment">
              <X :size="16" />
            </button>
          </div>

          <div class="composer-input-row">
            <button
              v-if="mode !== 'database'"
              type="button"
              class="attach-button"
              :aria-label="t('attachImage')"
              :title="t('attachImage')"
              @click="fileInputRef?.click()"
            >
              <Paperclip :size="19" />
            </button>
            <input
              v-if="mode !== 'database'"
              ref="fileInputRef"
              type="file"
              accept="image/png,image/jpeg,image/webp"
              hidden
              @change="onFileChange"
            >
            <textarea
              v-model="note"
              :placeholder="mode === 'image' ? t('attachProductPhoto') : mode === 'barcode' ? t('addNoteBarcode') : t('askCatalog')"
              rows="1"
              :aria-label="t('optionalMessage')"
              @keydown="handleComposerKeydown"
            />
            <button
              v-if="userRole === 'dev'"
              type="button"
              :class="['voice-command-button', { listening: voiceListening }]"
              :disabled="voiceBusy || isSubmitting"
              :aria-label="t('microphone')"
              :title="voiceButtonTitle"
              @click="startVoiceCommand"
            >
              <MicOff v-if="voiceListening" :size="17" />
              <Mic v-else :size="17" />
            </button>
            <button type="submit" class="send-button" :disabled="isSubmitting" :aria-label="t('sendSearch')">
              <LoaderCircle v-if="isSubmitting" :size="18" class="spin" />
              <ArrowUp v-else :size="19" />
            </button>
          </div>
          <div class="composer-footnote">
            <span v-if="mode !== 'database'"><Paperclip :size="12" /> {{ t('imageFormats') }}</span>
            <span v-else>{{ t('databaseAccess') }}: {{ databaseAccessSummary }} · {{ t('sqlOperationsDisabled') }}</span>
            <span>{{ t('enterToSend') }}</span>
          </div>
        </form>
        <p v-if="voiceStatus" :class="['voice-command-status', { error: !voiceListening && !voiceBusy && ![t('voiceWorking'), t('voiceTranscribing'), t('voiceRequestingMic')].includes(voiceStatus) }]" role="status">{{ voiceStatus }}</p>
        <p v-if="userRole === 'dev'" class="voice-command-policy">{{ t('voiceHint') }} {{ t('voiceBrowserNote') }}</p>
        <p class="disclaimer">{{ t('chatsSaved') }}</p>
      </div>
    </section>

    <div v-if="memoryPanelOpen" class="modal-backdrop" @click.self="memoryPanelOpen = false">
      <section class="memory-modal" role="dialog" aria-modal="true" aria-labelledby="memory-title">
        <header class="memory-modal-header">
          <div class="memory-modal-heading">
            <div class="memory-modal-icon"><BrainCircuit :size="20" /></div>
            <div>
              <h2 id="memory-title">{{ t('memorySettingsTitle') }}</h2>
              <p>{{ t('memoryDescription') }}</p>
            </div>
          </div>
          <button class="icon-button" :aria-label="t('closeMemory')" @click="memoryPanelOpen = false"><X :size="18" /></button>
        </header>

        <div class="memory-toggle-row">
          <div>
            <strong>{{ t('useMemory') }}</strong>
            <p>{{ t('memoryExplanation') }}</p>
          </div>
          <button
            :class="['toggle-switch', { enabled: memoryEnabled }]"
            role="switch"
            :aria-checked="memoryEnabled"
            :disabled="memorySaving || memoryLoading"
            @click="toggleMemory"
          ><span /></button>
        </div>

        <div class="memory-separation-note">
          <ShieldCheck :size="15" /> {{ t('historySeparate') }}
        </div>

        <div class="saved-memory-header">
          <div><strong>{{ t('savedMemories') }}</strong><span>{{ memoryItems.length }}</span></div>
          <button v-if="memoryItems.length" class="clear-memory-button" @click="clearAllMemories">{{ t('clearAll') }}</button>
        </div>

        <div v-if="memoryLoading" class="memory-empty"><LoaderCircle :size="16" class="spin" /> {{ t('loading') }}</div>
        <div v-else-if="memoryError" class="memory-error">{{ memoryError }}</div>
        <div v-else-if="memoryItems.length === 0" class="memory-empty">{{ memoryEnabled ? t('noSavedMemories') : t('memoryDisabledHint') }}</div>
        <div v-else class="memory-list">
          <div v-for="item in memoryItems" :key="item.id" class="memory-item">
            <div class="memory-item-copy">
              <span v-if="item.category" class="memory-category">{{ item.category }}</span>
              <p>{{ item.content }}</p>
              <small v-if="item.updated_at">{{ t('lastUpdated') }} {{ new Date(item.updated_at).toLocaleDateString(intlLocale) }}</small>
            </div>
            <button class="delete-memory-button" :aria-label="`${t('deleteMemory')}: ${item.content}`" :title="t('deleteMemory')" @click="removeSavedMemory(item)"><Trash2 :size="14" /></button>
          </div>
        </div>
        <footer class="memory-modal-footer">
          <span>{{ t('memoryControlHint') }}</span>
          <button class="modal-done-button" @click="memoryPanelOpen = false">{{ t('done') }}</button>
        </footer>
      </section>
    </div>

    <div v-if="rolePanelOpen" class="modal-backdrop" @click.self="rolePanelOpen = false">
      <section class="memory-modal role-modal" role="dialog" aria-modal="true" aria-labelledby="role-title">
        <header class="memory-modal-header">
          <div class="memory-modal-heading">
            <div class="memory-modal-icon"><ShieldCheck :size="20" /></div>
            <div>
              <h2 id="role-title">{{ t('roleManagement') }}</h2>
              <p>{{ t('roleManagementHint') }}</p>
            </div>
          </div>
          <button class="icon-button" :aria-label="t('closeRoleManagement')" @click="rolePanelOpen = false"><X :size="18" /></button>
        </header>

        <div class="role-policy-note">
          <strong>{{ t('adminDev') }}:</strong> {{ t('fullAppControl') }}
          <strong>{{ t('moderatorNormal') }}:</strong> {{ t('readOnlyWorkspacePolicy') }}
          <span>{{ t('onlyAdminDevMutatePolicy') }}</span>
          <span>{{ t('databaseReadOnlyPolicy') }}</span>
          <span v-if="userRole === 'dev'">{{ t('superadminRoleHint') }}</span>
        </div>

        <div v-if="adminLoading" class="memory-empty"><LoaderCircle :size="16" class="spin" /> {{ t('loadingAccounts') }}</div>
        <div v-else-if="adminError" class="memory-error">{{ adminError }}</div>
        <div v-else class="admin-user-list">
          <div v-for="account in adminUsers" :key="account.id" class="admin-user-row">
            <div class="admin-user-copy">
              <strong>{{ account.email }}</strong>
              <small>{{ account.phone || '—' }} · {{ account.id }}</small>
            </div>
            <select
              :value="account.role"
              :disabled="roleSavingUserId === account.id"
              :aria-label="`Role for ${account.email}`"
              @change="changeUserRole(account, $event)"
            >
              <option value="admin">{{ t('admin') }}</option>
              <option value="dev">{{ t('dev') }}</option>
              <option value="moderator">{{ t('moderator') }}</option>
              <option value="normal">{{ t('normal') }}</option>
            </select>
            <label v-if="userRole === 'dev' && account.role === 'admin'" class="superadmin-toggle">
              <input
                type="checkbox"
                :checked="account.is_superadmin"
                :disabled="superadminSavingUserId === account.id"
                :aria-label="`Superadmin for ${account.email}`"
                @change="changeUserSuperadmin(account, $event)"
              >
              <span>Superadmin</span>
            </label>
            <LoaderCircle v-if="roleSavingUserId === account.id || superadminSavingUserId === account.id" :size="14" class="spin" />
          </div>
          <div v-if="adminUsers.length === 0" class="memory-empty">{{ t('noAccounts') }}</div>
        </div>

        <footer class="memory-modal-footer">
          <span>{{ t('roleChangesNextRequest') }}</span>
          <button class="modal-done-button" @click="rolePanelOpen = false">{{ t('done') }}</button>
        </footer>
      </section>
    </div>

    <NuxtLink
      v-if="currentUser"
      :to="userRole === 'normal' ? '/admin/products' : '/admin/dashboard'"
      class="floating-workspace-button"
      :style="{ '--workspace-scroll-shift': `${workspaceScrollShift}px` }"
      :aria-label="userRole === 'normal' ? t('products') : t('dashboard')"
      :title="userRole === 'normal' ? t('products') : t('dashboard')"
    >
      <LayoutDashboard :size="17" /><span>{{ userRole === 'normal' ? t('products') : t('dashboard') }}</span>
    </NuxtLink>
  </main>

  <main v-else class="app-shell">
    <section class="main-panel">
      <div class="chat-inner">
        <div class="conversation-heading">
          <h1>
            {{ accessChecked
              ? 'Chatbot access is restricted'
              : 'Checking account permissions...' }}
          </h1>

          <p v-if="accessChecked">
            Only Dev, Admin and Moderator accounts can access the chatbot.
          </p>
        </div>
      </div>
    </section>
  </main>
</template>