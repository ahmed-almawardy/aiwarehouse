<script setup lang="ts">
/**
 * Add store (in the import dialog): one or more store pages (Amazon seller results, Noon stores or categories), the
 * dealer they are imported for (an existing one, or a new one created by the import) and Auto-confirm. Starting opens
 * the import's preview page, where its products appear as they are read.
 */
import { computed, nextTick, onMounted, ref } from 'vue'
import { LoaderCircle, Plus, Store, TriangleAlert, X } from '@lucide/vue'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useAdminApi, type AdminMerchant } from '~/composables/useAdminApi'
import { importPreviewPath, useStoreImportApi, type Dealer } from '~/composables/useStoreImportApi'
import { ApiError } from '~/utils/apiError'
import { storeLinkKind } from '~/utils/storeImport'

/** ``dealer``: filled in (Add store on a dealer's page). */
const props = defineProps<{ dealer?: string }>()
const emit = defineEmits<{ cancel: []; started: [path: string] }>()
const { t } = useAppPreferences()
const api = useStoreImportApi()
const adminApi = useAdminApi()

const MAX_LINKS = 10
const links = ref<string[]>([''])
const dealer = ref(props.dealer ?? '')
const autoConfirm = ref(false)
const dealers = ref<Dealer[]>([])
/** Every merchant: a name that is another kind of merchant becomes this import's dealer (it is not created twice). */
const merchants = ref<AdminMerchant[]>([])
const starting = ref(false)
const error = ref('')
const tried = ref(false)
const inputs = ref<HTMLInputElement[]>([])

const kinds = computed(() => links.value.map(link => (link.trim() ? storeLinkKind(link) : null)))
const filled = computed(() => links.value.map(link => link.trim()).filter(Boolean))
/** A link that is not a store page (shown once the person tried to start, or as soon as it is clearly wrong). */
const linkWrong = (index: number) => Boolean(links.value[index]!.trim()) && !kinds.value[index] && (tried.value || links.value[index]!.trim().length > 24)
const typed = computed(() => dealer.value.trim().toLowerCase())
const existingDealer = computed(() => dealers.value.find(item => item.name.trim().toLowerCase() === typed.value) ?? null)
const otherMerchant = computed(() => (existingDealer.value ? null : merchants.value.find(item => item.name.trim().toLowerCase() === typed.value) ?? null))
const ready = computed(() => filled.value.length > 0 && filled.value.every(link => storeLinkKind(link)) && dealer.value.trim().length > 0)

async function addLink() {
  if (links.value.length >= MAX_LINKS) return
  links.value = [...links.value, '']
  await nextTick()
  inputs.value[links.value.length - 1]?.focus()
}
function removeLink(index: number) {
  links.value = links.value.length > 1 ? links.value.filter((_, at) => at !== index) : ['']
}

async function start() {
  tried.value = true
  error.value = ''
  if (!filled.value.length) { error.value = t('storeImportNoLinks'); inputs.value[0]?.focus(); return }
  const wrong = links.value.findIndex((link, index) => link.trim() && !kinds.value[index])
  if (wrong >= 0) { error.value = t('storeImportWrongLink'); inputs.value[wrong]?.focus(); return }
  if (!dealer.value.trim()) { error.value = t('storeImportNoDealer'); return }
  starting.value = true
  try {
    const created = await api.create(filled.value, dealer.value.trim(), autoConfirm.value)
    emit('started', importPreviewPath(created.id))
  } catch (cause) {
    error.value = cause instanceof ApiError || cause instanceof Error ? cause.message : t('storeImportFailed')
  } finally {
    starting.value = false
  }
}

onMounted(async () => {
  await nextTick()
  inputs.value[0]?.focus()
  try { dealers.value = (await api.dealers()).items.filter(item => item.is_active) } catch { dealers.value = [] }
  try { merchants.value = (await adminApi.getMerchants(true)).items } catch { merchants.value = [] }
})
</script>

