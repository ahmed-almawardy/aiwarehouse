<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Languages, LockKeyhole, Mail, ShieldCheck, Sparkles } from '@lucide/vue'
import { useAppPreferences } from '../composables/useAppPreferences'
import { useCurrentUser } from '../composables/useCurrentUser'
import { friendlyError } from '../utils/friendlyError'

useSeoMeta({ title: 'Sign in — AI Warehouse', description: 'Sign in to your AI Warehouse workspace.' })
const config = useRuntimeConfig()
const apiBase = String(config.public.apiBase ?? '').replace(/\/$/, '')
const route = useRoute()
const currentUser = useCurrentUser()
const { t, locale, setLocale } = useAppPreferences()
const email = ref('')
const password = ref('')
const busy = ref(false)
const error = ref('')
const logoutRetryPending = ref(false)

onMounted(async () => {
  if (route.query.logout_pending !== '1') return
  logoutRetryPending.value = true
  try {
    await $fetch(`${apiBase}/api/v1/auth/logout`, { method: 'POST', credentials: 'include' })
    await navigateTo('/login', { replace: true })
  } catch {
    error.value = t('logoutUnconfirmed')
  } finally {
    logoutRetryPending.value = false
  }
})

async function submit() {
  if (busy.value || logoutRetryPending.value || route.query.logout_pending === '1') return
  busy.value = true
  error.value = ''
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
    const value = cause as { statusCode?: number; data?: { detail?: unknown } }
    error.value = value.statusCode ? friendlyError(value.statusCode, String(value.data?.detail ?? '')) : friendlyError(undefined, String(cause))
    if (error.value === t('err_checkInput')) error.value = t('loginFailed')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="login-page">
    <section class="login-panel">
      <div class="auth-top">
        <div class="brand-mark"><Sparkles :size="24" /></div>
        <button type="button" class="language-switch" :lang="locale === 'ar' ? 'en' : 'ar'" @click="setLocale(locale === 'ar' ? 'en' : 'ar')"><Languages :size="16" />{{ locale === 'ar' ? 'English' : 'العربية' }}</button>
      </div>
      <p class="eyebrow">{{ t('authEyebrow') }}</p>
      <h1>{{ t('loginTitle') }}</h1>
      <p class="intro">{{ t('loginIntro') }}</p>
      <form class="login-form" @submit.prevent="submit">
        <label for="email">{{ t('emailLabel') }}</label>
        <div class="field"><Mail :size="18" /><input id="email" v-model="email" type="email" dir="ltr" autocomplete="username" placeholder="you@company.com" required /></div>
        <label for="password">{{ t('passwordLabel') }}</label>
        <div class="field"><LockKeyhole :size="18" /><input id="password" v-model="password" type="password" dir="ltr" autocomplete="current-password" :placeholder="t('passwordPlaceholder')" required /></div>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <button type="submit" :disabled="busy || logoutRetryPending || route.query.logout_pending === '1' || !email.trim() || !password">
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
.login-panel>.brand-mark{width:48px;height:48px;display:grid;place-items:center;border-radius:14px;background:var(--accent-soft);color:var(--accent)}
.eyebrow{margin:24px 0 8px;font-size:12.5px;letter-spacing:.18em;font-weight:800;color:var(--muted)}
h1{margin:0;font-size:32px;letter-spacing:-.04em}.intro{margin:10px 0 30px;color:var(--muted);line-height:1.6}
.login-form{display:grid;gap:10px}.login-form label{font-size:14px;font-weight:650;margin-top:8px}.field{display:flex;align-items:center;gap:11px;padding:0 14px;border:1px solid var(--line-strong);border-radius:12px;color:var(--muted);background:var(--input-bg)}.field input{width:100%;height:48px;border:0;outline:0;background:transparent;color:inherit;font:inherit}.login-form button{height:50px;margin-top:12px;border:0;border-radius:11px;background:var(--accent);color:var(--accent-contrast);font-weight:800;cursor:pointer}.login-form button:disabled{opacity:.55;cursor:not-allowed}.error{color:var(--danger);font-size:14px}.register-prompt{margin:18px 0 0;text-align:center;color:var(--muted);font-size:14px}.register-prompt a{color:var(--accent);font-weight:750;text-decoration:none}.register-prompt a:hover{text-decoration:underline}.security-note{display:flex;gap:9px;align-items:center;margin-top:26px;padding-top:18px;border-top:1px solid var(--line);color:var(--muted);font-size:13px;line-height:1.5}.security-note svg{flex:none;color:var(--accent)}
@media(max-width:520px){.login-page{padding:18px}.login-panel{padding:30px 22px}}
</style>
