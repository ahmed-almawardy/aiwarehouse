<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Activity, CalendarDays, CheckCircle2, CircleUserRound, Filter, Pencil, Trash2, UserPlus, RefreshCw, Search, ShieldCheck, UserRound, Users, X, XCircle } from '@lucide/vue'
import AdminShell from '../../components/AdminShell.vue'
import UserRegistrationReviewModal from '../../components/UserRegistrationReviewModal.vue'
import UserAccountDialog from '../../components/UserAccountDialog.vue'
import { canManageAccounts } from '../../utils/access'
import { useConfirm } from '../../composables/useConfirm'
import { useActionToast } from '../../composables/useActionToast'
import { useAdminApi, type AdminCurrentUser } from '../../composables/useAdminApi'
import { useCurrentUser } from '../../composables/useCurrentUser'
import { useAdminNotifications } from '../../composables/useAdminNotifications'
import type { AdminUser } from '../../types/catalog'
import { useAppPreferences } from '../../composables/useAppPreferences'
import { useAutosave } from '../../composables/useAutosave'

useSeoMeta({ title: 'Users — AI Warehouse', description: 'User directory for AI Warehouse administrators and developers.' })
const currentUser = useCurrentUser() // shared signed-in user (useState): one request per page load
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
// The user search and filters survive a page refresh (auto-save; filtering happens in the browser).
useAutosave('users.filters', () => ({ search: search.value, role: roleFilter.value, status: statusFilter.value }), saved => {
  search.value = typeof saved.search === 'string' ? saved.search : ''
  roleFilter.value = ['all', 'admin', 'dev', 'moderator', 'normal'].includes(saved.role) ? saved.role : 'all'
  statusFilter.value = ['all', 'active', 'inactive'].includes(saved.status) ? saved.status : 'all'
})
const reviewUserId = ref<string | null>(null)
const isSuperadmin = computed(() => actor.value?.role === 'admin' && actor.value.is_superadmin)

const canManage = computed(() => canManageAccounts(actor.value))
const api = useAdminApi()
const { confirm } = useConfirm()
const toast = useActionToast()
const deleting = ref(false)
const dialog = ref<{ mode: 'create' | 'edit'; account: AdminUser | null } | null>(null)
function changed(before: AdminUser | null | undefined) {
  if (!before) return false
  const live = users.value.find(item => item.id === before.id)
  return !live || live.email !== before.email || live.phone !== before.phone || live.role !== before.role
    || live.is_active !== before.is_active || live.is_superadmin !== before.is_superadmin
}

function openDialog(mode: 'create' | 'edit', account: AdminUser | null = null) {
  dialog.value = { mode, account }
}

function saved(user: AdminUser) {
  toast.done(dialog.value?.mode === 'create' ? 'accountCreated' : 'accountUpdated', { detail: user.email })
  dialog.value = null
  if (users.value.some(item => item.id === user.id)) users.value = users.value.map(item => item.id === user.id ? user : item)
  else users.value.unshift(user)
}