<template>
  <form class="si-form" novalidate @submit.prevent="start">
    <p class="si-intro">{{ t('storeImportIntro') }}</p>

    <fieldset class="si-links">
      <legend>{{ t('storeImportLinks') }}</legend>
      <div v-for="(link, index) in links" :key="index" class="si-link">
        <span class="si-store" :class="kinds[index] || ''" aria-hidden="true">{{ kinds[index] === 'amazon' ? 'Amazon' : kinds[index] === 'noon' ? 'Noon' : index + 1 }}</span>
        <input
          ref="inputs" v-model="links[index]" type="url" dir="ltr" inputmode="url" autocomplete="off" spellcheck="false"
          :placeholder="index === 0 ? 'https://www.amazon.eg/s?me=…' : 'https://www.noon.com/egypt-en/p-…/'"
          :aria-label="`${t('storeImportLink')} ${index + 1}`" :aria-invalid="linkWrong(index)" :disabled="starting"
          @input="error = ''"
        >
        <button v-if="links.length > 1 || link" type="button" class="si-remove" :aria-label="`${t('storeImportRemoveLink')} ${index + 1}`" :title="t('storeImportRemoveLink')" :disabled="starting" @click="removeLink(index)"><X :size="15" /></button>
        <small v-if="linkWrong(index)" class="si-link-error">{{ t('storeImportWrongLink') }}</small>
      </div>
      <button v-if="links.length < MAX_LINKS" type="button" class="si-add" :disabled="starting" @click="addLink"><Plus :size="15" />{{ t('storeImportAddLink') }}</button>
      <p class="si-hint">{{ t('storeImportLinksHint') }}</p>
    </fieldset>

    <label class="si-field">
      <span>{{ t('storeImportDealer') }} *</span>
      <input v-model="dealer" list="si-dealers" autocomplete="off" maxlength="160" :placeholder="t('storeImportDealerPlaceholder')" :disabled="starting" @input="error = ''">
      <datalist id="si-dealers"><option v-for="item in dealers" :key="item.id" :value="item.name" /></datalist>
      <small class="si-hint">
        <template v-if="!dealer.trim()">{{ t('storeImportDealerHint') }}</template>
        <template v-else-if="existingDealer">{{ t('storeImportDealerExisting').replace('{count}', String(existingDealer.products)) }}</template>
        <template v-else-if="otherMerchant">{{ t('storeImportDealerOther').replace('{name}', otherMerchant.name) }}</template>
        <template v-else>{{ t('storeImportDealerNew').replace('{name}', dealer.trim()) }}</template>
      </small>
    </label>

    <label class="si-switch">
      <input v-model="autoConfirm" type="checkbox" role="switch" :disabled="starting">
      <span class="si-track" aria-hidden="true"><span /></span>
      <span class="si-switch-text"><strong>{{ t('storeImportAutoConfirm') }}</strong><small>{{ t('storeImportAutoConfirmHint') }}</small></span>
    </label>

    <div v-if="error" class="si-error" role="alert"><TriangleAlert :size="16" aria-hidden="true" /><p>{{ error }}</p></div>

    <footer class="si-actions">
      <button type="button" class="si-cancel" :disabled="starting" @click="emit('cancel')">{{ t('cancel') }}</button>
      <button type="submit" class="si-start" :disabled="starting || !ready">
        <LoaderCircle v-if="starting" :size="15" class="si-spin" /><Store v-else :size="15" />{{ t('storeImportStart') }}
      </button>
    </footer>
  </form>
</template>

