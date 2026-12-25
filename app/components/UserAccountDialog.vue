<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { Check, Pencil, UserPlus, X } from '@lucide/vue'
import { useAdminApi, type UserAccountInput } from '../composables/useAdminApi'
import { useAppPreferences } from '../composables/useAppPreferences'
import { useFieldErrors } from '../composables/useFieldErrors'
import type { AdminUser } from '../types/catalog'
import { confirmationProblem, emailProblem, passwordProblem } from '../utils/accountRules'
import { EGYPT_CODE, egyptianMobile, isEgyptianMobile } from '../utils/egyptianMobile'

const props = defineProps<{
  mode: 'create' | 'edit'
  account: AdminUser | null
  developer: boolean
  stale: boolean
}>()
const emit = defineEmits<{ close: []; saved: [user: AdminUser] }>()
const api = useAdminApi()
const { t } = useAppPreferences()
const dialog = ref<HTMLDialogElement>()
const saving = ref(false)
const creating = props.mode === 'create'
const title = computed(() => t(creating ? 'addUser' : 'editUser'))
const original = props.account
// The saved number without its +2. One that is not an Egyptian mobile (an older account) is not shown in the field, only
// named under it, and stays as it is unless a new number is written.
const savedMobile = isEgyptianMobile(egyptianMobile(original?.phone ?? '')) ? egyptianMobile(original!.phone!) : ''
const keptPhone = savedMobile ? '' : original?.phone ?? ''
// Keep credentials in this dialog only. No drafts or browser storage.
const form = reactive<UserAccountInput>({
  email: original?.email ?? '', phone: savedMobile, password: '',
  role: original?.role ?? 'normal', is_active: original?.is_active ?? true,
  is_superadmin: original?.is_superadmin ?? false,
})
const confirmPassword = ref('')
// Editing: an empty password keeps the saved one, and an empty number the one named under the field.
const errors = useFieldErrors(() => ({
  email: [form.email, t(emailProblem(form.email))],
  phone: [form.phone, t(form.phone ? (isEgyptianMobile(form.phone) ? '' : 'phoneInvalid') : creating || savedMobile ? 'invRequired' : '')],
  password: [form.password, t(creating || form.password ? passwordProblem(form.password ?? '') : '')],
  confirmation: [confirmPassword.value, t(creating || form.password || confirmPassword.value ? confirmationProblem(confirmPassword.value, form.password ?? '') : '')],
}))
watch(() => form.role, role => { if (role !== 'admin') form.is_superadmin = false })
onMounted(() => dialog.value?.showModal())
onBeforeUnmount(() => dialog.value?.close())

const changes = computed(() => {
  const patch: Partial<UserAccountInput> = {}
  if (form.email !== original?.email) patch.email = form.email
  if (form.phone !== savedMobile) patch.phone = EGYPT_CODE + form.phone
  if (form.role !== original?.role) patch.role = form.role
  if (form.is_active !== original?.is_active) patch.is_active = form.is_active
  if (form.is_superadmin !== original?.is_superadmin) patch.is_superadmin = form.is_superadmin
  if (form.password) patch.password = form.password
  return patch
})
const disabled = computed(() => saving.value || props.stale || (props.mode === 'edit' && !Object.keys(changes.value).length))

