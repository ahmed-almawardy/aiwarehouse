<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch, type Component } from 'vue'
import {
  Bell, BellRing, ChartNoAxesCombined, ChevronDown, ChevronUp, CircleUserRound, Globe, LogOut, PanelLeftClose, PanelLeftOpen,
  PackageMinus, PackageOpen, PackagePlus, PackageSearch, ScrollText, Truck, ShieldCheck, Sparkles, Store, UserRound, Users, Volume2, VolumeX, X, MessageCircle, Calculator, Building2 } from '@lucide/vue'
import { ACCOUNTING_PATH, PRODUCT_INVENTORY_PATH, ASSISTANT_PATH, canOpenPage, canUseAssistant, canViewDashboard, landingPathFor, type PageKey } from '../utils/access'
import { clearUserDrafts, useAutosave } from '../composables/useAutosave'
import { useCurrentUser } from '../composables/useCurrentUser'
import { useAdminApi } from '../composables/useAdminApi'
import { useAdminNotifications, type AdminNotification } from '../composables/useAdminNotifications'
import AppPreferencesControl from './AppPreferencesControl.vue'
import { useAppPreferences } from '../composables/useAppPreferences'
import ProductApprovalReviewModal from './ProductApprovalReviewModal.vue'
import UserRegistrationReviewModal from './UserRegistrationReviewModal.vue'
import InternalChatPanel from './InternalChatPanel.vue'
import CallDock from './CallDock.vue'

const props = defineProps<{
  active: 'dashboard' | 'products' | 'product-inventory' | 'stock-in' | 'stock-out' | 'withdrawals' | 'received' | 'merchants' | 'dealers' | 'users' | 'accounting' | 'test'
  title: string
  subtitle: string
}>()

const api = useAdminApi()
const { t, intlLocale } = useAppPreferences()
const currentUser = useCurrentUser() // shared app-wide (useState); refreshed on every shell mount
const user = currentUser.user
const authState = ref<'loading' | 'ready' | 'denied'>('loading')
const authMessage = ref('')
const signOutBusy = ref(false)
const canViewMetrics = computed(() => canViewDashboard(user.value?.role))
// The assistant button only appears for roles the chatbot accepts (the API enforces it too).
const canOpenAssistant = computed(() => canUseAssistant(user.value?.role))
const homePath = computed(() => (user.value ? landingPathFor(user.value.role) : '/'))
const isReadOnly = computed(() => user.value?.role === 'normal')
const notificationApi = useAdminNotifications()
const notificationsOpen = ref(false)
const notificationError = ref('')
const recentNotifications = computed(() => notificationApi.notifications.value.slice(0, 12))
const roleLabel = computed(() => t(user.value?.role ?? 'normal'))
const isSuperadmin = computed(() => user.value?.role === 'admin' && user.value.is_superadmin === true)
const approvalRequestId = ref<string | null>(null)
const userReviewId = ref<string | null>(null)
// An open review (product approval / new registration) is reopened after a page refresh; each modal restores its own input.
useAutosave('shell.reviews', () => ({ approval: approvalRequestId.value, user: userReviewId.value }), saved => {
  approvalRequestId.value = typeof saved.approval === 'string' ? saved.approval : null
  userReviewId.value = typeof saved.user === 'string' ? saved.user : null
})
const internalChatOpen = ref(false)

/* ---------------------------------------------------------------- side menu */
type NavEntry = { key: string; label: string; icon: Component; to?: string; items?: NavEntry[] }
/** Grouped menu; each page shows only for the roles allowed to open it, and a group with one page is a plain link. */
const navEntries = computed<NavEntry[]>(() => {
  const role = user.value?.role
  // A page shows for exactly the roles that may open it (utils/access.ts PAGE_ACCESS).
  const link = (key: PageKey, to: string, label: string, icon: Component) => (canOpenPage(key, role) ? [{ key, to, label, icon }] : [])
  const group = (key: string, label: string, icon: Component, items: NavEntry[]): NavEntry[] =>
    items.length > 1 ? [{ key, label, icon, items }] : items
  return [
    ...link('dashboard', '/admin/dashboard', t('dashboard'), ChartNoAxesCombined),
    // Products (every variant) and Product inventory (add, edit and delete products) are two separate menu items.
    ...link('products', '/admin/products', t('catalog'), PackageSearch),
    ...link('product-inventory', PRODUCT_INVENTORY_PATH, t('navProductInventory'), PackagePlus),
    ...group('add-stock', t('navAddStock'), PackageOpen, [
      ...link('stock-in', '/admin/stock-in', t('stockIn'), PackageOpen),
      ...link('received', '/admin/receivedFromMerchants', t('receivedFromMerchants'), Truck),
    ]),
    ...group('stock-out', t('navStockOut'), PackageMinus, [
      ...link('stock-out', '/admin/stock-out', t('stockOut'), PackageMinus),
      ...link('withdrawals', '/admin/withdrawals', t('withdrawals'), ScrollText),
    ]),
    ...link('accounting', ACCOUNTING_PATH, t('accounting'), Calculator),
    ...group('merchants-group', t('merchants'), Store, [
      ...link('merchants', '/admin/merchants', t('merchants'), Store),
      ...link('dealers', '/admin/merchants/dealers', t('dealers'), Building2),
    ]),
    ...link('users', '/admin/users', t('users'), Users),
  ]
})
/** What is folded (the menu, its groups, the page heading, the top bar), kept in a cookie so the server renders it the same way after a refresh. */
type Folded = { collapsed: boolean; open: string[]; headingHidden?: boolean; topbarHidden?: boolean }
const navCookie = useCookie<Folded | null>('aiwarehouse_nav', { default: () => null, sameSite: 'lax', maxAge: 60 * 60 * 24 * 365 })
/** Without the cookie (first visit, or dropped by the browser while the page is open) nothing is folded. */
const navState = computed<Folded>({ get: () => navCookie.value ?? { collapsed: false, open: [] }, set: value => { navCookie.value = value } })
const collapsed = computed(() => navState.value.collapsed === true)
const groupOpen = (key: string) => !collapsed.value && (navState.value.open || []).includes(key)
function toggleGroup(key: string) {
  const open = new Set(navState.value.open || [])
  if (collapsed.value) open.add(key) // a group clicked on the icon strip opens the menu on that group
  else if (open.has(key)) open.delete(key)
  else open.add(key)
  navState.value = { ...navState.value, collapsed: false, open: [...open] }
}
/* Phones (680 px and less): the menu starts closed on every page (a CSS rule, so it is closed from the first paint), and
   the same button opens it there; the desktop setting (collapsed or not, kept in the cookie) is left alone. */
