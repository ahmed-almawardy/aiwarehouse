<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Activity, CalendarDays, CheckCircle2, CircleUserRound, Filter, RefreshCw, Search, ShieldCheck, UserRound, Users, X, XCircle } from '@lucide/vue'
import AdminShell from '../../components/AdminShell.vue'
import UserRegistrationReviewModal from '../../components/UserRegistrationReviewModal.vue'
import { useAdminApi, type AdminCurrentUser } from '../../composables/useAdminApi'
import { useAdminNotifications } from '../../composables/useAdminNotifications'
import type { AdminUser } from '../../types/catalog'
import { useAppPreferences } from '../../composables/useAppPreferences'

useSeoMeta({ title: 'Users — CatalogAI', description: 'User directory for CatalogAI administrators and developers.' })
const api = useAdminApi()
const realtime = useAdminNotifications()
type RealtimeUser = Awaited<ReturnType<typeof realtime.getUsers>>[number]
const { t, intlLocale } = useAppPreferences()
const users = ref<AdminUser[]>([])
const actor = ref<AdminCurrentUser | null>(null)
const loading = ref(true)
const refreshing = ref(false)
const realtimeConnected = ref(false)
const error = ref('')
const search = ref('')
const roleFilter = ref('all')
const statusFilter = ref('all')
const reviewUserId = ref<string | null>(null)
const isSuperadmin = computed(() => actor.value?.role === 'admin' && actor.value.is_superadmin)

// Treat roles from the realtime transport as untrusted strings. Unknown values
// are displayed with the least-privileged role rather than granting privileges.
function normalizeRole(role: string): AdminUser['role'] {
  switch (role) {
    case 'admin':
    case 'dev':
    case 'moderator':
    case 'normal':
      return role
    default:
      return 'normal'
  }
}

function normalizeUsers(items: RealtimeUser[]): AdminUser[] {
  return items.map(user => ({ ...user, role: normalizeRole(user.role) }))
}

const filteredUsers = computed(() => {
  const term = search.value.trim().toLowerCase()
  return users.value.filter(user => {
    const matchesSearch = !term || [user.email, user.phone || '', user.role].some(value => value.toLowerCase().includes(term))
    const matchesRole = roleFilter.value === 'all' || user.role === roleFilter.value
    const matchesStatus = statusFilter.value === 'all' || (statusFilter.value === 'active' ? user.is_active : !user.is_active)
    return matchesSearch && matchesRole && matchesStatus
  })
})
const counts = computed(() => ({
  total: users.value.length,
  active: users.value.filter(user => user.is_active).length,
  pending: users.value.filter(user => !user.is_active).length,
  admins: users.value.filter(user => user.role === 'admin').length,
}))

async function loadUsers(quiet = false) {
  if (quiet) refreshing.value = true
  else loading.value = true
  error.value = ''
  try {
    await realtime.start()
    users.value = normalizeUsers(await realtime.getUsers())
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('usersLoadFailed')
  } finally {
    loading.value = false
    refreshing.value = false
  }
}
function handleUsersSnapshot(event: Event) {
  const detail = (event as CustomEvent<RealtimeUser[]>).detail
  if (Array.isArray(detail)) {
    users.value = normalizeUsers(detail)
    error.value = ''
    loading.value = false
    refreshing.value = false
  }
}
function handleRealtimeStatus(event: Event) {
  realtimeConnected.value = Boolean((event as CustomEvent<{ connected?: boolean }>).detail?.connected)
}
onMounted(async () => {
  window.addEventListener('catalogai:users-snapshot', handleUsersSnapshot)
  window.addEventListener('catalogai:realtime-status', handleRealtimeStatus)
  try {
    actor.value = await api.getMe()
    if (actor.value.role === 'admin' || actor.value.role === 'dev') await loadUsers()
    else error.value = t('accessRestricted')
  } catch {
    actor.value = null
    error.value = t('accessRestricted')
  }
})
onBeforeUnmount(() => {
  window.removeEventListener('catalogai:users-snapshot', handleUsersSnapshot)
  window.removeEventListener('catalogai:realtime-status', handleRealtimeStatus)
})
function dateLabel(value?: string | null) {
  if (!value) return '?'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '?' : new Intl.DateTimeFormat(intlLocale.value, { dateStyle: 'medium', timeStyle: 'short' }).format(date)
}
function roleLabel(role: AdminUser['role']) {
  return role === 'admin' ? t('admin') : role === 'dev' ? t('dev') : role === 'moderator' ? t('moderator') : t('normal')
}
</script>