async function submit() {
  if (disabled.value || !errors.check()) return
  saving.value = true
  try {
    if (creating) emit('saved', await api.createUser({ ...form, phone: EGYPT_CODE + form.phone }))
    else if (original) emit('saved', await api.editUser(original.id, changes.value))
  } catch (cause) {
    errors.refuse(cause, t('err_unknown'))
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <dialog ref="dialog" class="account-dialog" aria-modal="true" aria-labelledby="account-title"
    @click.self="!saving && emit('close')" @cancel.prevent="!saving && emit('close')">
    <form novalidate @submit.prevent="submit" @focusout="errors.leave">
      <header>
        <span class="badge">
          <component :is="creating ? UserPlus : Pencil" :size="19" />
        </span>
        <h2 id="account-title">{{ title }}</h2>
        <button type="button" :aria-label="t('close')" :disabled="saving" @click="emit('close')"><X :size="18" /></button>
      </header>
      <fieldset :disabled="saving">
        <div class="item"><label>{{ t('emailLabel') }}
          <input v-model.trim="form.email" v-bind="errors.field('email')" name="email" type="email" dir="ltr" maxlength="320" autocomplete="off" required autofocus />
        </label><FieldError :errors="errors" name="email" /></div>
        <div class="item"><label>{{ t('phoneLabel') }}
          <span class="phone-box" data-field-box><EgyptPhoneInput v-model="form.phone" v-bind="errors.field('phone')" name="phone" autocomplete="off" :aria-label="t('phoneLabel')" :required="creating || !!savedMobile" /></span>
          <span v-if="keptPhone" class="kept">{{ t('keepPhone') }} <bdi dir="ltr">{{ keptPhone }}</bdi></span>
        </label><FieldError :errors="errors" name="phone" /></div>
        <div class="item"><label>{{ t('passwordLabel') }}
          <input v-model="form.password" v-bind="errors.field('password')" name="password" type="password" dir="auto" autocomplete="new-password" maxlength="128" :placeholder="t('accountPasswordHint')" :required="creating" />
        </label><FieldError :errors="errors" name="password" /></div>
        <div class="item"><label>{{ t('confirmPasswordLabel') }}
          <input v-model="confirmPassword" v-bind="errors.field('confirmation')" name="confirmation" type="password" dir="ltr" autocomplete="new-password" maxlength="128" :required="creating || !!form.password" />
        </label><FieldError :errors="errors" name="confirmation" /></div>
        <small v-if="!creating" class="keep">{{ t('keepPassword') }}</small>
        <label>{{ t('role') }}
          <select v-model="form.role" name="role">
            <option value="normal">{{ t('normal') }}</option>
            <option value="moderator">{{ t('moderator') }}</option>
            <option value="admin">{{ t('admin') }}</option>
            <option v-if="developer" value="dev">{{ t('dev') }}</option>
          </select>
        </label>
        <label>{{ t('accountStatus') }}
          <select v-model="form.is_active" name="status">
            <option :value="true">{{ t('active') }}</option>
            <option :value="false">{{ t('inactive') }}</option>
          </select>
        </label>
        <label v-if="form.role === 'admin'" class="flag">
          <input v-model="form.is_superadmin" type="checkbox" name="superadmin" />{{ t('superadmin') }}
        </label>
      </fieldset>
      <p v-if="errors.rest() || (stale && !saving)" role="alert">{{ stale ? t('accountChanged') : errors.rest() }}</p>
      <footer>
        <button type="button" :disabled="saving" @click="emit('close')">{{ t('cancel') }}</button>
        <button type="submit" class="primary" :disabled="disabled">
          <Check :size="16" />{{ saving ? '…' : creating ? title : t('save') }}
        </button>
      </footer>
    </form>
  </dialog>
</template>

<style scoped>
.account-dialog{width:min(570px,94vw);max-height:92dvh;margin:auto;padding:0;color:var(--text);background:var(--panel);border:1px solid var(--line);border-radius:var(--radius-xl);overflow:auto;font:inherit;font-size:14px}
.account-dialog::backdrop{background:var(--modal-scrim);backdrop-filter:var(--modal-filter)}
header,footer,button,.badge,.flag{display:flex;align-items:center;gap:10px}
header,footer{padding:16px 20px;position:sticky;background:var(--panel)}
header{top:0;border-bottom:1px solid var(--line)}footer{bottom:0;justify-content:flex-end;border-top:1px solid var(--line)}
h2{flex:1;font-weight:750;font-size:18px;margin:0}
.badge,button{height:36px;justify-content:center;border-radius:10px}
.badge{width:36px;background:var(--accent-soft);color:var(--accent-text)}
button{border:1px solid var(--line-strong);padding:0 13px;cursor:pointer;font-weight:650;background:var(--panel)}
header button{padding:0;width:36px;background:none;border:none;color:var(--muted)}
button:disabled{opacity:.5;cursor:default}
fieldset{padding:20px;border:0;min-width:0;display:grid;gap:16px}
fieldset{grid-template-columns:repeat(2,minmax(0,1fr))}
label,.item{display:grid;align-content:start;gap:6px;font-size:13px;font-weight:650;min-width:0}
input:not([type=checkbox]),select{background:var(--input-bg);color:var(--text);width:100%;min-width:0;border:1px solid var(--line-strong);border-radius:9px;height:40px;padding:0 10px}
.phone-box{display:flex;height:40px;padding:0 10px;overflow:hidden;border:1px solid var(--line-strong);border-radius:9px;background:var(--input-bg)}
.phone-box:focus-within{border-color:var(--accent);box-shadow:0 0 0 4px color-mix(in srgb,var(--accent) 18%,transparent)}
.kept{color:var(--muted);font-weight:500}
input::placeholder{direction:inherit;text-align:start}
input[type=checkbox]{accent-color:var(--accent);width:17px;height:17px}
.keep,.flag{grid-column:1/-1}.keep{margin-top:-7px;color:var(--muted);font-size:13px}
p[role=alert]{color:var(--danger);margin:0 20px 16px}
@media(max-width:520px){fieldset{grid-template-columns:minmax(0,1fr);gap:12px}header,footer,fieldset{padding:14px}}
</style>