const PHONE = '(max-width: 680px)'
const isPhone = ref(false)
const phoneMenuOpen = ref(false)
let phoneQuery: MediaQueryList | null = null
const onPhoneChange = () => { isPhone.value = Boolean(phoneQuery?.matches) }
const menuShown = computed(() => (isPhone.value ? phoneMenuOpen.value : !collapsed.value))
function toggleSidebar() {
  if (isPhone.value) phoneMenuOpen.value = !phoneMenuOpen.value
  else navState.value = { ...navState.value, collapsed: !collapsed.value }
}
// The group holding the current page opens (once the role, and so the menu, is known).
watch(navEntries, (entries) => {
  const current = entries.find(entry => entry.items?.some(item => item.key === props.active))
  if (current && !(navState.value.open || []).includes(current.key)) {
    navState.value = { ...navState.value, open: [...(navState.value.open || []), current.key] }
  }
}, { immediate: true })

/* The page heading folds away; its title then sits in the top bar, inside the button that opens it again. */
const headingHidden = computed(() => navState.value.headingHidden === true)
const hideHeadingButton = ref<HTMLButtonElement | null>(null)
const showHeadingButton = ref<HTMLButtonElement | null>(null)
async function toggleHeading() {
  navState.value = { ...navState.value, headingHidden: !headingHidden.value }
  await nextTick() // the button that was pressed is gone: the keyboard continues on the other one
  ;(headingHidden.value ? showHeadingButton : hideHeadingButton).value?.focus({ preventScroll: true })
}

/* The top bar folds away to the arrow on its lower edge, which then waits at the top of the page to bring it back. */
const topbarHidden = computed(() => navState.value.topbarHidden === true)
const unseenNotifications = computed(() => (topbarHidden.value ? notificationApi.unreadCount.value : 0)) // the bell is folded away: the arrow tells
const topbarButtonLabel = computed(() => !topbarHidden.value ? t('hideTopbar')
  : unseenNotifications.value ? `${t('showTopbar')} (${unseenNotifications.value} ${t('notificationsUnread')})` : t('showTopbar'))
function toggleTopbar() {
  notificationsOpen.value = false
  navState.value = { ...navState.value, topbarHidden: !topbarHidden.value }
}

/* The top bar sticks to the top of the page (on phones it wraps onto two rows): its height, 0 when it is folded, is
   published as --admin-topbar-h, so a page's own sticky bars can sit right under it. */
const topbar = ref<HTMLElement | null>(null)
const topbarHeight = ref<number>()
let topbarObserver: ResizeObserver | undefined

onMounted(async () => {
  phoneQuery = window.matchMedia(PHONE)
  onPhoneChange()
  phoneQuery.addEventListener('change', onPhoneChange)
  if (topbar.value && typeof ResizeObserver !== 'undefined') {
    topbarObserver = new ResizeObserver(() => { topbarHeight.value = topbar.value?.offsetHeight ?? 0 })
    topbarObserver.observe(topbar.value)
  }
  try {
    await currentUser.load({ force: true })
    if (!canOpenPage(props.active, user.value?.role)) {
      authMessage.value = props.active === 'dashboard' && !canViewMetrics.value
        ? t('readOnlyAccess')
        : t('accessRestricted')
      authState.value = 'denied'
      return
    }
    authState.value = 'ready'
    void glideActiveLink()
    await notificationApi.start()
  } catch (error) {
    authMessage.value = error instanceof Error ? error.message : t('accessRestricted')
    authState.value = 'denied'
  }
})
onBeforeUnmount(() => {
  phoneQuery?.removeEventListener('change', onPhoneChange)
  topbarObserver?.disconnect()
  notificationApi.stop()
  glideFrom.value = activeLinkTop() // the next page's menu glides from here
})

