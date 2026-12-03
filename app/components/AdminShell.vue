<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  ArrowLeft, Bell, BellRing, ChartNoAxesCombined, CircleUserRound, LogOut,
  PackageSearch, ShieldCheck, Store, UserRound, Users, Volume2, VolumeX, Warehouse, X, MessageCircle
} from '@lucide/vue'
import { useAdminApi, type AdminCurrentUser } from '../composables/useAdminApi'
import { useAdminNotifications, type AdminNotification } from '../composables/useAdminNotifications'
import AppPreferencesControl from './AppPreferencesControl.vue'
import { useAppPreferences } from '../composables/useAppPreferences'
import ProductApprovalReviewModal from './ProductApprovalReviewModal.vue'
import UserRegistrationReviewModal from './UserRegistrationReviewModal.vue'
import InternalChatPanel from './InternalChatPanel.vue'

const props = defineProps<{
  active: 'dashboard' | 'products' | 'merchants' | 'users'
  title: string
  subtitle: string
}>()

const api = useAdminApi()
const { t, intlLocale } = useAppPreferences()
const user = ref<AdminCurrentUser | null>(null)
const authState = ref<'loading' | 'ready' | 'denied'>('loading')
const authMessage = ref('')
const signOutBusy = ref(false)
const canViewMetrics = computed(() => ['admin', 'dev', 'moderator'].includes(user.value?.role || ''))
const canUseProducts = computed(() => ['admin', 'dev', 'moderator', 'normal'].includes(user.value?.role || ''))
const canManageMerchants = computed(() => ['admin', 'dev'].includes(user.value?.role || ''))
const canManageUsers = computed(() => ['admin', 'dev'].includes(user.value?.role || ''))
const isReadOnly = computed(() => user.value?.role === 'normal')
const notificationApi = useAdminNotifications()
const notificationsOpen = ref(false)
const notificationError = ref('')
const recentNotifications = computed(() => notificationApi.notifications.value.slice(0, 12))
const roleLabel = computed(() => t(user.value?.role ?? 'normal'))
const isSuperadmin = computed(() => user.value?.role === 'admin' && user.value.is_superadmin === true)
const approvalRequestId = ref<string | null>(null)
const userReviewId = ref<string | null>(null)
const internalChatOpen = ref(false)

onMounted(async () => {
  try {
    user.value = await api.getMe()
    const allowed = props.active === 'dashboard' ? canViewMetrics.value : props.active === 'merchants' ? canManageMerchants.value : props.active === 'users' ? canManageUsers.value : canUseProducts.value
    if (!allowed) {
      authMessage.value = props.active === 'dashboard' && !canViewMetrics.value
        ? t('readOnlyAccess')
        : t('accessRestricted')
      authState.value = 'denied'
      return
    }
    authState.value = 'ready'
    await notificationApi.start()
  } catch (error) {
    authMessage.value = error instanceof Error ? error.message : t('accessRestricted')
    authState.value = 'denied'
  }
})
onBeforeUnmount(() => notificationApi.stop())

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
    'product.stock_increased': 'notificationStockIncreasedTitle'
  }
  const key = keys[item.event_type]
  return key ? t(key) : item.title
}

function notificationMessage(item: AdminNotification) {
  const payload = item.payload || {}
  const name = typeof payload.product_name === 'string' ? payload.product_name : ''
  if (!name) return item.message // Older notifications predate localized payload fields.
  const quantity = typeof payload.quantity_after === 'number' ? payload.quantity_after :
    typeof payload.quantity === 'number' ? payload.quantity : 0
  const amount = typeof payload.units_removed === 'number' ? payload.units_removed :
    typeof payload.units_added === 'number' ? payload.units_added : 0
  const number = (value: number) => new Intl.NumberFormat(intlLocale.value).format(value)
  const keyByEvent: Record<string, string> = {
    'product.created': 'notificationNewMessage',
    'product.out_of_stock': 'notificationOutMessage',
    'product.restocked': 'notificationRestockedMessage',
    'product.sold': 'notificationSoldMessage',
    'product.stock_increased': 'notificationStockIncreasedMessage'
  }
  const key = keyByEvent[item.event_type]
  if (!key) return item.message
  return t(key)
    .replaceAll('{name}', name)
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
    await navigateTo({ path: '/', query: { conversation_id: conversationId } })
    return
  }
  if (item.resource_type === 'product' && item.resource_id) {
    await navigateTo({ path: '/admin/products', query: { product: item.resource_id } })
  }
}

