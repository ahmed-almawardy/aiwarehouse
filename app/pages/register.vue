<script setup lang="ts">
import { ref } from 'vue'
import { LockKeyhole, Mail, Phone, ShieldCheck, Sparkles } from '@lucide/vue'

useSeoMeta({ title: 'Create account — AI Warehouse', description: 'Register for a AI Warehouse workspace account.' })
const config = useRuntimeConfig()
const apiBase = String(config.public.apiBase ?? '').replace(/\/$/, '')
const phone = ref('')
const email = ref('')
const password = ref('')
const confirmPassword = ref('')
const busy = ref(false)
const error = ref('')
const submitted = ref(false)

async function submit() {
  if (busy.value) return
  error.value = ''
  if (password.value !== confirmPassword.value) {
    error.value = 'Passwords do not match.'
    return
  }
  busy.value = true
  try {
    await $fetch(`${apiBase}/api/v1/auth/register`, {
      method: 'POST',
      credentials: 'include',
      body: { phone: phone.value.trim(), email: email.value.trim(), password: password.value },
    })
    submitted.value = true
  } catch (cause: unknown) {
    const value = cause as { data?: { detail?: string }; message?: string }
    error.value = value.data?.detail || value.message || 'Unable to create your account. Please check your details and try again.'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="register-page">
    <section class="register-panel">
      <div class="brand-mark"><Sparkles :size="24" /></div>
      <p class="eyebrow">AIWAREHOUSE WORKSPACE</p>
      <h1>Create your account</h1>
      <p class="intro">Register to access your product intelligence workspace.</p>
      <section v-if="submitted" class="pending-approval" role="status">
        <ShieldCheck :size="28" />
        <h2>Registration submitted</h2>
        <p>Your account is inactive while an administrator reviews your registration. You will be able to sign in after it is approved and activated.</p>
        <NuxtLink to="/login">Go to sign in</NuxtLink>
      </section>
      <form v-else class="register-form" @submit.prevent="submit">
        <label for="phone">Phone number</label>
        <div class="field"><Phone :size="18" /><input id="phone" v-model="phone" type="tel" dir="ltr" autocomplete="tel" inputmode="tel" placeholder="+20 1XX XXX XXXX" minlength="7" maxlength="32" required /></div>
        <label for="email">Email address</label>
        <div class="field"><Mail :size="18" /><input id="email" v-model="email" type="email" dir="ltr" autocomplete="email" placeholder="you@company.com" required /></div>
        <label for="password">Password</label>
        <div class="field"><LockKeyhole :size="18" /><input id="password" v-model="password" type="password" dir="ltr" autocomplete="new-password" minlength="10" maxlength="128" placeholder="At least 10 characters" required /></div>
        <label for="confirm-password">Confirm password</label>
        <div class="field"><LockKeyhole :size="18" /><input id="confirm-password" v-model="confirmPassword" type="password" dir="ltr" autocomplete="new-password" minlength="10" maxlength="128" placeholder="Re-enter your password" required /></div>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <button type="submit" :disabled="busy || !phone.trim() || !email.trim() || password.length < 10 || !confirmPassword">
          {{ busy ? 'Creating account…' : 'Create account' }}
        </button>
      </form>
      <p class="login-prompt">Already registered? <NuxtLink to="/login">Sign in</NuxtLink></p>
      <div class="security-note"><ShieldCheck :size="17" /><span>New accounts remain inactive until an Admin superadmin reviews and activates them.</span></div>
    </section>
  </main>
</template>

<style scoped>
.register-page{min-height:100vh;display:grid;place-items:center;padding:32px;background:radial-gradient(ellipse at 18% 8%,color-mix(in srgb,var(--accent) 9%,transparent),transparent 42%),var(--bg);color:var(--text)}
.register-panel{width:min(100%,480px);padding:42px;border:1px solid var(--line);border-radius:20px;background:var(--panel);box-shadow:var(--shadow)}
.brand-mark{width:48px;height:48px;display:grid;place-items:center;border-radius:14px;background:var(--accent-soft);color:var(--accent)}
.eyebrow{margin:22px 0 8px;font-size:14px;letter-spacing:.18em;font-weight:800;color:var(--muted)}
h1{margin:0;font-size:35px;letter-spacing:-.04em}.intro{margin:10px 0 24px;color:var(--muted);line-height:1.6}
.register-form{display:grid;gap:9px}.register-form label{font-size:15.5px;font-weight:700;margin-top:5px}.field{display:flex;align-items:center;gap:11px;padding:0 14px;border:1px solid var(--line-strong);border-radius:12px;color:var(--muted);background:var(--input-bg)}.field input{width:100%;height:46px;border:0;outline:0;background:transparent;color:var(--text);font:inherit}.register-form button{height:50px;margin-top:12px;border:0;border-radius:11px;background:var(--accent);color:var(--accent-contrast);font-weight:800;cursor:pointer}.register-form button:disabled{opacity:.55;cursor:not-allowed}.error{color:var(--danger);font-size:15.5px;line-height:1.5}.login-prompt{margin:18px 0 0;text-align:center;color:var(--muted);font-size:15.5px}.login-prompt a{color:var(--accent);font-weight:750;text-decoration:none}.login-prompt a:hover{text-decoration:underline}.pending-approval{display:grid;justify-items:center;gap:12px;padding:24px 18px;border:1px solid var(--line);border-radius:14px;background:var(--input-bg);text-align:center;color:var(--muted)}.pending-approval svg{color:var(--accent)}.pending-approval h2{margin:0;color:var(--text);font-size:21px}.pending-approval p{margin:0;line-height:1.65;font-size:15.5px}.pending-approval a{color:var(--accent);font-weight:750;text-decoration:none}.security-note{display:flex;gap:9px;align-items:center;margin-top:24px;padding-top:17px;border-top:1px solid var(--line);color:var(--muted);font-size:15px;line-height:1.55}.security-note svg{flex:none;color:var(--accent)}
@media(max-width:520px){.register-page{padding:18px}.register-panel{padding:30px 22px}}
</style>
