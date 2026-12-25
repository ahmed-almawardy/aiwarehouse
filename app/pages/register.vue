<script setup lang="ts">
import { ref, watch } from 'vue'
import { Languages, LockKeyhole, Mail, Phone, ShieldCheck } from '@lucide/vue'
import { useAppPreferences } from '../composables/useAppPreferences'
import { useEarlyTyping } from '../composables/useEarlyTyping'
import { EGYPT_CODE, egyptianMobile, isEgyptianMobile } from '../utils/egyptianMobile'
import { friendlyError } from '../utils/friendlyError'

useSeoMeta({ title: 'Create account — AI Warehouse', description: 'Register for a AI Warehouse workspace account.' })
const config = useRuntimeConfig()
const apiBase = String(config.public.apiBase ?? '').replace(/\/$/, '')
const phone = ref('') // without the +2, which is fixed beside the field
watch(phone, text => { phone.value = egyptianMobile(text) })
const email = ref('')
const password = ref('')
const confirmPassword = ref('')
useEarlyTyping({ phone, email, password, 'confirm-password': confirmPassword })
const busy = ref(false)
const error = ref('')
const submitted = ref(false)
const { t, locale, setLocale } = useAppPreferences()

async function submit() {
  if (busy.value) return
  error.value = ''
  if (!isEgyptianMobile(phone.value)) {
    error.value = t('phoneInvalid')
    return
  }
  if (password.value !== confirmPassword.value) {
    error.value = t('passwordsDiffer')
    return
  }
  busy.value = true
  try {
    await $fetch(`${apiBase}/api/v1/auth/register`, {
      method: 'POST',
      credentials: 'include',
      body: { phone: EGYPT_CODE + phone.value, email: email.value.trim(), password: password.value },
    })
    submitted.value = true
  } catch (cause: unknown) {
    const value = cause as { statusCode?: number; data?: { detail?: unknown } }
    error.value = value.statusCode ? friendlyError(value.statusCode, String(value.data?.detail ?? '')) : friendlyError(undefined, String(cause))
    if (error.value === t('err_checkInput')) error.value = t('registerFailed')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="register-page">
    <section class="register-panel">
      <div class="auth-top">
        <span class="auth-brand"><BrandMark large /><strong><span>AI</span> Warehouse</strong></span>
        <button type="button" class="language-switch" :lang="locale === 'ar' ? 'en' : 'ar'" @click="setLocale(locale === 'ar' ? 'en' : 'ar')"><Languages :size="16" />{{ locale === 'ar' ? 'English' : 'العربية' }}</button>
      </div>
      <h1>{{ t('registerTitle') }}</h1>
      <p class="intro">{{ t('registerIntro') }}</p>
      <section v-if="submitted" class="pending-approval" role="status">
        <ShieldCheck :size="28" />
        <h2>{{ t('registerSubmittedTitle') }}</h2>
        <p>{{ t('registerSubmittedText') }}</p>
        <NuxtLink to="/login">{{ t('goToSignIn') }}</NuxtLink>
      </section>
      <form v-else class="register-form" @submit.prevent="submit">
        <label for="phone">{{ t('phoneLabel') }}</label>
        <div class="field"><Phone :size="18" />
          <!-- The country is not part of the input: nobody can edit or delete it. -->
          <div class="phone" dir="ltr">
            <span id="phone-code" class="phone-code" :title="t('phoneCountry')"><EgyptFlag :aria-label="t('phoneCountry')" />{{ EGYPT_CODE }}</span>
            <input id="phone" v-model="phone" type="tel" autocomplete="tel-national" inputmode="numeric" placeholder="01X XXXX XXXX" aria-describedby="phone-code" :title="t('phoneInvalid')" required />
          </div>
        </div>
        <label for="email">{{ t('emailLabel') }}</label>
        <div class="field"><Mail :size="18" /><input id="email" v-model="email" type="email" dir="ltr" autocomplete="email" placeholder="you@company.com" required /></div>
        <label for="password">{{ t('passwordLabel') }}</label>
        <div class="field"><LockKeyhole :size="18" /><input id="password" v-model="password" type="password" dir="ltr" autocomplete="new-password" minlength="10" maxlength="128" :placeholder="t('passwordMin')" required /></div>
        <label for="confirm-password">{{ t('confirmPasswordLabel') }}</label>
        <div class="field"><LockKeyhole :size="18" /><input id="confirm-password" v-model="confirmPassword" type="password" dir="ltr" autocomplete="new-password" minlength="10" maxlength="128" :placeholder="t('passwordAgain')" required /></div>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <button type="submit" :disabled="busy || !phone || !email.trim() || password.length < 10 || !confirmPassword">
          {{ busy ? t('creatingAccount') : t('createAccount') }}
        </button>
      </form>
      <p class="login-prompt">{{ t('alreadyRegistered') }} <NuxtLink to="/login">{{ t('signInLink') }}</NuxtLink></p>
      <div class="security-note"><ShieldCheck :size="17" /><span>{{ t('registerNote') }}</span></div>
    </section>
  </main>
</template>

<style scoped>
.auth-top{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:12px}.language-switch{display:inline-flex;align-items:center;gap:6px;height:36px;padding:0 12px;border:1px solid var(--line);border-radius:99px;background:var(--panel-2);color:var(--text);font:inherit;font-size:14px;font-weight:700;cursor:pointer}.language-switch:hover{border-color:var(--accent)}
.register-page{min-height:100vh;display:grid;place-items:center;padding:32px;background:radial-gradient(ellipse at 18% 8%,color-mix(in srgb,var(--accent) 9%,transparent),transparent 42%),var(--bg);color:var(--text)}
.register-panel{width:min(100%,480px);padding:42px;border:1px solid var(--line);border-radius:20px;background:var(--panel);box-shadow:var(--shadow)}
.auth-brand{display:flex;align-items:center;gap:12px;min-width:0}.auth-brand strong{font-size:20px;letter-spacing:-.03em;white-space:nowrap}.auth-brand strong span{color:var(--accent-text)}
h1{margin:28px 0 0;font-size:35px;letter-spacing:-.04em}.intro{margin:10px 0 24px;color:var(--muted);line-height:1.6}
.register-form{display:grid;gap:9px}.register-form label{font-size:15.5px;font-weight:700;margin-top:5px}.field{display:flex;align-items:center;gap:11px;padding:0 14px;border:1px solid var(--line-strong);border-radius:12px;color:var(--muted);background:var(--input-bg)}.field input{width:100%;height:46px;border:0;outline:0;background:transparent;color:var(--text);font:inherit}.field:focus-within{border-color:var(--accent);box-shadow:0 0 0 4px color-mix(in srgb,var(--accent) 18%,transparent)}html[data-theme] .field input:focus{outline:none!important;box-shadow:none!important}.phone{display:flex;align-items:center;gap:10px;flex:1;min-width:0}.phone-code{display:inline-flex;align-items:center;gap:7px;flex:none;padding-inline-end:10px;border-inline-end:1px solid var(--line-strong);color:var(--text);font-weight:700;user-select:none}.phone-code svg{flex:none;border-radius:2px;box-shadow:0 0 0 1px var(--line-strong)}.register-form button{height:50px;margin-top:12px;border:0;border-radius:11px;background:var(--accent);color:var(--accent-contrast);font-weight:800;cursor:pointer}.register-form button:disabled{opacity:.55;cursor:not-allowed}.error{color:var(--danger);font-size:15.5px;line-height:1.5}.login-prompt{margin:18px 0 0;text-align:center;color:var(--muted);font-size:15.5px}.login-prompt a{color:var(--accent);font-weight:750;text-decoration:none}.login-prompt a:hover{text-decoration:underline}.pending-approval{display:grid;justify-items:center;gap:12px;padding:24px 18px;border:1px solid var(--line);border-radius:14px;background:var(--input-bg);text-align:center;color:var(--muted)}.pending-approval svg{color:var(--accent)}.pending-approval h2{margin:0;color:var(--text);font-size:21px}.pending-approval p{margin:0;line-height:1.65;font-size:15.5px}.pending-approval a{color:var(--accent);font-weight:750;text-decoration:none}.security-note{display:flex;gap:9px;align-items:center;margin-top:24px;padding-top:17px;border-top:1px solid var(--line);color:var(--muted);font-size:15px;line-height:1.55}.security-note svg{flex:none;color:var(--accent)}
@media(max-width:520px){.register-page{padding:18px}.register-panel{padding:30px 22px}}
</style>