async function removeUser(account: AdminUser) {
  if (deleting.value || !await confirm({
    title: t('deleteUser'),
    message: t('deleteUserWarning').replace('{email}', account.email),
    confirmLabel: t('deleteUser'),
  })) return
  if (changed(account)) return toast.failed(t('accountChanged'))
  deleting.value = true
  try {
    await api.deleteUser(account.id)
    users.value = users.value.filter(item => item.id !== account.id)
    toast.done('accountDeleted', { detail: account.email })
    void realtime.loadNotifications().catch(() => undefined)
  } catch (cause) {
    toast.failed(cause instanceof Error ? cause.message : t('err_unknown'))
  } finally {
    deleting.value = false
  }
}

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
  window.addEventListener('aiwarehouse:users-snapshot', handleUsersSnapshot)
  window.addEventListener('aiwarehouse:realtime-status', handleRealtimeStatus)
  try {
    actor.value = await currentUser.load()
    if (actor.value.role === 'admin' || actor.value.role === 'dev') await loadUsers()
    else error.value = t('accessRestricted')
  } catch {
    actor.value = null
    error.value = t('accessRestricted')
  }
})
onBeforeUnmount(() => {
  window.removeEventListener('aiwarehouse:users-snapshot', handleUsersSnapshot)
  window.removeEventListener('aiwarehouse:realtime-status', handleRealtimeStatus)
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
      <button v-if="canManage" class="users-refresh admin-primary-button" @click="openDialog('create')"><UserPlus :size="16" />{{ t('addUser') }}</button>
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
        <label class="filter-select"><Filter :size="14" /><select v-model="roleFilter" :aria-label="t('role')"><option value="all">{{ t('allRoles') }}</option><option value="admin">{{ t('admin') }}</option><option value="dev">{{ t('dev') }}</option><option value="moderator">{{ t('moderator') }}</option><option value="normal">{{ t('normal') }}</option></select></label>
        <label class="filter-select"><Activity :size="14" /><select v-model="statusFilter" :aria-label="t('status')"><option value="all">{{ t('allStatuses') }}</option><option value="active">{{ t('active') }}</option><option value="inactive">{{ t('inactive') }}</option></select></label>
      </div>
      <p v-if="error" class="users-error" role="alert">{{ error }} <button @click="loadUsers(true)">{{ t('retry') }}</button></p>
      <AppLoader v-if="loading" />
      <div v-else-if="!filteredUsers.length" class="users-state"><UserRound :size="23" />{{ users.length ? t('noUsersMatch') : t('noAccounts') }}</div>
      <div v-else class="users-table-wrap">
        <table class="users-table">
          <thead><tr><th>{{ t('user') }}</th><th>{{ t('phone') }}</th><th>{{ t('role') }}</th><th>{{ t('accountStatus') }}</th><th>{{ t('superadmin') }}</th><th>{{ t('registered') }}</th><th v-if="canManage">{{ t('actions') }}</th></tr></thead>
          <tbody>
            <tr v-for="item in filteredUsers" :key="item.id">
              <td><div class="user-identity"><span class="user-avatar"><CircleUserRound :size="17" /></span><span><strong><bdi>{{ item.email }}</bdi></strong><small>{{ item.id.slice(0, 8) }}</small></span></div></td>
              <td :data-label="t('phone')"><bdi dir="ltr">{{ item.phone || '—' }}</bdi></td>
              <td :data-label="t('role')"><span class="role-pill" :class="`role-${item.role}`">{{ roleLabel(item.role) }}</span></td>
              <td :data-label="t('accountStatus')"><span class="status-pill" :class="item.is_active ? 'is-active' : 'is-inactive'"><i />{{ item.is_active ? t('active') : t('inactive') }}</span></td>
              <td :data-label="t('superadmin')"><span v-if="item.is_superadmin" class="superadmin-badge"><ShieldCheck :size="13" />{{ t('yes') }}</span><span v-else class="muted-dash">—</span></td>
              <td :data-label="t('registered')"><span class="date-cell"><CalendarDays :size="13" />{{ dateLabel(item.created_at) }}</span></td>
              <td v-if="canManage" :data-label="t('actions')">
                <span v-if="item.id === actor?.id" class="muted-dash">{{ t('ownAccount') }}</span>
                <span v-else-if="item.role === 'dev' && actor?.role !== 'dev'" class="muted-dash">—</span>
                <div v-else class="account-actions">
                  <template v-if="isSuperadmin">
                    <button v-if="!item.is_active" class="review-user-button" @click="reviewUserId = item.id">{{ t('reviewUser') }}</button>
                  </template>
                  <button class="review-user-button" :title="t('editUser')" :aria-label="t('editUser') + ' ' + item.email" @click="openDialog('edit', item)"><Pencil :size="15" /></button>
                  <button class="review-user-button remove" :title="t('deleteUser')" :aria-label="t('deleteUser') + ' ' + item.email" :disabled="deleting" @click="removeUser(item)"><Trash2 :size="15" /></button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
    <p class="users-footnote"><ShieldCheck :size="14" />{{ t('usersAccessNote') }}</p>
    <UserAccountDialog v-if="dialog && canManage" :mode="dialog.mode" :account="dialog.account"
      :developer="actor?.role === 'dev'" :stale="changed(dialog.account)" @close="dialog = null" @saved="saved" />
    <UserRegistrationReviewModal :user-id="reviewUserId" @close="reviewUserId = null" @saved="void loadUsers(true)" />
  </AdminShell>
</template>

<style scoped>
.users-toolbar{display:flex;align-items:center;justify-content:flex-end;gap:12px;margin-bottom:18px}.users-live{display:inline-flex;align-items:center;gap:7px;color:var(--warning);font-size:13px;font-weight:750}.users-live i{width:7px;height:7px;border-radius:50%;background:color-mix(in srgb, var(--warning) 60%, var(--panel))}.users-live.connected{color:var(--success)}.users-live.connected i{background:var(--success);box-shadow:0 0 0 3px color-mix(in srgb, color-mix(in srgb, var(--success) 100%, transparent) 13%, transparent)}.users-refresh{height:35px;display:inline-flex;align-items:center;gap:7px;padding:0 11px;border:1px solid var(--line);border-radius:9px;background:var(--panel);color:var(--muted);font-size:13px;font-weight:750;cursor:pointer}.users-refresh:disabled{opacity:.55;cursor:wait}.spin{animation:spin .8s linear infinite}@keyframes spin{to{transform:rotate(360deg)}}.users-stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:13px;margin-bottom:19px}.users-stats article{min-height:116px;padding:15px;border:1px solid var(--line);border-radius:13px;background:var(--panel);display:grid;grid-template-columns:35px 1fr;align-items:center;column-gap:10px}.stat-icon{width:34px;height:34px;display:grid;place-items:center;border-radius:10px}.stat-icon.all{background:var(--accent-soft);color:var(--accent-text)}.stat-icon.active{background:var(--panel-3);color:var(--success)}.stat-icon.pending{background:var(--danger-soft);color:var(--danger)}.stat-icon.admins{background:var(--accent-soft);color:var(--accent-text)}.users-stats small{color:var(--muted);font-size:13px}.users-stats strong{grid-column:2;font-size:25px;letter-spacing:-.7px;color:var(--text)}.users-directory{border:1px solid var(--line);border-radius:14px;background:var(--panel);overflow:hidden}.directory-header{padding:17px 19px;display:flex;justify-content:space-between;align-items:flex-end;gap:12px;border-bottom:1px solid var(--line)}.directory-header h2{margin:0;color:var(--text);font-size:16px}.directory-header p{margin:5px 0 0;color:var(--muted-2);font-size:13px}.directory-count{color:var(--muted);font-size:13px;font-weight:750}.users-filters{display:flex;align-items:center;gap:9px;padding:13px 16px;border-bottom:1px solid var(--line)}.users-search,.filter-select{height:36px;display:flex;align-items:center;gap:8px;padding:0 10px;border:1px solid var(--line);border-radius:9px;color:var(--muted);background:var(--panel)}.users-search{flex:1;min-width:140px}.users-search input{flex:1;min-width:0;border:0;outline:0;background:transparent;color:var(--text);font:inherit;font-size:13px}.users-search button{border:0;background:transparent;color:var(--muted);cursor:pointer}.filter-select select{border:0;outline:0;background:transparent;color:var(--muted);font:inherit;font-size:13px}.users-table-wrap{overflow:auto}.users-table{width:100%;border-collapse:collapse;white-space:nowrap}.users-table th{padding:12px 14px;background:var(--panel);text-align:start;color:var(--muted);font-size:12.5px;font-weight:800;letter-spacing:.5px;text-transform:uppercase}.users-table td{padding:13px 14px;border-top:1px solid var(--line);color:var(--muted);font-size:13px}.user-identity{display:flex;align-items:center;gap:9px}.user-avatar{width:31px;height:31px;display:grid;place-items:center;border-radius:9px;background:var(--accent-soft);color:var(--accent-text)}.user-identity>span:last-child{display:grid;gap:4px}.user-identity strong{color:var(--text);font-size:13px}.user-identity small{color:var(--muted-2);font-size:11.5px}.role-pill,.status-pill,.superadmin-badge{display:inline-flex;align-items:center;gap:5px;padding:5px 8px;border-radius:99px;font-size:12.5px;font-weight:750}.role-admin{background:var(--accent-soft);color:var(--accent-text)}.role-dev{background:var(--accent-soft);color:var(--accent-text)}.role-moderator{background:var(--warning-soft);color:var(--warning)}.role-normal{background:var(--panel-3);color:var(--success)}.status-pill i{width:6px;height:6px;border-radius:50%;background:currentColor}.is-active{background:var(--panel-3);color:var(--success)}.is-inactive{background:var(--danger-soft);color:var(--danger)}.superadmin-badge{background:var(--accent-soft);color:var(--accent-text)}.muted-dash{color:var(--muted-2)}.date-cell{display:inline-flex;align-items:center;gap:5px;color:var(--muted)}.review-user-button{height:28px;padding:0 9px;border:1px solid var(--accent-border);border-radius:7px;background:var(--panel);color:var(--accent-text);font-size:12.5px;font-weight:750;cursor:pointer}.review-user-button:disabled{opacity:.4;cursor:not-allowed}.users-state{min-height:140px;display:flex;align-items:center;justify-content:center;gap:8px;color:var(--muted-2);font-size:14px}.users-error{padding:12px 15px;margin:0;color:var(--danger);font-size:13px;background:var(--panel-2)}.users-error button{margin-inline-start:8px;border:0;background:transparent;color:var(--accent-text);font-weight:750;cursor:pointer}.users-footnote{display:flex;align-items:flex-start;gap:7px;margin:14px 1px;color:var(--muted);font-size:13px;line-height:1.55}.users-footnote svg{flex:none;color:var(--accent-text)}@media(max-width:900px){.users-stats{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:600px){.users-filters{align-items:stretch;flex-direction:column}.filter-select{width:100%}.users-toolbar{justify-content:space-between}}

.users-toolbar{flex-wrap:wrap}
.account-actions{display:flex;align-items:center;gap:6px}
.account-actions button{display:inline-flex;align-items:center;justify-content:center;min-width:34px;height:34px}
.account-actions button:hover{background:var(--accent-soft)}
.account-actions .remove{color:var(--danger);border-color:var(--line-strong)}
.account-actions .remove:hover{background:var(--danger-soft)}
.users-directory{container-type:inline-size}
.user-identity strong{white-space:normal;overflow-wrap:anywhere}
.user-avatar{flex:none}
@container (max-width:1000px){
  .users-table,.users-table tbody{display:block}
  .users-table thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
  .users-table tbody{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,310px),1fr));gap:12px;padding:12px}
  .users-table tr{display:grid;align-content:start;gap:8px;min-width:0;padding:14px;border:1px solid var(--line);border-radius:var(--radius-md)}
  .users-table td{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:6px;padding:0;border:0;white-space:normal}
  .users-table td:first-child{padding-bottom:10px;border-bottom:1px solid var(--line)}
  .users-table td[data-label]::before{content:attr(data-label);color:var(--muted);font-size:12px}
  .account-actions button{min-width:40px;height:40px}
  .user-identity,.user-identity>span:last-child{min-width:0}
}
@container (max-width:540px){
  .users-filters{align-items:stretch;flex-direction:column}
}
</style>