<template>
  <AdminShell active="users" :title="t('users')" :subtitle="t('usersSubtitle')">
    <div class="users-toolbar">
      <div class="users-live" :class="{ connected: realtimeConnected }"><i />{{ realtimeConnected ? t('liveUpdatesOn') : t('reconnecting') }}</div>
      <button class="users-refresh" :disabled="loading || refreshing" @click="loadUsers(true)"><RefreshCw :size="15" :class="{ spin: refreshing }" />{{ t('refresh') }}</button>
    </div>

    <section class="users-stats">
      <article><span class="stat-icon all"><Users :size="18" /></span><small>{{ t('totalUsers') }}</small><strong>{{ counts.total.toLocaleString(intlLocale) }}</strong></article>
      <article><span class="stat-icon active"><CheckCircle2 :size="18" /></span><small>{{ t('activeUsers') }}</small><strong>{{ counts.active.toLocaleString(intlLocale) }}</strong></article>
      <article><span class="stat-icon pending"><XCircle :size="18" /></span><small>{{ t('inactiveUsers') }}</small><strong>{{ counts.pending.toLocaleString(intlLocale) }}</strong></article>
      <article><span class="stat-icon admins"><ShieldCheck :size="18" /></span><small>{{ t('adminAccounts') }}</small><strong>{{ counts.admins.toLocaleString(intlLocale) }}</strong></article>
    </section>

    <section class="users-directory">
      <header class="directory-header"><div><h2>{{ t('userDirectory') }}</h2><p>{{ t('userDirectoryHint') }}</p></div><span class="directory-count">{{ filteredUsers.length.toLocaleString(intlLocale) }} / {{ users.length.toLocaleString(intlLocale) }}</span></header>
      <div class="users-filters">
        <label class="users-search"><Search :size="15" /><input v-model="search" type="search" :placeholder="t('searchUsers')" /><button v-if="search" type="button" :aria-label="t('clearSearch')" @click="search = ''"><X :size="14" /></button></label>
        <label class="filter-select"><Filter :size="14" /><select v-model="roleFilter"><option value="all">{{ t('allRoles') }}</option><option value="admin">{{ t('admin') }}</option><option value="dev">{{ t('dev') }}</option><option value="moderator">{{ t('moderator') }}</option><option value="normal">{{ t('normal') }}</option></select></label>
        <label class="filter-select"><Activity :size="14" /><select v-model="statusFilter"><option value="all">{{ t('allStatuses') }}</option><option value="active">{{ t('active') }}</option><option value="inactive">{{ t('inactive') }}</option></select></label>
      </div>
      <p v-if="error" class="users-error" role="alert">{{ error }} <button @click="loadUsers(true)">{{ t('retry') }}</button></p>
      <div v-if="loading" class="users-state">{{ t('loadingAccounts') }}</div>
      <div v-else-if="!filteredUsers.length" class="users-state"><UserRound :size="23" />{{ users.length ? t('noUsersMatch') : t('noAccounts') }}</div>
      <div v-else class="users-table-wrap">
        <table class="users-table">
          <thead><tr><th>{{ t('user') }}</th><th>{{ t('phone') }}</th><th>{{ t('role') }}</th><th>{{ t('accountStatus') }}</th><th>{{ t('superadmin') }}</th><th>{{ t('registered') }}</th><th v-if="isSuperadmin">{{ t('actions') }}</th></tr></thead>
          <tbody>
            <tr v-for="item in filteredUsers" :key="item.id">
              <td><div class="user-identity"><span class="user-avatar"><CircleUserRound :size="17" /></span><span><strong>{{ item.email }}</strong><small>{{ item.id.slice(0, 8) }}</small></span></div></td>
              <td>{{ item.phone || '?' }}</td>
              <td><span class="role-pill" :class="`role-${item.role}`">{{ roleLabel(item.role) }}</span></td>
              <td><span class="status-pill" :class="item.is_active ? 'is-active' : 'is-inactive'"><i />{{ item.is_active ? t('active') : t('inactive') }}</span></td>
              <td><span v-if="item.is_superadmin" class="superadmin-badge"><ShieldCheck :size="13" />{{ t('yes') }}</span><span v-else class="muted-dash">?</span></td>
              <td><span class="date-cell"><CalendarDays :size="13" />{{ dateLabel(item.created_at) }}</span></td>
              <td v-if="isSuperadmin"><button v-if="item.role !== 'dev'" class="review-user-button" :disabled="item.id === actor?.id" @click="reviewUserId = item.id">{{ t('reviewUser') }}</button><span v-else class="muted-dash">?</span></td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
    <p class="users-footnote"><ShieldCheck :size="14" />{{ t('usersAccessNote') }}</p>
    <UserRegistrationReviewModal :user-id="reviewUserId" @close="reviewUserId = null" @saved="void loadUsers(true)" />
  </AdminShell>
</template>