/* The active item's highlight glides from where it was on the previous page (premium.css, section 10). */
const sidebar = ref<HTMLElement | null>(null)
const glideFrom = useState<number | null>('admin-nav-glide-from', () => null)
function activeLink() { return sidebar.value?.querySelector<HTMLElement>('.admin-nav-link.active') ?? null }
function activeLinkTop() {
  const link = activeLink()
  return link && sidebar.value ? link.getBoundingClientRect().top - sidebar.value.getBoundingClientRect().top : null
}
async function glideActiveLink() {
  await nextTick()
  const link = activeLink()
  const from = glideFrom.value
  const to = activeLinkTop()
  if (!link || from === null || to === null || Math.abs(from - to) < 4 || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  link.style.setProperty('--glide', `${from - to}px`)
  link.classList.add('gliding')
  const done = () => link.classList.remove('gliding')
  link.addEventListener('animationend', done, { once: true })
  setTimeout(done, 800)
}

function formatNotificationDate(value: string | null) {
  if (!value) return t('justNow')
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return t('justNow')
  return new Intl.DateTimeFormat(intlLocale.value, { hour: '2-digit', minute: '2-digit', day: '2-digit', month: 'short' }).format(date)
}

function notificationTitle(item: AdminNotification) {
  const keys: Record<string, string> = {
    'product.created': 'notificationNewTitle',
    'product.out_of_stock': 'notificationOutTitle',
    'product.restocked': 'notificationRestockedTitle',
    'product.sold': 'notificationSoldTitle',
    'product.stock_increased': 'notificationStockIncreasedTitle',
    'product.sent_to_website': 'notificationSentToWebsiteTitle',
    'products.sent_to_website': 'notificationSentManyTitle'
  }
  const key = keys[item.event_type]
  return key ? t(key) : item.title
}

function notificationMessage(item: AdminNotification) {
  const payload = item.payload || {}
  if (item.event_type === 'products.sent_to_website' && typeof payload.products === 'number') { // several at once (Reports & tools)
    const count = (value: unknown) => new Intl.NumberFormat(intlLocale.value).format(typeof value === 'number' ? value : 0)
    return t('notificationSentManyMessage').replaceAll('{actor}', String(payload.actor_name ?? ''))
      .replaceAll('{products}', count(payload.products)).replaceAll('{variants}', count(payload.variants))
  }
  const name = typeof payload.product_name === 'string' ? payload.product_name : ''
  if (!name) return item.message // Older notifications predate localized payload fields.
  const quantity = typeof payload.quantity_after === 'number' ? payload.quantity_after :
    typeof payload.quantity === 'number' ? payload.quantity : 0
  const amount = typeof payload.units_removed === 'number' ? payload.units_removed :
    typeof payload.units_added === 'number' ? payload.units_added : 0
  const number = (value: number) => new Intl.NumberFormat(intlLocale.value).format(value)
  const actor = typeof payload.actor_name === 'string' ? payload.actor_name : ''
  const keyByEvent: Record<string, string> = {
    'product.created': 'notificationNewMessage',
    'product.out_of_stock': 'notificationOutMessage',
    'product.restocked': 'notificationRestockedMessage',
    'product.sold': 'notificationSoldMessage',
    'product.stock_increased': 'notificationStockIncreasedMessage',
    'product.sent_to_website': 'notificationSentToWebsiteMessage'
  }
  const key = keyByEvent[item.event_type]
  if (!key) return item.message
  return t(key)
    .replaceAll('{name}', name)
    .replaceAll('{actor}', actor)
    .replaceAll('{quantity}', number(quantity))
    .replaceAll('{amount}', number(amount))
}

function toggleNotifications() {
  notificationsOpen.value = !notificationsOpen.value
  notificationApi.activateSound()
}

async function markAllNotificationsRead() {
  notificationError.value = ''
  try { await notificationApi.markAllRead() }
  catch (error) { notificationError.value = error instanceof Error ? error.message : 'Could not update notifications.' }
}

async function openNotification(item: AdminNotification) {
  notificationError.value = ''
  try { await notificationApi.markRead(item.id) }
  catch (error) { notificationError.value = error instanceof Error ? error.message : 'Could not update notification.' }
  notificationsOpen.value = false
  if (item.resource_type === 'user_registration' && item.resource_id && isSuperadmin.value) {
    userReviewId.value = item.resource_id
    return
  }
  if (item.resource_type === 'product_approval' && item.resource_id && isSuperadmin.value) {
    approvalRequestId.value = item.resource_id
    return
  }
  const conversationId = item.payload?.conversation_id
  if (item.resource_type === 'product_approval' && !isSuperadmin.value && typeof conversationId === 'string') {
    await navigateTo({ path: ASSISTANT_PATH, query: { conversation_id: conversationId } })
    return
  }
  if (item.resource_type === 'product' && item.resource_id) {
    await navigateTo({ path: '/admin/products', query: { product: item.resource_id } })
  }
}

async function signOut() {
  signOutBusy.value = true
  await clearUserDrafts(user.value?.id) // unsaved form drafts never outlive the session on this device
  currentUser.clear()
  const serverLogoutConfirmed = await api.logout()
  await navigateTo(
    serverLogoutConfirmed
      ? { path: '/login' }
      : { path: '/login', query: { logout_pending: '1' } },
    { replace: true }
  )
}
</script>

<template>
  <div class="admin-shell" :class="{ 'nav-collapsed': collapsed, 'mobile-open': phoneMenuOpen, 'topbar-folded': topbarHidden }" :style="topbarHeight === undefined ? undefined : { '--admin-topbar-h': topbarHeight + 'px' }">
    <aside ref="sidebar" class="admin-sidebar">
      <NuxtLink :to="homePath" class="admin-brand" aria-label="AI Warehouse home">
        <BrandMark />
        <span class="admin-brand-copy"><strong><span>AI</span> Warehouse</strong><small>{{ t('warehouseControl') }}</small></span>
      </NuxtLink>

      <button
        type="button"
        class="admin-sidebar-toggle"
        :aria-label="menuShown ? t('collapseMenu') : t('expandMenu')"
        :title="menuShown ? t('collapseMenu') : t('expandMenu')"
        :aria-expanded="menuShown"
        @click="toggleSidebar"
      >
        <PanelLeftClose v-if="menuShown" class="flip-rtl" :size="18" /><PanelLeftOpen v-else class="flip-rtl" :size="18" />
      </button>
      <div class="admin-nav-label">{{ t('workspace') }}</div>
      <nav class="admin-nav" :aria-label="t('administration')">
        <template v-for="entry in navEntries" :key="entry.key">
          <NuxtLink v-if="!entry.items" :to="entry.to!" :title="entry.label" :class="['admin-nav-link', { active: active === entry.key }]">
            <component :is="entry.icon" :size="18" /><span>{{ entry.label }}</span><span v-if="active === entry.key" class="nav-current-dot" />
          </NuxtLink>
          <!-- A group (e.g. Add stock → Stock In, Received from merchants): click to show or hide its pages -->
          <div v-else class="admin-nav-group" :class="{ open: groupOpen(entry.key), current: entry.items.some(item => item.key === active) }">
            <button
              type="button"
              class="admin-nav-link admin-nav-group-toggle"
              :title="entry.label"
              :aria-expanded="groupOpen(entry.key)"
              :aria-controls="`nav-group-${entry.key}`"
              @click="toggleGroup(entry.key)"
            >
              <component :is="entry.icon" :size="18" /><span>{{ entry.label }}</span><ChevronDown class="admin-nav-chevron" :size="16" />
            </button>
            <CollapseTransition>
            <div v-show="groupOpen(entry.key)" :id="`nav-group-${entry.key}`" class="admin-nav-children">
              <NuxtLink v-for="item in entry.items" :key="item.key" :to="item.to!" :title="item.label" :class="['admin-nav-link', 'admin-nav-child', { active: active === item.key }]">
                <component :is="item.icon" :size="16" /><span>{{ item.label }}</span><span v-if="active === item.key" class="nav-current-dot" />
              </NuxtLink>
            </div>
            </CollapseTransition>
          </div>
        </template>
        <button v-if="user" type="button" class="admin-nav-link admin-chat-nav-link" :title="t('chatTitle')" @click="internalChatOpen = true">
          <MessageCircle :size="18" /><span>{{ t('chatTitle') }}</span><span class="admin-chat-online-dot" />
        </button>
      </nav>

      <div class="admin-sidebar-bottom">
        <div class="admin-secure-note"><ShieldCheck :size="16" /><span>{{ t('privateWorkspace') }}</span></div>
      </div>
    </aside>

    <section class="admin-main">
      <header ref="topbar" class="admin-topbar">
        <CollapseTransition>
        <div v-show="!topbarHidden" id="admin-topbar-row" class="admin-topbar-row">
        <div :class="['admin-breadcrumb', { docked: headingHidden }]">
          <span class="breadcrumb-root">AI Warehouse<span class="breadcrumb-sep">/</span></span>
          <strong v-if="!headingHidden">{{ t('administration') }}</strong>
          <Transition name="heading-dock">
            <h1 v-if="headingHidden">
              <button ref="showHeadingButton" type="button" :title="t('showHeading')" aria-expanded="false" aria-controls="admin-page-heading" @click="toggleHeading"><span>{{ title }}</span><ChevronDown :size="16" /></button>
            </h1>
          </Transition>
        </div>
        <div v-if="user" class="admin-topbar-actions">
          <NuxtLink v-if="canOpenAssistant" :to="ASSISTANT_PATH" class="admin-assistant-button" :title="t('openAssistant')" :aria-label="t('openAssistant')">
            <Sparkles :size="16" /><span>{{ t('productAssistant') }}</span>
          </NuxtLink>

          <AppPreferencesControl />
          <div class="admin-notification-wrap">
            <button class="admin-notification-button" type="button" :aria-label="t('notifications')" :aria-expanded="notificationsOpen" @click="toggleNotifications">
              <BellRing v-if="notificationApi.unreadCount.value > 0" :size="18" />
              <Bell v-else :size="18" />
              <span v-if="notificationApi.unreadCount.value" class="admin-notification-count">{{ notificationApi.unreadCount.value > 99 ? '99+' : notificationApi.unreadCount.value }}</span>
            </button>
            <CollapseTransition>
            <section v-if="notificationsOpen" class="admin-notification-panel" :aria-label="t('notifications')">
              <header><div><strong>{{ t('notifications') }}</strong><small><span :class="['notification-connection-dot', { online: notificationApi.connected.value }]" />{{ notificationApi.connected.value ? t('notificationLive') : t('notificationReconnect') }}</small></div><button v-if="notificationApi.unreadCount.value" class="notification-mark-all" @click="markAllNotificationsRead">{{ t('markAllRead') }}</button><button class="notification-close" :aria-label="t('closeNotifications')" @click="notificationsOpen = false"><X :size="15" /></button></header>
              <p v-if="notificationError" class="notification-error" role="alert">{{ notificationError }}</p>
              <div class="notification-list">
              <div v-if="notificationApi.loading.value && !recentNotifications.length" class="notification-empty">{{ t('notificationsLoading') }}</div>
              <div v-else-if="!recentNotifications.length" class="notification-empty"><Bell :size="22" /><strong>{{ t('notificationsEmpty') }}</strong><span>{{ t('notificationActivity') }}</span></div>
              <button v-for="item in recentNotifications" :key="item.id" class="notification-item" :class="{ unread: !item.read_at }" @click="openNotification(item)">
                <span class="notification-item-icon" :class="item.event_type.replaceAll('.', '-')"><UserRound v-if="item.event_type === 'user.registration_pending'" :size="16" /><PackageSearch v-else-if="item.event_type === 'product.created'" :size="16" /><Globe v-else-if="item.event_type.endsWith('sent_to_website')" :size="16" /><ShieldCheck v-else-if="item.event_type === 'product.out_of_stock' || item.event_type.startsWith('product.approval.')" :size="16" /><BellRing v-else :size="16" /></span>
                <span class="notification-item-copy"><strong>{{ notificationTitle(item) }}</strong><span>{{ notificationMessage(item) }}</span><small>{{ formatNotificationDate(item.created_at) }}</small></span>
                <span v-if="!item.read_at" class="notification-unread-dot" />
              </button>
              </div>
              <footer><span>{{ notificationApi.unreadCount.value }} {{ t('notificationsUnread') }}</span><span>{{ t('notificationsSaved') }}</span></footer>
            </section>
            </CollapseTransition>
          </div>
          <button class="admin-sound-toggle" type="button" :aria-pressed="notificationApi.soundEnabled.value" :title="notificationApi.soundEnabled.value ? t('disableSound') : t('enableSound')" @click="notificationApi.setSoundEnabled(!notificationApi.soundEnabled.value)">
            <Volume2 v-if="notificationApi.soundEnabled.value" :size="16" /><VolumeX v-else :size="16" /><span>{{ notificationApi.soundEnabled.value ? t('soundOn') : t('soundOff') }}</span>
          </button>
        </div>
        <div v-if="user" class="admin-account" :title="`${user.email} · ${roleLabel}`">
          <span class="admin-account-avatar"><CircleUserRound :size="19" /></span>
          <span class="admin-account-details"><strong>{{ user.email }}</strong><small>{{ roleLabel }}</small></span>
          <button class="admin-logout" :disabled="signOutBusy" :title="t('signOut')" :aria-label="t('signOut')" @click="signOut"><LogOut class="rtl-flip" :size="16" /></button>
        </div>
        </div>
        </CollapseTransition>
        <button type="button" class="admin-topbar-fold" :aria-label="topbarButtonLabel" :title="topbarButtonLabel" :aria-expanded="!topbarHidden" aria-controls="admin-topbar-row" @click="toggleTopbar"><ChevronUp :size="14" /><i v-if="unseenNotifications" /></button>
      </header>

      <main :class="['admin-content', { 'admin-content-wide': active === 'product-inventory' }]">
        <h1 v-if="headingHidden && topbarHidden" class="admin-title-unseen">{{ title }}</h1>
        <CollapseTransition>
        <div v-show="!headingHidden" id="admin-page-heading" class="admin-page-heading">
          <h1>{{ title }}</h1>
          <button ref="hideHeadingButton" type="button" class="admin-heading-toggle" :aria-label="t('hideHeading')" :title="t('hideHeading')" aria-expanded="true" aria-controls="admin-page-heading" @click="toggleHeading"><ChevronUp :size="16" /></button>
          <div class="admin-heading-status"><span v-if="isReadOnly" class="admin-readonly-indicator"><ShieldCheck :size="13" /> {{ t('readOnlyUpper') }}</span><span class="admin-live-indicator"><span /> {{ t('liveCatalogUpper') }}</span></div>
        </div>
        </CollapseTransition>

        <div v-if="authState === 'loading'" class="admin-state-card" role="status">
          <span class="admin-spinner" />{{ authMessage || t('checkPermissions') }}
        </div>
        <div v-else-if="authState === 'denied'" class="admin-state-card admin-state-error" role="alert">
          <ShieldCheck :size="22" /><div><strong>{{ t('accessRestricted') }}</strong><p>{{ authMessage }}</p></div>
        </div>
        <slot v-else />
      </main>
    </section>
    <ProductApprovalReviewModal
      :request-id="approvalRequestId"
      @close="approvalRequestId = null"
      @decided="void notificationApi.loadNotifications()"
    />
    <UserRegistrationReviewModal
      :user-id="userReviewId"
      @close="userReviewId = null"
      @saved="void notificationApi.loadNotifications()"
    />
    <InternalChatPanel
      :open="internalChatOpen"
      :current-user-id="user?.id || ''"
      @close="internalChatOpen = false"
    />
    <!-- Live voice/video call window; stays open when the chat panel is closed. -->
    <CallDock />
  </div>
</template>

<style>
.superadmin-toggle{display:inline-flex;align-items:center;gap:5px;color:var(--muted);font-size:13px;white-space:nowrap}.superadmin-toggle input{accent-color:#526fe5}
.admin-shell{min-height:100vh;background:var(--bg);color:var(--text);display:grid;grid-template-columns:248px minmax(0,1fr);font-family:var(--font-sans)}
.admin-shell *{box-sizing:border-box}.admin-sidebar{background:var(--navy);color:var(--accent-contrast);padding:25px 17px;display:flex;flex-direction:column;min-height:100vh;position:sticky;top:0;height:100vh}
.admin-brand{display:flex;align-items:center;gap:12px;text-decoration:none;color:var(--accent-contrast);padding:2px 8px 34px}.admin-brand-copy{display:flex;flex-direction:column;gap:2px}.admin-brand-copy strong{font-size:22px;letter-spacing:-.7px}.admin-brand-copy strong span{color:var(--accent-text)}.admin-brand-copy small{font-size:12.5px;letter-spacing:1.45px;color:var(--muted);font-weight:700}.admin-nav-label{font-size:13px;letter-spacing:1.4px;font-weight:800;color:var(--muted);padding:0 11px 12px}.admin-nav{display:grid;gap:6px}.admin-nav-link{min-height:46px;line-height:1.25;border-radius:11px;padding:0 12px;color:var(--muted-2);text-decoration:none;display:flex;align-items:center;gap:12px;font-size:15.5px;font-weight:700;transition:.18s}.admin-nav-link:hover{background:color-mix(in srgb, var(--panel) 5%, transparent);color:var(--accent-contrast)}.admin-chat-nav-link{width:100%;border:0;background:transparent;text-align:start;cursor:pointer;font-family:inherit}.admin-chat-online-dot{width:7px;height:7px;border-radius:50%;background:var(--success);margin-inline-start:auto;box-shadow:0 0 0 3px color-mix(in srgb, color-mix(in srgb, var(--success) 100%, transparent) 13%, transparent)}.admin-nav-link.active{background:var(--accent-dark);color:var(--on-ink);box-shadow:inset 3px 0 color-mix(in srgb, var(--accent) 100%, transparent)}.admin-nav-link.active svg{color:var(--accent-text)}.nav-current-dot{width:6px;height:6px;border-radius:50%;background:color-mix(in srgb, var(--accent) 32%, var(--panel));margin-inline-start:auto}.admin-sidebar-bottom{margin-top:auto;display:grid;gap:15px}.admin-secure-note{padding:13px 10px;border-top:1px solid color-mix(in srgb, var(--line) 7%, transparent);color:var(--muted-2);font-size:14px;display:flex;align-items:center;gap:8px}.admin-secure-note svg{color:var(--accent-text)}.admin-main{min-width:0}.admin-account{display:flex;align-items:center;gap:10px}.admin-account-avatar{width:35px;height:35px;background:var(--accent-soft);color:var(--accent-text);border-radius:12px;display:grid;place-items:center}.admin-account-details{display:grid;gap:2px}.admin-account-details strong{font-size:14px;max-width:230px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.admin-account-details small{font-size:13px;color:var(--muted);text-transform:capitalize}.admin-logout{border:0;background:transparent;color:var(--muted-2);border-radius:8px;width:34px;height:34px;display:grid;place-items:center;cursor:pointer}.admin-logout:hover{background:var(--panel-2);color:var(--text)}html[data-theme] .admin-content.admin-content-wide{max-width:none;padding-inline:clamp(12px,1.25vw,24px)}.admin-state-card{min-height:120px;background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:24px;display:flex;align-items:center;gap:13px;color:var(--muted);font-size:15.5px;box-shadow:0 6px 24px #21304b08}.admin-state-error{align-items:flex-start;color:var(--danger)}.admin-state-error strong{color:var(--text)}.admin-state-error p{margin:5px 0 10px;font-size:15px}.admin-state-error a{font-size:15px;color:var(--accent-text);font-weight:700}.admin-spinner{width:18px;height:18px;border:2px solid var(--accent-border);border-top-color:var(--accent);border-radius:50%;animation:admin-spin .8s linear infinite}@keyframes admin-spin{to{transform:rotate(360deg)}}
.admin-topbar-actions{display:flex;align-items:center;gap:8px}.admin-assistant-button{height:36px;display:inline-flex;align-items:center;gap:7px;padding:0 13px;border:1px solid var(--accent-border);border-radius:10px;background:var(--accent-soft);color:var(--accent-text);font-size:13px;font-weight:750;text-decoration:none;white-space:nowrap}.admin-assistant-button:hover{background:var(--accent);border-color:var(--accent);color:var(--accent-contrast)}.admin-assistant-button svg{flex:none}.admin-notification-wrap{position:relative}.admin-notification-button,.admin-sound-toggle{height:36px;display:flex;align-items:center;justify-content:center;gap:7px;border:1px solid var(--line);background:var(--panel);color:var(--muted);border-radius:10px;cursor:pointer;position:relative}.admin-notification-button{width:38px}.admin-notification-button:hover,.admin-sound-toggle:hover{background:var(--panel-2);color:var(--accent-text);border-color:var(--accent-border)}.admin-notification-count{position:absolute;top:-5px;inset-inline-end:-5px;min-width:17px;height:17px;border-radius:99px;background:color-mix(in srgb, var(--danger) 52%, var(--panel));color:var(--accent-contrast);font-size:12.5px;font-weight:800;display:grid;place-items:center;padding:0 4px;border:2px solid var(--panel); line-height: 1px}.admin-sound-toggle{padding:0 10px;font-size:13px;font-weight:700}.admin-notification-panel{position:absolute;inset-inline-end:0;top:46px;width:min(390px,calc(100vw - 28px));max-height:min(75dvh,640px);display:flex;flex-direction:column;background:var(--panel);border:1px solid var(--line);border-radius:15px;box-shadow:0 18px 55px #172b4b24;z-index:80;overflow:hidden}.admin-notification-panel>header,.admin-notification-panel>footer,.admin-notification-panel>.notification-error{flex:none}.notification-list{flex:1 1 auto;min-height:0;overflow-y:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch}.admin-notification-panel>header{display:flex;align-items:center;gap:9px;padding:14px 14px 12px;border-bottom:1px solid var(--line)}.admin-notification-panel>header>div{display:grid;gap:4px;flex:1}.admin-notification-panel>header strong{font-size:15.5px;color:var(--text)}.admin-notification-panel>header small{display:flex;align-items:center;gap:6px;color:var(--muted-2);font-size:12.5px}.notification-connection-dot{width:6px;height:6px;border-radius:50%;background:color-mix(in srgb, var(--warning) 57%, var(--panel))}.notification-connection-dot.online{background:var(--success);box-shadow:0 0 0 3px color-mix(in srgb, color-mix(in srgb, var(--success) 100%, transparent) 13%, transparent)}.notification-mark-all,.notification-close{border:0;background:transparent;color:var(--accent-text);font-size:13px;font-weight:750;cursor:pointer}.notification-close{width:25px;height:25px;display:grid;place-items:center;color:var(--muted-2)}.notification-item{width:100%;border:0;border-bottom:1px solid var(--line);background:var(--panel);text-align:start;padding:12px 13px;display:flex;align-items:flex-start;gap:10px;cursor:pointer}.notification-item:hover{background:var(--panel)}.notification-item.unread{background:var(--panel-2)}.notification-item-icon{width:31px;height:31px;border-radius:10px;background:var(--accent-soft);color:var(--accent-text);flex-shrink:0;display:grid;place-items:center}.notification-item-icon.product-out-of-stock{background:var(--danger-soft);color:var(--danger)}.notification-item-copy{min-width:0;display:grid;gap:4px;flex:1}.notification-item-copy strong{font-size:13px;color:var(--text)}.notification-item-copy>span{font-size:13px;line-height:1.45;color:var(--muted)}.notification-item-copy small{font-size:12.5px;color:var(--muted-2)}.notification-unread-dot{width:7px;height:7px;border-radius:50%;background:color-mix(in srgb, var(--accent) 49%, var(--panel));margin-top:4px;flex-shrink:0}.notification-empty{min-height:130px;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:7px;color:var(--muted-2);font-size:13px}.notification-empty strong{font-size:14px;color:var(--muted)}.notification-error{margin:8px 12px;color:var(--danger);font-size:13px}.admin-notification-panel>footer{display:flex;justify-content:space-between;gap:10px;padding:10px 13px;background:var(--panel);color:var(--muted-2);font-size:12.5px}
/* Page heading: one compact row. Folded, its title sits in the top bar instead (.admin-breadcrumb.docked). */
.admin-page-heading{display:flex;align-items:center;gap:6px;margin-bottom:12px}.admin-page-heading h1{min-width:0;margin:0;font-size:20px}
.admin-heading-toggle{flex:none;width:28px;height:28px;display:grid;place-items:center;padding:0;border:0;border-radius:8px;background:transparent;color:var(--muted);cursor:pointer}.admin-heading-toggle:hover{background:var(--panel-3);color:var(--text)}
.admin-heading-status{display:flex;align-items:center;gap:8px;margin-inline-start:auto}.admin-readonly-indicator,.admin-live-indicator{display:flex;align-items:center;gap:6px;padding:3px 10px;border:1px solid var(--line);border-radius:99px;font-size:11px;font-weight:800;letter-spacing:.8px;white-space:nowrap}.admin-readonly-indicator{color:var(--muted);background:var(--panel-2)}.admin-live-indicator{color:var(--success);background:var(--success-soft)}.admin-live-indicator span{width:6px;height:6px;border-radius:50%;background:var(--success)}
/* Top bar: see-through. At the top of a page it has no surface or line of its own; what scrolls under it shows through, blurred, so its text stays readable. */
.admin-topbar{position:sticky;top:0;z-index:30;background:var(--topbar-bg);-webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px)}
.admin-topbar-row{min-height:72px;display:flex;align-items:center;gap:20px;padding-inline:clamp(18px,3vw,42px)}.admin-breadcrumb,.admin-account-details{text-shadow:0 0 3px var(--bg),0 0 6px var(--bg),0 0 10px var(--bg)} /* a halo, seen only over a photo */
/* The arrow on its lower edge folds it; folded, the arrow hangs from the top of the page (a dot: unread notifications). */
.admin-topbar-fold{position:absolute;z-index:1;top:100%;left:50%;width:44px;height:18px;margin:-9px 0 0 -22px;display:grid;place-items:center;padding:0;border:1px solid var(--line-strong);border-radius:99px;background:var(--panel);color:var(--muted);cursor:pointer}.admin-topbar-fold::after{content:"";position:absolute;inset:-2px -10px -6px}.admin-topbar-fold:hover{border-color:var(--accent-border);color:var(--accent-text)}.admin-topbar-fold svg{transition:transform var(--dur-base) var(--ease-out)}.admin-topbar-fold i{position:absolute;top:4px;inset-inline-end:7px;width:6px;height:6px;border-radius:50%;background:var(--danger)}
.topbar-folded .admin-topbar-fold{height:16px;margin-top:0;border-top:0;border-radius:0 0 10px 10px}.topbar-folded .admin-topbar-fold svg{transform:rotate(180deg)}
.admin-content{transition:padding-top var(--dur-fast) var(--ease-out)}html[data-theme] .topbar-folded .admin-content{padding-top:24px}.admin-title-unseen{position:absolute;width:1px;height:1px;margin:0;overflow:hidden;clip-path:inset(50%)}
/* One row at every width. The place before the buttons holds the breadcrumb, or the folded heading's title; what does not fit there is left out. */
.admin-breadcrumb{flex:1 1 0;min-width:28px;display:flex;align-items:center;gap:10px;color:var(--muted);font-size:15px;white-space:nowrap;container:crumb/inline-size}.admin-breadcrumb strong{font-weight:700}.breadcrumb-root{flex:none}.breadcrumb-sep{margin-inline-start:10px;color:var(--accent-text)}
.admin-breadcrumb h1{min-width:0;margin:0 -8px;font-size:15px}.admin-breadcrumb h1 button{max-width:100%;min-height:36px;display:flex;align-items:center;gap:6px;padding:0 8px;border:0;border-radius:8px;background:transparent;color:var(--text);font:inherit;letter-spacing:inherit;cursor:pointer}.admin-breadcrumb h1 button:hover{background:var(--panel-3)}.admin-breadcrumb h1 span{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.admin-breadcrumb h1 svg{flex:none;color:var(--muted)}
@container crumb (max-width:239px){.admin-breadcrumb:not(.docked)>*{display:none}}
@container crumb (max-width:339px){.docked>.breadcrumb-root{display:none}}
@container crumb (max-width:99px){.docked h1 span{position:absolute;width:1px;height:1px;clip-path:inset(50%)}}
.heading-dock-enter-active{transition:opacity var(--dur-base) var(--ease-out),transform var(--dur-base) var(--ease-out)}.heading-dock-enter-from{opacity:0;transform:translateY(8px)}
/* Secondary labels give way first (their icons keep a tooltip). */
.admin-topbar-actions{flex:none}.admin-topbar-actions .app-preferences-control{flex-wrap:nowrap}.admin-sound-toggle,.admin-account-details strong,.admin-account-details small{white-space:nowrap}.admin-account{min-width:0}.admin-account-details{min-width:0}.admin-account-details strong{max-width:200px}
/* Side menu: groups and the collapse toggle (icon strip; on phones the menu folds away). */
html[data-theme] .admin-sidebar-toggle{position:absolute;top:28px;inset-inline-end:12px;width:34px;height:34px;display:grid;place-items:center;border:1px solid color-mix(in srgb,var(--line) 40%,transparent);border-radius:10px;background:color-mix(in srgb,var(--panel) 6%,transparent);color:var(--muted-2);cursor:pointer;transition:.18s}html[data-theme] .admin-sidebar-toggle:hover{color:var(--accent-contrast);background:color-mix(in srgb,var(--panel) 12%,transparent)}html[data-theme] .admin-sidebar-toggle:focus-visible,html[data-theme] .admin-nav-link:focus-visible{outline:2px solid var(--accent);outline-offset:2px}html[data-theme] .admin-nav{overflow-y:auto;min-height:0}html[data-theme] .admin-nav-group{display:grid;gap:4px}html[data-theme] .admin-nav-group-toggle{width:100%;border:0;background:transparent;text-align:start;cursor:pointer;font-family:inherit}html[data-theme] .admin-nav-group.current>.admin-nav-group-toggle{color:var(--accent-contrast)}html[data-theme] .admin-nav-group.current>.admin-nav-group-toggle svg:first-child{color:var(--accent-text)}html[data-theme] .admin-nav-chevron{margin-inline-start:auto;transition:transform .18s}html[data-theme] .admin-nav-group.open .admin-nav-chevron{transform:rotate(180deg)}html[data-theme] .admin-nav-children{display:grid;gap:4px;margin-inline-start:20px;padding-inline-start:10px;border-inline-start:1px solid color-mix(in srgb,var(--line) 30%,transparent)}html[data-theme] .admin-nav-child{min-height:40px;padding-block:3px;font-size:14.5px}html[data-theme] .admin-shell{transition:grid-template-columns .14s var(--ease-out)}html[data-theme] .admin-brand-copy{min-width:0}html[data-theme] .admin-shell .admin-brand-copy strong{font-size:18px;white-space:nowrap}html[data-theme] .admin-brand{padding-inline-end:44px}html[data-theme] .admin-sidebar{min-width:0}html[data-theme] .admin-shell.nav-collapsed{grid-template-columns:76px minmax(0,1fr)}html[data-theme] .nav-collapsed .admin-sidebar{overflow:hidden}html[data-theme] .nav-collapsed .admin-sidebar{padding:25px 12px}html[data-theme] .nav-collapsed .admin-brand{justify-content:center;padding:2px 0 64px}html[data-theme] .nav-collapsed .admin-brand-copy,html[data-theme] .nav-collapsed .admin-nav-label,html[data-theme] .nav-collapsed .admin-nav-link>span,html[data-theme] .nav-collapsed .admin-nav-chevron,html[data-theme] .nav-collapsed .admin-secure-note span{display:none}html[data-theme] .nav-collapsed .admin-sidebar-toggle{top:76px;inset-inline-end:auto;inset-inline-start:21px}html[data-theme] .nav-collapsed .admin-nav-link{justify-content:center;padding:0}html[data-theme] .nav-collapsed .admin-secure-note{justify-content:center}
@media(max-width:1440px){.admin-topbar-actions .theme-trigger-copy,.admin-sound-toggle span{display:none}.admin-sound-toggle{width:36px;padding:0}}
@media(max-width:1320px){.admin-account-details strong{max-width:160px}}
@media(max-width:1060px){.admin-account-details{display:none}.admin-assistant-button span{display:none}.admin-assistant-button{width:36px;padding:0;justify-content:center}}
@media(max-width:900px){html[data-theme] .admin-shell .admin-brand-copy strong{font-size:15px}html[data-theme] .admin-shell .admin-brand-copy small{font-size:11.5px;letter-spacing:.4px;white-space:nowrap}html[data-theme] .admin-brand{padding-inline-end:40px}.admin-shell{grid-template-columns:210px minmax(0,1fr)}.admin-topbar-row{gap:12px}}
@media(max-width:680px){html[data-theme] .admin-sidebar-toggle{top:14px;inset-inline-end:14px}html[data-theme] .admin-brand{padding-inline-end:48px}html[data-theme] .nav-collapsed .admin-sidebar{padding:15px 16px}html[data-theme] .nav-collapsed .admin-brand{justify-content:flex-start;padding:0 4px}html[data-theme] .nav-collapsed .admin-brand-copy{display:flex}html[data-theme] .nav-collapsed .admin-sidebar-toggle{top:14px;inset-inline-start:auto;inset-inline-end:14px}html[data-theme] .admin-shell:not(.mobile-open) .admin-nav{display:none}html[data-theme] .admin-shell:not(.mobile-open) .admin-brand{padding-bottom:0}html[data-theme] .admin-nav-group,html[data-theme] .admin-nav-children{grid-column:1/-1}html[data-theme] .admin-nav-children{grid-template-columns:1fr 1fr;margin-inline-start:0}}
@media(max-width:680px){.admin-shell{display:block}.admin-sidebar{position:relative;height:auto;min-height:unset;padding:15px 16px}.admin-brand{padding:0 4px 15px}.admin-nav-label{display:none}.admin-nav{grid-template-columns:1fr 1fr}.admin-nav-link{min-height:40px}.admin-sidebar-bottom{display:none}.admin-topbar-row{min-height:60px;flex-wrap:wrap;gap:8px 12px;padding:10px 15px}.admin-account-details{display:none}.admin-sound-toggle span{display:none}.admin-assistant-button span{display:none}.admin-assistant-button{width:36px;padding:0;justify-content:center}.admin-sound-toggle{width:36px;padding:0}.admin-heading-toggle{width:36px;height:36px}.admin-live-indicator{display:none}.admin-breadcrumb{order:1}.admin-account{order:2}}
</style>
