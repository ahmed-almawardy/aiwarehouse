<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { LoaderCircle, Plus, Store, TriangleAlert, X } from '@lucide/vue'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useAdminApi, type AdminMerchant } from '~/composables/useAdminApi'
import { useFieldErrors } from '~/composables/useFieldErrors'
import { importPreviewPath, useStoreImportApi, type Dealer } from '~/composables/useStoreImportApi'
import { IMPORT_STORES } from '~/utils/productImport'
import { storeLinkKind } from '~/utils/storeImport'

/** ``dealer``: filled in (Add store on a dealer's page). */
const props = defineProps<{ dealer?: string }>()
const emit = defineEmits<{ cancel: []; busy: [value: boolean]; started: [path: string] }>()
const { t } = useAppPreferences()
const api = useStoreImportApi()
const adminApi = useAdminApi()

const MAX_LINKS = 10
let serial = 0
function newLink(dealer = '') {
  return { key: ++serial, url: '', dealer, manual: Boolean(dealer), auto: false }
}
type Row = ReturnType<typeof newLink>
const links = ref([newLink(props.dealer)])
const dealers = ref<Dealer[]>([])
/** Every merchant: a name that is another kind of merchant becomes this import's dealer (it is not created twice). */
const merchants = ref<AdminMerchant[]>([])
const starting = ref(false)
const form = ref<HTMLFormElement>()
const filled = computed(() => links.value.filter(row => row.url.trim()))
const detected = (row: Row) => IMPORT_STORES.find(store => store.id === storeLinkKind(row.url))?.label || ''
function updateLink(row: Row, url: string) {
  row.url = url
  if (!row.manual) row.dealer = detected(row)
}
/** An empty link is left out, except when there is no link at all. */
function problem(row: Row) {
  if (!row.url.trim()) return filled.value.length || row !== links.value[0] ? '' : t('invRequired')
  if (!storeLinkKind(row.url)) return t('storeImportWrongLink')
  return filled.value.some(other => other !== row && other.url.trim() === row.url.trim()) ? t('storeDuplicate') : ''
}
const errors = useFieldErrors(() => Object.fromEntries(links.value.flatMap(row => [
  [`url-${row.key}`, [row.url, problem(row)]], [`dealer-${row.key}`, [row.dealer, row.url.trim() && !row.dealer.trim() ? t('invRequired') : '']],
])))
function dealerHint(row: Row) {
  const name = row.dealer.trim()
  if (!name) return t('storeImportDealerHint')
  const matches = (item: { name: string }) => item.name.toLowerCase() === name.toLowerCase()
  const existing = dealers.value.find(matches)
  if (existing) return t('storeImportDealerExisting').replace('{count}', String(existing.products))
  return t(merchants.value.some(matches) ? 'storeImportDealerOther' : 'storeImportDealerNew').replace('{name}', name)
}
async function addLink() {
  if (links.value.length >= MAX_LINKS) return
  links.value.push(newLink())
  await nextTick()
  form.value?.querySelector<HTMLInputElement>('.si-row:last-of-type input[type=url]')?.focus()
}
function removeLink(index: number) {
  links.value.splice(index, 1)
  if (!links.value.length) links.value.push(newLink())
}
async function start() {
  if (starting.value || !errors.check()) return
  starting.value = true
  emit('busy', true)
  try {
    const result = await api.startBatch(filled.value.map(row => ({
      url: row.url.trim(), dealer: row.manual ? row.dealer.trim() : undefined, auto_confirm: row.auto,
    })))
    emit('started', importPreviewPath(result.ids[0]!))
  } catch (cause) {
    errors.refuse(cause, t('storeImportFailed'))
  } finally {
    starting.value = false
    emit('busy', false)
  }
}

onMounted(async () => {
  await nextTick()
  form.value?.querySelector<HTMLInputElement>('input')?.focus()
  try { dealers.value = (await api.dealers()).items.filter(item => item.is_active) } catch { dealers.value = [] }
  try { merchants.value = (await adminApi.getMerchants(true)).items } catch { merchants.value = [] }
})
</script>

