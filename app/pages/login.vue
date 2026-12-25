<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Languages, LockKeyhole, Mail, ShieldCheck } from '@lucide/vue'
import { useAppPreferences } from '../composables/useAppPreferences'
import { useCurrentUser } from '../composables/useCurrentUser'
import { useEarlyTyping } from '../composables/useEarlyTyping'
import { useFieldErrors } from '../composables/useFieldErrors'
import { emailProblem } from '../utils/accountRules'
import { fetchError } from '../utils/friendlyError'

useSeoMeta({ title: 'Sign in — AI Warehouse', description: 'Sign in to your AI Warehouse workspace.' })
const config = useRuntimeConfig()
const apiBase = String(config.public.apiBase ?? '').replace(/\/$/, '')
const route = useRoute()
const currentUser = useCurrentUser()
const { t, locale, setLocale } = useAppPreferences()
const email = ref('')
const password = ref('')
useEarlyTyping({ email, password })
const busy = ref(false)
const ready = ref(false) // until the page's scripts run, the browser itself would send the form and empty it
onMounted(() => { ready.value = true })
const errors = useFieldErrors(() => ({
  email: [email.value, t(emailProblem(email.value))],
  password: [password.value, t(password.value ? '' : 'invRequired')],
}))
const logoutRetryPending = ref(false)

onMounted(async () => {
  if (route.query.logout_pending !== '1') return
  logoutRetryPending.value = true
  try {
    await $fetch(`${apiBase}/api/v1/auth/logout`, { method: 'POST', credentials: 'include' })
    await navigateTo('/login', { replace: true })
  } catch {
    errors.fail(t('logoutUnconfirmed'))
  } finally {
    logoutRetryPending.value = false
  }
})

async function submit() {
  if (busy.value || logoutRetryPending.value || route.query.logout_pending === '1') return
  if (!errors.check()) return
  busy.value = true
  try {
    await $fetch(`${apiBase}/api/v1/auth/login`, {
      method: 'POST',
      credentials: 'include',
      body: { email: email.value.trim(), password: password.value },
    })
    const next = typeof route.query.next === 'string' && route.query.next.startsWith('/') && !route.query.next.startsWith('//') ? route.query.next : '/'
    currentUser.clear() // a new session: drafts and permissions follow the account that just signed in
    await navigateTo(next, { replace: true })
  } catch (cause: unknown) {
    const failure = fetchError(cause)
    const refused = failure.message === t('srv_wrongLogin') || failure.status === 422 // which of the two is wrong is not said
    if (refused) errors.fail(failure.status === 422 ? t('loginFailed') : failure.message, 'email', 'password')
    else errors.fail(failure.message)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="login-page">
    <section class="login-panel">
      <div class="auth-top">
        <span class="auth-brand"><BrandMark large /><strong><span>AI</span> Warehouse</strong></span>
        <button type="button" class="language-switch" :lang="locale === 'ar' ? 'en' : 'ar'" @click="setLocale(locale === 'ar' ? 'en' : 'ar')"><Languages :size="16" />{{ locale === 'ar' ? 'English' : 'العربية' }}</button>
      </div>
      <h1>{{ t('loginTitle') }}</h1>
      <p class="intro">{{ t('loginIntro') }}</p>
      <form class="login-form" novalidate @submit.prevent="submit" @focusout="errors.leave">
        <label for="email">{{ t('emailLabel') }}</label>
        <div class="field" data-field-box><Mail :size="18" /><input id="email" v-model="email" v-bind="errors.field('email')" type="email" dir="ltr" autocomplete="username" placeholder="you@company.com" required /></div>
        <FieldError :errors="errors" name="email" />
        <label for="password">{{ t('passwordLabel') }}</label>
        <div class="field" data-field-box><LockKeyhole :size="18" /><input id="password" v-model="password" v-bind="errors.field('password')" type="password" dir="ltr" autocomplete="current-password" :placeholder="t('passwordPlaceholder')" required /></div>
        <FieldError :errors="errors" name="password" />
        <p v-if="errors.rest()" class="error" role="alert">{{ errors.rest() }}</p>
        <button type="submit" :disabled="busy || !ready || logoutRetryPending || route.query.logout_pending === '1'">
          {{ logoutRetryPending ? t('signingOut') : busy ? t('signingIn') : t('signIn') }}
        </button>
      </form>
      <p class="register-prompt">{{ t('noAccount') }} <NuxtLink :to="{ path: '/register', query: route.query.next ? { next: route.query.next } : {} }">{{ t('createAccountLink') }}</NuxtLink></p>
      <div class="security-note"><ShieldCheck :size="17" /><span>{{ t('sessionNote') }}</span></div>
    </section>
  </main>
</template>

<style scoped>
.auth-top{display:flex;align-items:center;justify-content:space-between;gap:12px}.language-switch{display:inline-flex;align-items:center;gap:6px;height:36px;padding:0 12px;border:1px solid var(--line);border-radius:99px;background:var(--panel-2);color:var(--text);font:inherit;font-size:14px;font-weight:700;cursor:pointer}.language-switch:hover{border-color:var(--accent)}
.login-page{min-height:100vh;display:grid;place-items:center;padding:32px;background:radial-gradient(ellipse at 18% 8%,color-mix(in srgb,var(--accent) 9%,transparent),transparent 42%),var(--bg);color:var(--text)}
.login-panel{width:min(100%,460px);padding:44px;border:1px solid var(--line);border-radius:20px;background:var(--panel);box-shadow:var(--shadow)}
.auth-brand{display:flex;align-items:center;gap:12px;min-width:0}.auth-brand strong{font-size:20px;letter-spacing:-.03em;white-space:nowrap}.auth-brand strong span{color:var(--accent-text)}
h1{margin:28px 0 0;font-size:32px;letter-spacing:-.04em}.intro{margin:10px 0 30px;color:var(--muted);line-height:1.6}
.login-form{display:grid;gap:10px}.login-form label{font-size:14px;font-weight:650;margin-top:8px}.field{display:flex;align-items:center;gap:11px;padding:0 14px;border:1px solid var(--line-strong);border-radius:12px;color:var(--muted);background:var(--input-bg)}.field input{width:100%;height:48px;border:0;outline:0;background:transparent;color:inherit;font:inherit}.login-form button{height:50px;margin-top:12px;border:0;border-radius:11px;background:var(--accent);color:var(--accent-contrast);font-weight:800;cursor:pointer}.login-form button:disabled{opacity:.55;cursor:not-allowed}.error{color:var(--danger);font-size:14px}.register-prompt{margin:18px 0 0;text-align:center;color:var(--muted);font-size:14px}.register-prompt a{color:var(--accent);font-weight:750;text-decoration:none}.register-prompt a:hover{text-decoration:underline}.security-note{display:flex;gap:9px;align-items:center;margin-top:26px;padding-top:18px;border-top:1px solid var(--line);color:var(--muted);font-size:13px;line-height:1.5}.security-note svg{flex:none;color:var(--accent)}
@media(max-width:520px){.login-page{padding:18px}.login-panel{padding:30px 22px}}
</style>