<style scoped>
.si-form { display: grid; gap: 14px; padding: 14px 22px 20px; }
.si-intro, .si-hint { margin: 0; color: var(--muted); font-size: 13px; line-height: 1.7; }
.si-hint { font-size: 12.5px; }
.si-links { display: grid; gap: 8px; margin: 0; padding: 0; border: 0; min-width: 0; }
.si-links legend { margin-bottom: 6px; padding: 0; font-size: 13px; font-weight: 700; }
.si-link { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 8px; }
.si-store { display: grid; place-items: center; min-width: 58px; height: 30px; padding: 0 8px; border: 1px solid var(--line); border-radius: 99px; background: var(--panel-2); color: var(--muted); font-size: 12px; font-weight: 750; }
.si-store.amazon, .si-store.noon { border-color: var(--accent-border); background: var(--accent-soft); color: var(--accent-text); }
.si-link input, .si-field input { width: 100%; height: 42px; padding: 0 12px; border: 1px solid var(--line-strong); border-radius: var(--radius-sm); background: var(--panel-2); color: var(--text); font: inherit; font-weight: 500; min-width: 0; }
.si-link input:focus, .si-field input:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 22%, transparent); }
html[data-theme] .si-link input[aria-invalid="true"] { border-color: var(--danger) !important; box-shadow: 0 0 0 3px color-mix(in srgb, var(--danger) 18%, transparent) !important; }
.si-link-error { grid-column: 2 / -1; color: var(--danger); font-size: 12px; font-weight: 700; }
.si-remove { display: grid; place-items: center; width: 34px; height: 34px; border: 1px solid var(--line); border-radius: 99px; background: var(--panel); color: var(--muted); cursor: pointer; }
.si-remove:hover:not(:disabled) { color: var(--danger); border-color: color-mix(in srgb, var(--danger) 40%, var(--line)); }
.si-add { justify-self: start; display: inline-flex; align-items: center; gap: 6px; height: 34px; padding: 0 12px; border: 1px dashed var(--accent-border); border-radius: 99px; background: transparent; color: var(--accent-text); font: inherit; font-size: 13px; font-weight: 700; cursor: pointer; }
.si-field { display: grid; gap: 6px; font-size: 13px; font-weight: 700; }
.si-switch { display: grid; grid-template-columns: auto minmax(0, 1fr); align-items: start; gap: 12px; padding: 12px 14px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); cursor: pointer; }
.si-switch input { position: absolute; opacity: 0; pointer-events: none; }
.si-track { position: relative; width: 40px; height: 22px; margin-top: 2px; border-radius: 99px; background: var(--line-strong); transition: background var(--dur-fast); }
.si-track span { position: absolute; top: 3px; inset-inline-start: 3px; width: 16px; height: 16px; border-radius: 50%; background: var(--panel); box-shadow: 0 1px 3px rgb(0 0 0 / .3); transition: inset-inline-start var(--dur-fast) var(--ease-out); }
.si-switch input:checked + .si-track { background: var(--accent); }
.si-switch input:checked + .si-track span { inset-inline-start: 21px; }
.si-switch input:focus-visible + .si-track { outline: 2px solid var(--accent); outline-offset: 2px; }
.si-switch-text { display: grid; gap: 3px; }
.si-switch-text strong { font-size: 13.5px; }
.si-switch-text small { color: var(--muted); font-size: 12.5px; line-height: 1.6; }
.si-error { display: flex; align-items: flex-start; gap: 8px; padding: 10px 12px; border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent); border-radius: var(--radius-sm); background: var(--danger-soft); color: var(--danger); font-size: 13px; font-weight: 700; }
.si-error svg { flex: none; margin-top: 2px; }
.si-error p { margin: 0; line-height: 1.55; }
.si-actions { display: flex; justify-content: flex-end; gap: 10px; }
.si-actions button { display: inline-flex; align-items: center; gap: 7px; height: 40px; padding: 0 16px; border-radius: var(--radius-sm); font: inherit; font-weight: 750; cursor: pointer; }
.si-cancel { border: 1px solid var(--line-strong); background: var(--panel-2); color: var(--text); }
.si-start { border: 1px solid var(--accent); background: var(--accent); color: var(--accent-contrast); }
.si-start:disabled { opacity: .55; cursor: not-allowed; }
.si-spin { animation: si-spin 1s linear infinite; }
@keyframes si-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .si-spin, .si-track, .si-track span { animation: none; transition: none; } }
</style>
