<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { LockKeyhole, Mail, ShieldCheck, Sparkles } from '@lucide/vue'
import { useCurrentUser } from '../composables/useCurrentUser'

useSeoMeta({ title: 'Sign in — AI Warehouse', description: 'Sign in to your AI Warehouse workspace.' })
const config = useRuntimeConfig()
const apiBase = String(config.public.apiBase ?? '').replace(/\/$/, '')
const route = useRoute()
const currentUser = useCurrentUser()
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
    error.value = 'The API could not confirm server-side logout. Check that FastAPI is healthy, then reload this page before signing in.'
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
    const value = cause as { data?: { detail?: string }; message?: string }
    error.value = value.data?.detail || value.message || 'Unable to sign in. Check your credentials and try again.'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="login-page">
    <section class="login-panel">
      <div class="brand-mark"><Sparkles :size="24" /></div>
      <p class="eyebrow">AIWAREHOUSE WORKSPACE</p>
      <h1>Welcome back</h1>
      <p class="intro">Sign in to continue to your product intelligence workspace.</p>
      <form class="login-form" @submit.prevent="submit">
        <label for="email">Email address</label>
        <div class="field"><Mail :size="18" /><input id="email" v-model="email" type="email" dir="ltr" autocomplete="username" placeholder="you@company.com" required /></div>
        <label for="password">Password</label>
        <div class="field"><LockKeyhole :size="18" /><input id="password" v-model="password" type="password" dir="ltr" autocomplete="current-password" placeholder="Enter your password" required /></div>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <button type="submit" :disabled="busy || logoutRetryPending || route.query.logout_pending === '1' || !email.trim() || !password">
          {{ logoutRetryPending ? 'Completing sign out…' : busy ? 'Signing in…' : 'Sign in securely' }}
        </button>
      </form>
      <p class="register-prompt">Don't have an account? <NuxtLink :to="{ path: '/register', query: route.query.next ? { next: route.query.next } : {} }">Create an account</NuxtLink></p>
      <div class="security-note"><ShieldCheck :size="17" /><span>One secure account session shared across your devices · 7-day expiry</span></div>
    </section>
  </main>
</template>

<style scoped>
.login-page{min-height:100vh;display:grid;place-items:center;padding:32px;background:radial-gradient(ellipse at 18% 8%,color-mix(in srgb,var(--accent) 9%,transparent),transparent 42%),var(--bg);color:var(--text)}
.login-panel{width:min(100%,460px);padding:44px;border:1px solid var(--line);border-radius:20px;background:var(--panel);box-shadow:var(--shadow)}
.login-panel>.brand-mark{width:48px;height:48px;display:grid;place-items:center;border-radius:14px;background:var(--accent-soft);color:var(--accent)}
.eyebrow{margin:24px 0 8px;font-size:12.5px;letter-spacing:.18em;font-weight:800;color:var(--muted)}
h1{margin:0;font-size:32px;letter-spacing:-.04em}.intro{margin:10px 0 30px;color:var(--muted);line-height:1.6}
.login-form{display:grid;gap:10px}.login-form label{font-size:14px;font-weight:650;margin-top:8px}.field{display:flex;align-items:center;gap:11px;padding:0 14px;border:1px solid var(--line-strong);border-radius:12px;color:var(--muted);background:var(--input-bg)}.field input{width:100%;height:48px;border:0;outline:0;background:transparent;color:inherit;font:inherit}.login-form button{height:50px;margin-top:12px;border:0;border-radius:11px;background:var(--accent);color:var(--accent-contrast);font-weight:800;cursor:pointer}.login-form button:disabled{opacity:.55;cursor:not-allowed}.error{color:var(--danger);font-size:14px}.register-prompt{margin:18px 0 0;text-align:center;color:var(--muted);font-size:14px}.register-prompt a{color:var(--accent);font-weight:750;text-decoration:none}.register-prompt a:hover{text-decoration:underline}.security-note{display:flex;gap:9px;align-items:center;margin-top:26px;padding-top:18px;border-top:1px solid var(--line);color:var(--muted);font-size:13px;line-height:1.5}.security-note svg{flex:none;color:var(--accent)}
@media(max-width:520px){.login-page{padding:18px}.login-panel{padding:30px 22px}}
</style>