<style scoped>
.users-toolbar{display:flex;align-items:center;justify-content:flex-end;gap:12px;margin-bottom:18px}.users-live{display:inline-flex;align-items:center;gap:7px;color:#a07b43;font-size:12px;font-weight:750}.users-live i{width:7px;height:7px;border-radius:50%;background:#c59a54}.users-live.connected{color:#398b66}.users-live.connected i{background:#37ad79;box-shadow:0 0 0 3px #37ad7922}.users-refresh{height:35px;display:inline-flex;align-items:center;gap:7px;padding:0 11px;border:1px solid #e1e7f0;border-radius:9px;background:#fff;color:#65738a;font-size:12px;font-weight:750;cursor:pointer}.users-refresh:disabled{opacity:.55;cursor:wait}.spin{animation:spin .8s linear infinite}@keyframes spin{to{transform:rotate(360deg)}}.users-stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:13px;margin-bottom:19px}.users-stats article{min-height:116px;padding:15px;border:1px solid #e5eaf2;border-radius:13px;background:#fff;display:grid;grid-template-columns:35px 1fr;align-items:center;column-gap:10px}.stat-icon{width:34px;height:34px;display:grid;place-items:center;border-radius:10px}.stat-icon.all{background:#eef2ff;color:#6079e7}.stat-icon.active{background:#eaf8f1;color:#3c9b70}.stat-icon.pending{background:#fff2ed;color:#c47a57}.stat-icon.admins{background:#f2edff;color:#8067d0}.users-stats small{color:#8793a6;font-size:12px}.users-stats strong{grid-column:2;font-size:25px;letter-spacing:-.7px;color:#26354b}.users-directory{border:1px solid #e4eaf2;border-radius:14px;background:#fff;overflow:hidden}.directory-header{padding:17px 19px;display:flex;justify-content:space-between;align-items:flex-end;gap:12px;border-bottom:1px solid #edf0f5}.directory-header h2{margin:0;color:#293950;font-size:16px}.directory-header p{margin:5px 0 0;color:#8a96a8;font-size:12px}.directory-count{color:#8290a4;font-size:12px;font-weight:750}.users-filters{display:flex;align-items:center;gap:9px;padding:13px 16px;border-bottom:1px solid #edf0f5}.users-search,.filter-select{height:36px;display:flex;align-items:center;gap:8px;padding:0 10px;border:1px solid #e3e8f0;border-radius:9px;color:#8491a4;background:#fbfcfe}.users-search{flex:1;min-width:140px}.users-search input{flex:1;min-width:0;border:0;outline:0;background:transparent;color:#33445d;font:inherit;font-size:12px}.users-search button{border:0;background:transparent;color:#8895a8;cursor:pointer}.filter-select select{border:0;outline:0;background:transparent;color:#5d6c83;font:inherit;font-size:12px}.users-table-wrap{overflow:auto}.users-table{width:100%;border-collapse:collapse;white-space:nowrap}.users-table th{padding:12px 14px;background:#fafbfd;text-align:left;color:#8793a6;font-size:11px;font-weight:800;letter-spacing:.5px;text-transform:uppercase}.users-table td{padding:13px 14px;border-top:1px solid #eff2f6;color:#53627a;font-size:12px}.user-identity{display:flex;align-items:center;gap:9px}.user-avatar{width:31px;height:31px;display:grid;place-items:center;border-radius:9px;background:#eef2ff;color:#647de5}.user-identity>span:last-child{display:grid;gap:4px}.user-identity strong{color:#33435a;font-size:12px}.user-identity small{color:#a0aabb;font-size:10px}.role-pill,.status-pill,.superadmin-badge{display:inline-flex;align-items:center;gap:5px;padding:5px 8px;border-radius:99px;font-size:11px;font-weight:750}.role-admin{background:#f0edff;color:#765dc4}.role-dev{background:#eaf1ff;color:#4b6ece}.role-moderator{background:#fff5e8;color:#af7a37}.role-normal{background:#edf8f1;color:#458767}.status-pill i{width:6px;height:6px;border-radius:50%;background:currentColor}.is-active{background:#edf8f2;color:#3f946c}.is-inactive{background:#fff2ee;color:#b87559}.superadmin-badge{background:#f1efff;color:#755fc7}.muted-dash{color:#b4bdc9}.date-cell{display:inline-flex;align-items:center;gap:5px;color:#8995a8}.review-user-button{height:28px;padding:0 9px;border:1px solid #dfe6f2;border-radius:7px;background:#fff;color:#536fda;font-size:11px;font-weight:750;cursor:pointer}.review-user-button:disabled{opacity:.4;cursor:not-allowed}.users-state{min-height:140px;display:flex;align-items:center;justify-content:center;gap:8px;color:#929eb0;font-size:13px}.users-error{padding:12px 15px;margin:0;color:#ac5356;font-size:12px;background:#fff6f5}.users-error button{margin-left:8px;border:0;background:transparent;color:#536fdb;font-weight:750;cursor:pointer}.users-footnote{display:flex;align-items:flex-start;gap:7px;margin:14px 1px;color:#8995a7;font-size:12px;line-height:1.55}.users-footnote svg{flex:none;color:#7188db}@media(max-width:900px){.users-stats{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:600px){.users-filters{align-items:stretch;flex-direction:column}.filter-select{width:100%}.users-toolbar{justify-content:space-between}}
</style>