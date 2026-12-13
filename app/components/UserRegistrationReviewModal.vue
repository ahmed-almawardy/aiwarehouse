<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Check, LoaderCircle, Mail, Phone, ShieldCheck, UserRound, X } from '@lucide/vue'
import { useAdminApi } from '../composables/useAdminApi'
import type { AdminUser } from '../types/catalog'
import { useAutosave } from '../composables/useAutosave'
import { useAppPreferences } from '../composables/useAppPreferences'

const props = defineProps<{ userId: string | null }>()
const emit = defineEmits<{ close: []; saved: [] }>()
const api = useAdminApi()
const { intlLocale } = useAppPreferences()
const user = ref<AdminUser | null>(null)
const role = ref<'normal' | 'moderator' | 'admin'>('normal')
const isActive = ref(false)
const isSuperadmin = ref(false)
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const success = ref('')
const showSuperadmin = computed(() => role.value === 'admin')

// Access choices not yet saved survive a page refresh (auto-save) for the same registration.
type Choices = { userId: string | null; role: 'normal' | 'moderator' | 'admin'; isActive: boolean; isSuperadmin: boolean }
let savedChoices: Choices | null = null
useAutosave('registration.review', (): Choices => ({
  userId: props.userId, role: role.value, isActive: isActive.value, isSuperadmin: isSuperadmin.value,
}), saved => {
  savedChoices = saved
  if (saved.userId && saved.userId === props.userId && user.value) resumeChoices(saved.userId)
})
function resumeChoices(id: string) {
  if (savedChoices?.userId !== id) return
  role.value = ['normal', 'moderator', 'admin'].includes(savedChoices.role) ? savedChoices.role : role.value
  isActive.value = Boolean(savedChoices.isActive)
  isSuperadmin.value = role.value === 'admin' && Boolean(savedChoices.isSuperadmin)
  savedChoices = null
}

watch(() => props.userId, async id => {
  user.value = null
  error.value = ''
  success.value = ''
  if (!id) return
  loading.value = true
  try {
    user.value = await api.getUserForReview(id)
    role.value = user.value.role === 'admin' || user.value.role === 'moderator' ? user.value.role : 'normal'
    isActive.value = user.value.is_active
    isSuperadmin.value = user.value.is_superadmin
    resumeChoices(id)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Could not load this registration.'
  } finally {
    loading.value = false
  }
}, { immediate: true })

watch(role, value => {
  if (value !== 'admin') isSuperadmin.value = false
})

