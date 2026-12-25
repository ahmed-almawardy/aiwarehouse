<script setup lang="ts">
import { useId, watch } from 'vue'
import { useAppPreferences } from '../composables/useAppPreferences'
import { EGYPT_CODE, egyptianMobile } from '../utils/egyptianMobile'

/**
 * An Egyptian mobile number (sign-up and the Users page). The flag and +2 stand beside the input, not in it: nobody can edit
 * or delete them. The model is the 11 digits; whoever sends it puts EGYPT_CODE before them. The box around it is the page's own.
 */
defineOptions({ inheritAttrs: false })
const digits = defineModel<string>({ required: true })
const { t } = useAppPreferences()
const code = useId()
watch(digits, text => { digits.value = egyptianMobile(text) })
</script>

<template>
  <span class="phone" dir="ltr">
    <span :id="code" class="phone-code" :title="t('phoneCountry')"><EgyptFlag :aria-label="t('phoneCountry')" />{{ EGYPT_CODE }}</span>
    <input v-model="digits" v-bind="$attrs" type="tel" inputmode="numeric" placeholder="01X XXXX XXXX" :aria-describedby="[code, $attrs['aria-describedby']].filter(Boolean).join(' ')" :title="t('phoneInvalid')">
  </span>
</template>

<style scoped>
.phone { display: flex; align-items: center; gap: 10px; flex: 1; min-width: 0; }
.phone-code { display: inline-flex; align-items: center; gap: 7px; flex: none; padding-inline-end: 10px; border-inline-end: 1px solid var(--line-strong); color: var(--text); font-weight: 700; user-select: none; }
.phone-code svg { flex: none; border-radius: 2px; box-shadow: 0 0 0 1px var(--line-strong); }
/* The page's box has the border and the focus ring. */
html[data-theme] .phone input { width: 100%; min-width: 0; height: 38px; padding: 0; border: 0 !important; outline: none !important; background: transparent !important; box-shadow: none !important; font: inherit; }
</style>