<template>
  <form ref="form" class="si-form" novalidate @submit.prevent="start" @focusout="errors.leave">
    <p class="si-intro">{{ t('storeImportIntro') }}</p>

    <datalist id="si-dealers"><option v-for="item in dealers" :key="item.id" :value="item.name" /></datalist>
    <div class="si-links">
      <section v-for="(row, index) in links" :key="row.key" class="si-row" :aria-labelledby="'link-' + row.key">
        <div class="si-heading">
          <strong :id="'link-' + row.key">{{ t('storeImportLink') }} {{ index + 1 }}</strong>
          <span v-if="detected(row)" class="si-store" :class="storeLinkKind(row.url)">{{ detected(row) }}</span>
          <button v-if="links.length > 1 || row.url" type="button" class="si-remove"
            :aria-label="t('storeImportRemoveLink') + ' ' + (index + 1)" :title="t('storeImportRemoveLink')"
            :disabled="starting" @click="removeLink(index)"><X :size="15" /></button>
        </div>
        <div class="si-link">
          <input :value="row.url" type="url" dir="ltr" inputmode="url" autocomplete="off" spellcheck="false" maxlength="4096"
            :placeholder="index % 2 ? 'https://www.noon.com/egypt-en/p-…/' : 'https://www.amazon.eg/s?me=…'"
            :aria-labelledby="'link-' + row.key" v-bind="errors.field(`url-${row.key}`)" :disabled="starting"
            @input="updateLink(row, ($event.target as HTMLInputElement).value)">
          <FieldError :errors="errors" :name="`url-${row.key}`" />
        </div>
        <div class="si-settings">
          <div class="si-field">
            <div class="si-heading">
              <label :for="'dealer-' + row.key">{{ t('storeImportDealer') }} *</label>
              <button v-if="row.manual && detected(row)" type="button" class="si-reset" :disabled="starting"
                @click="row.manual = false; updateLink(row, row.url)">{{ t('storeUseDetected') }} · {{ detected(row) }}</button>
            </div>
            <input :id="'dealer-' + row.key" v-model="row.dealer" v-bind="errors.field(`dealer-${row.key}`)" list="si-dealers" autocomplete="off" maxlength="160"
              :placeholder="t('storeImportDealerPlaceholder')" :disabled="starting" @input="row.manual = true">
            <FieldError :errors="errors" :name="`dealer-${row.key}`" />
            <small class="si-hint">{{ dealerHint(row) }}</small>
          </div>
          <label class="si-switch">
            <input v-model="row.auto" type="checkbox" role="switch" :disabled="starting">
            <span class="si-track" aria-hidden="true"><span /></span>
            <span class="si-switch-text"><strong>{{ t('storeImportAutoConfirm') }}</strong><small>{{ t('storeImportAutoConfirmHint') }}</small></span>
          </label>
        </div>
      </section>
    </div>
    <button v-if="links.length < MAX_LINKS" type="button" class="si-add" :disabled="starting" @click="addLink"><Plus :size="15" />{{ t('storeImportAddLink') }}</button>
    <p class="si-hint">{{ t('storeImportLinksHint') }}</p>

    <div v-if="errors.rest()" class="si-error" role="alert"><TriangleAlert :size="16" aria-hidden="true" /><p>{{ errors.rest() }}</p></div>

    <footer class="si-actions">
      <button type="button" class="si-cancel" :disabled="starting" @click="emit('cancel')">{{ t('cancel') }}</button>
      <button type="submit" class="si-start" :disabled="starting">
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
.si-row { display:grid; gap:12px; min-width:0; background:var(--panel); padding:16px; border:1px solid var(--line); border-radius:var(--radius-md); }
.si-heading { display:flex; gap:10px; align-items:center; font-size:14px; }
.si-remove, .si-reset { margin-inline-start:auto; }
.si-reset { background:none; border:0; font:inherit; font-size:12px; color:var(--accent-text); cursor:pointer; }
.si-settings { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); align-items:center; gap:20px; }
.si-field { min-width:0; overflow-wrap:anywhere; }
.si-actions { position:sticky; bottom:0; padding-block:14px; border-top:1px solid var(--line); background:var(--panel); z-index:1; }
.si-form { padding-bottom:0; grid-template-columns:minmax(0,1fr); }
@media (max-width:720px) {
  .si-settings { grid-template-columns:minmax(0,1fr); gap:12px; }
  .si-row { padding:12px; }
  .si-form { padding-inline:12px; }
  .si-actions { flex-wrap:wrap; }
}
.si-link { display: grid; grid-template-columns: minmax(0, 1fr); align-items: center; gap: 8px; }
.si-store { display: grid; place-items: center; min-width: 58px; height: 30px; padding: 0 8px; border: 1px solid var(--line); border-radius: 99px; background: var(--panel-2); color: var(--muted); font-size: 12px; font-weight: 750; }
.si-store.amazon, .si-store.noon { border-color: var(--accent-border); background: var(--accent-soft); color: var(--accent-text); }
.si-link input, .si-field input { width: 100%; height: 42px; padding: 0 12px; border: 1px solid var(--line-strong); border-radius: var(--radius-sm); background: var(--panel-2); color: var(--text); font: inherit; font-weight: 500; min-width: 0; }
.si-link input:focus, .si-field input:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 22%, transparent); }
.si-remove { display: grid; place-items: center; width: 34px; height: 34px; border: 1px solid var(--line); border-radius: 99px; background: var(--panel); color: var(--muted); cursor: pointer; }
.si-remove:hover:not(:disabled) { color: var(--danger); border-color: color-mix(in srgb, var(--danger) 40%, var(--line)); }
.si-add { justify-self: start; display: inline-flex; align-items: center; gap: 6px; height: 34px; padding: 0 12px; border: 1px dashed var(--accent-border); border-radius: 99px; background: transparent; color: var(--accent-text); font: inherit; font-size: 13px; font-weight: 700; cursor: pointer; }
.si-field { display: grid; gap: 6px; font-size: 13px; font-weight: 700; }
.si-switch { position: relative; display: grid; grid-template-columns: auto minmax(0, 1fr); align-items: start; gap: 12px; padding: 12px 14px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--panel-2); cursor: pointer; }
.si-switch input { position: absolute; opacity: 0; inset: 0; width: 100%; height: 100%; margin: 0; cursor: pointer; z-index: 1; }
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