async function save() {
  if (!user.value || saving.value) return
  saving.value = true
  error.value = ''
  success.value = ''
  try {
    user.value = await api.updateUserAccess(user.value.id, {
      role: role.value,
      is_active: isActive.value,
      is_superadmin: showSuperadmin.value && isSuperadmin.value,
    })
    success.value = 'User access settings saved successfully.'
    emit('saved')
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Could not update this user.'
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div v-if="userId" class="user-review-backdrop" @click.self="emit('close')">
    <section class="user-review-modal" role="dialog" aria-modal="true" aria-labelledby="user-review-title">
      <header class="user-review-header">
        <div class="user-review-title"><span class="user-review-icon"><UserRound :size="19" /></span><div><h2 id="user-review-title">Review new user</h2><p>Verify the registration and configure account access</p></div></div>
        <button class="user-review-close" type="button" aria-label="Close" @click="emit('close')"><X :size="18" /></button>
      </header>

      <div v-if="loading" class="user-review-state"><LoaderCircle class="user-review-spin" :size="19" /> Loading registration details…</div>
      <div v-else-if="user" class="user-review-body">
        <div class="user-review-identity">
          <div class="user-review-field"><span><Mail :size="14" /> Email address</span><strong>{{ user.email }}</strong></div>
          <div class="user-review-field"><span><Phone :size="14" /> Phone number</span><strong>{{ user.phone || 'Not provided' }}</strong></div>
          <div class="user-review-field"><span>Registered</span><strong>{{ user.created_at ? new Date(user.created_at).toLocaleString(intlLocale) : '—' }}</strong></div>
        </div>

        <div class="user-review-divider" />
        <div class="user-review-control">
          <label for="review-user-role">User role</label>
          <select id="review-user-role" v-model="role">
            <option value="normal">Normal</option>
            <option value="moderator">Moderator</option>
            <option value="admin">Admin</option>
          </select>
          <small>Choose the permissions this account will receive.</small>
        </div>

        <div class="user-review-control">
          <label for="review-user-active">Account active</label>
          <select id="review-user-active" v-model="isActive">
            <option :value="true">Yes — allow sign in and application access</option>
            <option :value="false">No — block sign in and all application access</option>
          </select>
        </div>

        <div v-if="showSuperadmin" class="user-review-superadmin">
          <div class="user-review-control">
            <label for="review-user-superadmin">Superadmin</label>
            <select id="review-user-superadmin" v-model="isSuperadmin">
              <option :value="true">Yes</option>
              <option :value="false">No</option>
            </select>
            <small><ShieldCheck :size="13" /> A superadmin can delegate all actions in the dashboard, approve users, review product creation requests, and manage administrative workflows.</small>
          </div>
        </div>

        <p v-if="error" class="user-review-error" role="alert">{{ error }}</p>
        <p v-if="success" class="user-review-success" role="status"><Check :size="15" /> {{ success }}</p>
      </div>
      <p v-else-if="error" class="user-review-error user-review-load-error" role="alert">{{ error }}</p>

      <footer class="user-review-footer">
        <button type="button" class="user-review-cancel" @click="emit('close')">Close</button>
        <button v-if="user" type="button" class="user-review-save" :disabled="saving || loading" @click="save"><LoaderCircle v-if="saving" class="user-review-spin" :size="15" /><Check v-else :size="15" /> Save user access</button>
      </footer>
    </section>
  </div>
</template>

<style scoped>
.user-review-backdrop{position:fixed;inset:0;z-index:1600;display:grid;place-items:center;padding:18px;background:rgba(10,18,32,.6);backdrop-filter:blur(5px)}.user-review-modal{width:min(570px,100%);max-height:92vh;display:flex;flex-direction:column;overflow:hidden;border:1px solid var(--line);border-radius:18px;background:var(--panel);color:var(--text);box-shadow:0 26px 85px #07132755}.user-review-header{display:flex;align-items:center;justify-content:space-between;gap:14px;padding:18px 20px;border-bottom:1px solid var(--line)}.user-review-title{display:flex;align-items:center;gap:12px}.user-review-icon{width:40px;height:40px;display:grid;place-items:center;border-radius:12px;background:var(--accent-soft);color:var(--accent-text)}.user-review-title h2{margin:0;font-size:18px;font-weight:800}.user-review-title p{margin:4px 0 0;color:var(--muted);font-size:14px}.user-review-close{width:32px;height:32px;display:grid;place-items:center;border:0;border-radius:9px;background:transparent;color:var(--muted);cursor:pointer}.user-review-close:hover{background:var(--panel-2)}.user-review-body{overflow:auto;padding:20px;display:grid;gap:17px}.user-review-identity{display:grid;gap:12px}.user-review-field{display:grid;gap:5px}.user-review-field span{display:flex;align-items:center;gap:7px;color:var(--muted);font-size:13px}.user-review-field strong{font-size:15px;color:var(--text);overflow-wrap:anywhere}.user-review-divider{height:1px;background:var(--panel-3)}.user-review-control{display:grid;gap:7px}.user-review-control label{font-size:14px;font-weight:800;color:var(--muted)}.user-review-control select{width:100%;min-height:42px;padding:0 11px;border:1px solid var(--line);border-radius:9px;background:var(--panel);color:var(--text);font:inherit;font-size:15px;outline:0}.user-review-control select:focus{border-color:var(--accent);box-shadow:0 0 0 3px color-mix(in srgb, color-mix(in srgb, var(--accent) 100%, transparent) 11%, transparent)}.user-review-control small{display:flex;align-items:flex-start;gap:6px;color:var(--muted);font-size:13px;line-height:1.55}.user-review-control small svg{flex:none;color:var(--accent-text)}.user-review-superadmin{padding:13px;border:1px solid var(--accent-border);border-radius:11px;background:var(--panel)}.user-review-state{min-height:180px;display:flex;align-items:center;justify-content:center;gap:9px;color:var(--muted);font-size:15px}.user-review-spin{animation:user-review-spin .9s linear infinite}@keyframes user-review-spin{to{transform:rotate(360deg)}}.user-review-error,.user-review-success{margin:0;padding:10px 12px;border-radius:9px;font-size:14px;line-height:1.5}.user-review-error{border:1px solid color-mix(in srgb, var(--danger) 30%, var(--panel));background:var(--panel-2);color:var(--danger)}.user-review-success{display:flex;align-items:center;gap:7px;background:var(--panel-3);color:var(--success)}.user-review-load-error{margin:20px}.user-review-footer{display:flex;justify-content:flex-end;gap:9px;padding:14px 20px;border-top:1px solid var(--line);background:var(--panel)}.user-review-footer button{min-height:38px;padding:0 13px;display:inline-flex;align-items:center;justify-content:center;gap:7px;border-radius:9px;font-size:14px;font-weight:750;cursor:pointer}.user-review-cancel{border:1px solid var(--line);background:var(--panel);color:var(--muted)}.user-review-save{border:1px solid var(--accent);background:color-mix(in srgb, var(--accent) 55%, var(--panel));color:var(--accent-contrast)}.user-review-save:disabled{opacity:.55;cursor:wait}@media(max-width:520px){.user-review-backdrop{padding:9px}.user-review-header,.user-review-body,.user-review-footer{padding:14px}}
</style>