async function signOut() {
  signOutBusy.value = true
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
  <div class="admin-shell">
    <aside class="admin-sidebar">
      <NuxtLink to="/" class="admin-brand" aria-label="AIWarehouse home">
        <span class="admin-brand-mark"><Warehouse :size="21" /></span>
        <span class="admin-brand-copy"><strong>Warehouse<span>AI</span></strong><small>{{ t('warehouseControl') }}</small></span>
      </NuxtLink>

      <div class="admin-nav-label">{{ t('workspace') }}</div>
      <nav class="admin-nav" :aria-label="t('administration')">
        <NuxtLink v-if="canViewMetrics" to="/admin/dashboard" :class="['admin-nav-link', { active: active === 'dashboard' }]">
          <ChartNoAxesCombined :size="18" /><span>{{ t('dashboard') }}</span><span v-if="active === 'dashboard'" class="nav-current-dot" />
        </NuxtLink>
        <NuxtLink to="/admin/products" :class="['admin-nav-link', { active: active === 'products' }]">
          <PackageSearch :size="18" /><span>{{ t('products') }}</span><span v-if="active === 'products'" class="nav-current-dot" />
        </NuxtLink>
        <NuxtLink v-if="canManageMerchants" to="/admin/merchants" :class="['admin-nav-link', { active: active === 'merchants' }]">
          <Store :size="18" /><span>{{ t('merchants') }}</span><span v-if="active === 'merchants'" class="nav-current-dot" />
        </NuxtLink>
        <NuxtLink v-if="canManageUsers" to="/admin/users" :class="['admin-nav-link', { active: active === 'users' }]">
          <Users :size="18" /><span>{{ t('users') }}</span><span v-if="active === 'users'" class="nav-current-dot" />
        </NuxtLink>
        <button v-if="user" type="button" class="admin-nav-link admin-chat-nav-link" @click="internalChatOpen = true">
          <MessageCircle :size="18" /><span>{{ t('chatTitle') }}</span><span class="admin-chat-online-dot" />
        </button>
      </nav>

      <div class="admin-sidebar-bottom">
        <div class="admin-secure-note"><ShieldCheck :size="16" /><span>{{ t('privateWorkspace') }}</span></div>
        <NuxtLink to="/" class="back-to-chat"><ArrowLeft :size="15" /> {{ t('backToAssistant') }}</NuxtLink>
      </div>
    </aside>

    <section class="admin-main">
      <header class="admin-topbar">
        <div class="admin-breadcrumb"><span>CatalogAI</span><span class="breadcrumb-sep">/</span><strong>{{ t('administration') }}</strong></div>
        <div v-if="user" class="admin-topbar-actions">
          <AppPreferencesControl />
          <div class="admin-notification-wrap">
            <button class="admin-notification-button" type="button" :aria-label="t('notifications')" :aria-expanded="notificationsOpen" @click="toggleNotifications">
              <BellRing v-if="notificationApi.unreadCount.value > 0" :size="18" />
              <Bell v-else :size="18" />
              <span v-if="notificationApi.unreadCount.value" class="admin-notification-count">{{ notificationApi.unreadCount.value > 99 ? '99+' : notificationApi.unreadCount.value }}</span>
            </button>
            <section v-if="notificationsOpen" class="admin-notification-panel" :aria-label="t('notifications')">
              <header><div><strong>{{ t('notifications') }}</strong><small><span :class="['notification-connection-dot', { online: notificationApi.connected.value }]" />{{ notificationApi.connected.value ? t('notificationLive') : t('notificationReconnect') }}</small></div><button v-if="notificationApi.unreadCount.value" class="notification-mark-all" @click="markAllNotificationsRead">{{ t('markAllRead') }}</button><button class="notification-close" :aria-label="t('closeNotifications')" @click="notificationsOpen = false"><X :size="15" /></button></header>
              <p v-if="notificationError" class="notification-error" role="alert">{{ notificationError }}</p>
              <div v-if="notificationApi.loading.value && !recentNotifications.length" class="notification-empty">{{ t('notificationsLoading') }}</div>
              <div v-else-if="!recentNotifications.length" class="notification-empty"><Bell :size="22" /><strong>{{ t('notificationsEmpty') }}</strong><span>{{ t('notificationActivity') }}</span></div>
              <button v-for="item in recentNotifications" :key="item.id" class="notification-item" :class="{ unread: !item.read_at }" @click="openNotification(item)">
                <span class="notification-item-icon" :class="item.event_type.replaceAll('.', '-')"><UserRound v-if="item.event_type === 'user.registration_pending'" :size="16" /><PackageSearch v-else-if="item.event_type === 'product.created'" :size="16" /><ShieldCheck v-else-if="item.event_type === 'product.out_of_stock' || item.event_type.startsWith('product.approval.')" :size="16" /><BellRing v-else :size="16" /></span>
                <span class="notification-item-copy"><strong>{{ notificationTitle(item) }}</strong><span>{{ notificationMessage(item) }}</span><small>{{ formatNotificationDate(item.created_at) }}</small></span>
                <span v-if="!item.read_at" class="notification-unread-dot" />
              </button>
              <footer><span>{{ notificationApi.unreadCount.value }} {{ t('notificationsUnread') }}</span><span>{{ t('notificationsSaved') }}</span></footer>
            </section>
          </div>
          <button class="admin-sound-toggle" type="button" :aria-pressed="notificationApi.soundEnabled.value" :title="notificationApi.soundEnabled.value ? t('disableSound') : t('enableSound')" @click="notificationApi.setSoundEnabled(!notificationApi.soundEnabled.value)">
            <Volume2 v-if="notificationApi.soundEnabled.value" :size="16" /><VolumeX v-else :size="16" /><span>{{ notificationApi.soundEnabled.value ? t('soundOn') : t('soundOff') }}</span>
          </button>
        </div>
        <div v-if="user" class="admin-account">
          <span class="admin-account-avatar"><CircleUserRound :size="19" /></span>
          <span class="admin-account-details"><strong>{{ user.email }}</strong><small>{{ roleLabel }}</small></span>
          <button class="admin-logout" :disabled="signOutBusy" :title="t('signOut')" :aria-label="t('signOut')" @click="signOut"><LogOut :size="16" /></button>
        </div>
      </header>

      <main class="admin-content">
        <div class="admin-page-heading">
          <div><p class="admin-eyebrow">{{ t('catalogEyebrow') }}</p><h1>{{ title }}</h1><p>{{ subtitle }}</p></div>
          <div class="admin-heading-status"><span v-if="isReadOnly" class="admin-readonly-indicator"><ShieldCheck :size="13" /> {{ t('readOnlyUpper') }}</span><span class="admin-live-indicator"><span /> {{ t('liveCatalogUpper') }}</span></div>
        </div>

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
  </div>
</template>

<style>
.superadmin-toggle{display:inline-flex;align-items:center;gap:5px;color:#718098;font-size:12px;white-space:nowrap}.superadmin-toggle input{accent-color:#526fe5}
.admin-shell{--ink:#172236;--muted:#758197;--line:#e8edf3;--paper:#f6f8fb;--navy:#101a2b;--blue:#476ef0;min-height:100vh;background:var(--paper);color:var(--ink);display:grid;grid-template-columns:248px minmax(0,1fr);font-family:Inter,ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
.admin-shell *{box-sizing:border-box}.admin-sidebar{background:var(--navy);color:#d9e1ef;padding:25px 17px;display:flex;flex-direction:column;min-height:100vh;position:sticky;top:0;height:100vh}
.admin-brand{display:flex;align-items:center;gap:12px;text-decoration:none;color:#fff;padding:2px 8px 34px}.admin-brand-mark{height:40px;width:40px;border-radius:13px;background:linear-gradient(145deg,#6c8cff,#4260df);display:grid;place-items:center;box-shadow:0 8px 22px #3e60dc55}.admin-brand-copy{display:flex;flex-direction:column;gap:2px}.admin-brand-copy strong{font-size:22px;letter-spacing:-.7px}.admin-brand-copy strong span{color:#8ca3ff}.admin-brand-copy small{font-size:11px;letter-spacing:1.45px;color:#8290a8;font-weight:700}.admin-nav-label{font-size:12px;letter-spacing:1.4px;font-weight:800;color:#74839c;padding:0 11px 12px}.admin-nav{display:grid;gap:6px}.admin-nav-link{height:46px;border-radius:11px;padding:0 12px;color:#aab6c9;text-decoration:none;display:flex;align-items:center;gap:12px;font-size:15px;font-weight:700;transition:.18s}.admin-nav-link:hover{background:#ffffff0d;color:white}.admin-chat-nav-link{width:100%;border:0;background:transparent;text-align:start;cursor:pointer;font-family:inherit}.admin-chat-online-dot{width:7px;height:7px;border-radius:50%;background:#40b783;margin-inline-start:auto;box-shadow:0 0 0 3px #40b78322}.admin-nav-link.active{background:#263a60;color:white;box-shadow:inset 3px 0 #86a0ff}.admin-nav-link.active svg{color:#9cb2ff}.nav-current-dot{width:6px;height:6px;border-radius:50%;background:#8ba5ff;margin-left:auto}.admin-sidebar-bottom{margin-top:auto;display:grid;gap:15px}.admin-secure-note{padding:13px 10px;border-top:1px solid #ffffff13;color:#8e9bb0;font-size:13px;display:flex;align-items:center;gap:8px}.admin-secure-note svg{color:#82a0ff}.back-to-chat{height:40px;display:flex;align-items:center;gap:8px;padding:0 11px;border-radius:10px;color:#d6deeb;background:#ffffff0c;text-decoration:none;font-size:14px;font-weight:700}.back-to-chat:hover{background:#ffffff17}.admin-main{min-width:0}.admin-topbar{height:72px;border-bottom:1px solid var(--line);background:#ffffffdd;display:flex;align-items:center;justify-content:space-between;padding:0 38px;gap:20px}.admin-breadcrumb{font-size:14px;color:#8a95a7;display:flex;align-items:center;gap:10px}.admin-breadcrumb strong{color:#354259;font-weight:700}.breadcrumb-sep{color:#c4ccd7}.admin-account{display:flex;align-items:center;gap:10px}.admin-account-avatar{width:35px;height:35px;background:#edf1ff;color:#536fe6;border-radius:12px;display:grid;place-items:center}.admin-account-details{display:grid;gap:2px}.admin-account-details strong{font-size:13px;max-width:230px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.admin-account-details small{font-size:12px;color:var(--muted);text-transform:capitalize}.admin-logout{border:0;background:transparent;color:#8d98a8;border-radius:8px;width:34px;height:34px;display:grid;place-items:center;cursor:pointer}.admin-logout:hover{background:#f1f3f7;color:#3e4c62}.admin-content{max-width:1480px;margin:0 auto;padding:36px 38px 54px}.admin-page-heading{display:flex;align-items:flex-end;justify-content:space-between;gap:20px;margin-bottom:28px}.admin-eyebrow{font-size:12px;letter-spacing:1.65px;font-weight:800;color:#7787a1;margin:0 0 9px}.admin-page-heading h1{font-size:32px;line-height:1.15;letter-spacing:-1px;margin:0;color:#152238}.admin-page-heading p:not(.admin-eyebrow){font-size:15px;color:#79869a;margin:8px 0 0}.admin-heading-status{display:flex;align-items:center;gap:8px}.admin-readonly-indicator{display:inline-flex;align-items:center;gap:6px;padding:8px 10px;border:1px solid #e5e9f0;border-radius:999px;color:#738197;background:#fff;font-size:11px;letter-spacing:.8px;font-weight:800;white-space:nowrap}.admin-live-indicator{display:flex;align-items:center;gap:7px;border:1px solid #dcece5;background:#f4fbf7;padding:8px 11px;border-radius:999px;font-size:11px;letter-spacing:.9px;font-weight:800;color:#3e8e68;white-space:nowrap}.admin-live-indicator span{width:6px;height:6px;background:#41b681;border-radius:50%;box-shadow:0 0 0 3px #41b68120}.admin-state-card{min-height:120px;background:white;border:1px solid var(--line);border-radius:16px;padding:24px;display:flex;align-items:center;gap:13px;color:#68758b;font-size:15px;box-shadow:0 6px 24px #21304b08}.admin-state-error{align-items:flex-start;color:#9d5360}.admin-state-error strong{color:#49313a}.admin-state-error p{margin:5px 0 10px;font-size:14px}.admin-state-error a{font-size:14px;color:#486ce7;font-weight:700}.admin-spinner{width:18px;height:18px;border:2px solid #dce4f3;border-top-color:#5475ee;border-radius:50%;animation:admin-spin .8s linear infinite}@keyframes admin-spin{to{transform:rotate(360deg)}}
.admin-topbar-actions{display:flex;align-items:center;gap:8px}.admin-notification-wrap{position:relative}.admin-notification-button,.admin-sound-toggle{height:36px;display:flex;align-items:center;justify-content:center;gap:7px;border:1px solid #e7ebf2;background:#fff;color:#718098;border-radius:10px;cursor:pointer;position:relative}.admin-notification-button{width:38px}.admin-notification-button:hover,.admin-sound-toggle:hover{background:#f7f8ff;color:#4e6fe6;border-color:#dce4ff}.admin-notification-count{position:absolute;top:-5px;right:-5px;min-width:17px;height:17px;border-radius:99px;background:#e15f68;color:#fff;font-size:11px;font-weight:800;display:grid;place-items:center;padding:0 4px;border:2px solid white}.admin-sound-toggle{padding:0 10px;font-size:12px;font-weight:700}.admin-notification-panel{position:absolute;right:0;top:46px;width:min(390px,calc(100vw - 28px));background:#fff;border:1px solid #e5eaf2;border-radius:15px;box-shadow:0 18px 55px #172b4b24;z-index:80;overflow:hidden}.admin-notification-panel>header{display:flex;align-items:center;gap:9px;padding:14px 14px 12px;border-bottom:1px solid #edf0f5}.admin-notification-panel>header>div{display:grid;gap:4px;flex:1}.admin-notification-panel>header strong{font-size:15px;color:#29374c}.admin-notification-panel>header small{display:flex;align-items:center;gap:6px;color:#98a3b3;font-size:11px}.notification-connection-dot{width:6px;height:6px;border-radius:50%;background:#d2a15e}.notification-connection-dot.online{background:#42b984;box-shadow:0 0 0 3px #42b98420}.notification-mark-all,.notification-close{border:0;background:transparent;color:#5973df;font-size:12px;font-weight:750;cursor:pointer}.notification-close{width:25px;height:25px;display:grid;place-items:center;color:#95a0b0}.notification-item{width:100%;border:0;border-bottom:1px solid #f0f2f6;background:white;text-align:left;padding:12px 13px;display:flex;align-items:flex-start;gap:10px;cursor:pointer}.notification-item:hover{background:#fafbff}.notification-item.unread{background:#f7f9ff}.notification-item-icon{width:31px;height:31px;border-radius:10px;background:#eef2ff;color:#5975e8;flex-shrink:0;display:grid;place-items:center}.notification-item-icon.product-out-of-stock{background:#fff0ed;color:#d77968}.notification-item-copy{min-width:0;display:grid;gap:4px;flex:1}.notification-item-copy strong{font-size:12px;color:#344158}.notification-item-copy>span{font-size:12px;line-height:1.45;color:#7c899c}.notification-item-copy small{font-size:11px;color:#a3adba}.notification-unread-dot{width:7px;height:7px;border-radius:50%;background:#5d79ed;margin-top:4px;flex-shrink:0}.notification-empty{min-height:130px;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:7px;color:#9aa5b4;font-size:12px}.notification-empty strong{font-size:13px;color:#536178}.notification-error{margin:8px 12px;color:#b14e59;font-size:12px}.admin-notification-panel>footer{display:flex;justify-content:space-between;gap:10px;padding:10px 13px;background:#fafbfd;color:#9ba6b5;font-size:11px}
@media(max-width:900px){.admin-shell{grid-template-columns:210px minmax(0,1fr)}.admin-topbar{padding:0 24px}.admin-content{padding:28px 24px 44px}}
@media(max-width:680px){.admin-shell{display:block}.admin-sidebar{position:relative;height:auto;min-height:unset;padding:15px 16px}.admin-brand{padding:0 4px 15px}.admin-nav-label{display:none}.admin-nav{grid-template-columns:1fr 1fr}.admin-nav-link{height:40px}.admin-sidebar-bottom{display:none}.admin-topbar{height:60px;padding:0 16px}.admin-account-details{display:none}.admin-sound-toggle span{display:none}.admin-sound-toggle{width:36px;padding:0}.admin-content{padding:25px 15px 38px}.admin-page-heading{align-items:flex-start;flex-direction:column;margin-bottom:20px}.admin-page-heading h1{font-size:28px}.admin-live-indicator{display:none}.admin-heading-status{align-items:flex-start}.admin-readonly-indicator{font-size:10px}}
</style>
