<script setup lang="ts">
/**
 * Says which product each SKU of the file is, one SKU after the other: the products whose names are closest to the
 * file's description are offered first, any other can be searched for. The SKU is added to the variant, so this is done
 * once. Or all at once, from Amazon's listings report, which has every SKU with its ASIN.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ArrowLeft, ArrowRight, CheckCircle2, ExternalLink, FileUp, Link2, LoaderCircle, Package, Search, Undo2, X } from '@lucide/vue'
import { useAccountingApi, type LinkOption, type LinkedSku, type ListingsResult, type UnlinkedSku } from '~/composables/useAccountingApi'
import { useAdminApi } from '~/composables/useAdminApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { ACCOUNTING_REASON_KEYS } from '~/i18n/accounting'
import { ApiError } from '~/utils/apiError'
import { FILE_TYPES, fillText } from '~/utils/accounting'

const props = defineProps<{ templateId: string; skus: UnlinkedSku[] }>()
/** `changed`: at least one SKU was linked (or its link undone), so the result has to be worked out again; `refresh`: now,
 *  as the SKUs still to link are others. */
const emit = defineEmits<{ close: [changed: boolean]; refresh: [] }>()
const api = useAccountingApi()
const { apiUrl } = useAdminApi()
const { t, locale, intlLocale } = useAppPreferences()

const index = ref(0)
const links = ref<Record<string, LinkedSku>>({}) // the SKUs linked here, by SKU
const search = ref('')
const options = ref<LinkOption[]>([])
const loading = ref(false)
const busy = ref('')
const error = ref('')
const listings = ref<ListingsResult | null>(null)
const readingFile = ref(false)
const changed = ref(false)
const searchField = ref<HTMLInputElement | null>(null)

const current = computed(() => props.skus[index.value] ?? null)
const linked = computed(() => (current.value ? links.value[current.value.sku] ?? null : null))
const left = computed(() => props.skus.filter(item => !links.value[item.sku]).length)
const fill = (key: string, values: Record<string, string>) => fillText(t(key), values)
const number = (value: number) => value.toLocaleString(intlLocale.value, { maximumFractionDigits: 2 })
const amount = (value: string) => Number(value).toLocaleString(intlLocale.value, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const nameOf = (item: { name: string; name_ar: string | null }) => (locale.value === 'ar' && item.name_ar) || item.name
const fullName = (item: LinkedSku) => [nameOf(item), item.variant].filter(Boolean).join(' · ')

function errorText(cause: unknown) {
  if (cause instanceof ApiError) {
    const key = ACCOUNTING_REASON_KEYS[String(cause.detail?.reason ?? '')]
    if (key) return t(key)
  }
  return cause instanceof Error ? cause.message : String(cause)
}

/* ---------------------------------------------------------------- the products to choose from */
let request = 0
async function load() {
  if (!current.value || linked.value) return
  const mine = ++request
  loading.value = true
  error.value = ''
  try {
    const { items } = await api.linkOptions(props.templateId, { sku: current.value.sku, label: current.value.label, search: search.value.trim() })
    if (mine === request) options.value = items
  } catch (cause) {
    if (mine === request) error.value = errorText(cause)
  } finally {
    if (mine === request) loading.value = false
  }
}
let timer: ReturnType<typeof setTimeout> | undefined
const onSearch = () => { clearTimeout(timer); timer = setTimeout(load, 250) }
function go(to: number) {
  clearTimeout(timer)
  index.value = to
  options.value = []
  error.value = ''
  search.value = ''
  void load()
  void nextTick(() => searchField.value?.focus({ preventScroll: true }))
}
watch(() => props.skus, () => { links.value = {}; go(0) }) // worked out again: what is still to link
/** The next SKU that is not linked yet, after this one and then from the start. */
function next() {
  const order = props.skus.map((_, step) => (index.value + 1 + step) % props.skus.length)
  const target = order.find(position => !links.value[props.skus[position]!.sku])
  if (target !== undefined && target !== index.value) go(target)
}

async function link(option: LinkOption) {
  const item = current.value
  if (!item || busy.value) return
  busy.value = option.prop_id
  error.value = ''
  try {
    links.value = { ...links.value, [item.sku]: await api.linkSku(props.templateId, item.sku, option.prop_id) }
    changed.value = true
    next()
  } catch (cause) {
    error.value = errorText(cause)
  } finally {
    busy.value = ''
  }
}
async function undo(sku: string) {
  if (busy.value) return
  busy.value = sku
  error.value = ''
  try {
    await api.unlinkSku(props.templateId, sku)
    links.value = Object.fromEntries(Object.entries(links.value).filter(([key]) => key !== sku))
    changed.value = true
    go(Math.max(0, props.skus.findIndex(item => item.sku === sku)))
  } catch (cause) {
    error.value = errorText(cause)
  } finally {
    busy.value = ''
  }
}

/* ---------------------------------------------------------------- Amazon's listings report */
async function fromFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  readingFile.value = true
  listings.value = null
  error.value = ''
  try {
    listings.value = await api.linkListings(props.templateId, file)
    if (listings.value.linked) { changed.value = true; emit('refresh') }
  } catch (cause) {
    error.value = errorText(cause)
  } finally {
    readingFile.value = false
  }
}
const some = (items: Array<{ sku: string }>, count: number) => `${items.slice(0, 8).map(item => item.sku).join(', ')}${count > 8 ? '…' : ''}`

/* ---------------------------------------------------------------- the window */
/** Escape closes this window only, not the result under it. */
function onKey(event: KeyboardEvent) {
  if (event.key !== 'Escape') return
  event.stopImmediatePropagation()
  emit('close', changed.value)
}
onMounted(() => { window.addEventListener('keydown', onKey, true); void load(); searchField.value?.focus({ preventScroll: true }) })
onBeforeUnmount(() => { window.removeEventListener('keydown', onKey, true); clearTimeout(timer) })
const lastLinked = computed(() => Object.values(links.value).at(-1) ?? null)
</script>

<template>
  <div class="ac-backdrop" @click.self="emit('close', changed)">
    <section class="ac-modal wide lk" role="dialog" aria-modal="true" aria-labelledby="lk-title">
      <header>
        <div><h2 id="lk-title">{{ t('acLinkTitle') }}</h2><p>{{ t('acLinkHint') }}</p></div>
        <button type="button" class="ac-icon-btn" :aria-label="t('close')" @click="emit('close', changed)"><X :size="16" /></button>
      </header>

      <div class="lk-body">
        <div class="lk-file">
          <p><strong>{{ t('acLinkFile') }}</strong>{{ t('acLinkFileHint') }}</p>
          <label class="ac-btn small" :class="{ busy: readingFile }">
            <LoaderCircle v-if="readingFile" class="ac-spin" :size="14" /><FileUp v-else :size="14" />{{ t('acUpload') }}
            <input type="file" :accept="FILE_TYPES" :disabled="readingFile" :aria-label="t('acLinkFile')" @change="fromFile">
          </label>
        </div>
        <div v-if="listings" class="ac-notice lk-listings" role="status">
          <CheckCircle2 :size="16" />
          <div>
            {{ fill('acLinkFileResult', { linked: number(listings.linked), already: number(listings.already) }) }}
            <ul v-if="listings.unknown_total || listings.conflicts_total">
              <li v-if="listings.unknown_total">{{ fill('acLinkFileUnknown', { count: number(listings.unknown_total), list: some(listings.unknown, listings.unknown_total) }) }}</li>
              <li v-if="listings.conflicts_total">{{ fill('acLinkFileConflicts', { count: number(listings.conflicts_total), list: some(listings.conflicts, listings.conflicts_total) }) }}</li>
            </ul>
          </div>
        </div>
        <p v-if="error" class="ac-alert" role="alert">{{ error }}</p>
        <div v-if="lastLinked" class="lk-done" role="status"><CheckCircle2 :size="15" /><bdi>{{ fill('acLinked', { sku: lastLinked.sku, name: fullName(lastLinked) }) }}</bdi>
          <button type="button" class="ac-btn small" :disabled="Boolean(busy)" @click="undo(lastLinked.sku)"><Undo2 :size="13" />{{ t('acUndo') }}</button></div>

        <template v-if="current">
          <div class="lk-sku">
            <small>{{ fill('acLinkProgress', { index: number(index + 1), count: number(skus.length) }) }}</small>
            <strong dir="ltr">{{ current.sku }}</strong>
            <span v-if="current.label"><bdi>{{ current.label }}</bdi></span>
            <small>{{ t('acUnits') }}: {{ number(current.units) }} · {{ t('acSales') }}: {{ amount(current.revenue) }} · {{ t('acNetSales') }}: {{ amount(current.net_sales) }}</small>
          </div>
          <div v-if="linked" class="lk-is"><Link2 :size="16" /><bdi>{{ fullName(linked) }}</bdi></div>
          <template v-else>
            <label class="ac-search lk-search"><Search :size="16" /><input ref="searchField" v-model="search" type="search" maxlength="120" dir="auto" :placeholder="t('acLinkSearch')" :aria-label="t('acLinkSearch')" @input="onSearch"><LoaderCircle v-if="loading" class="ac-spin" :size="15" /></label>
            <h3>{{ t(search.trim() ? 'acLinkFound' : 'acLinkClosest') }}</h3>
            <ul class="lk-options" :aria-busy="loading">
              <li v-for="option in options" :key="option.prop_id">
                <span class="lk-photo"><img v-if="option.photo_url" v-lightbox :src="apiUrl(option.photo_url)" :alt="nameOf(option)" loading="lazy"><Package v-else :size="18" /></span>
                <span class="lk-name">
                  <strong><bdi>{{ nameOf(option) }}</bdi></strong>
                  <small><i v-if="option.color_hex" :style="{ backgroundColor: option.color_hex }" /><bdi>{{ option.variant }}</bdi></small>
                  <small><template v-if="option.asin">ASIN <bdi>{{ option.asin }}</bdi></template><template v-if="option.skus.some(sku => sku.toUpperCase() !== option.asin)"> · SKU <bdi>{{ option.skus.filter(sku => sku.toUpperCase() !== option.asin).join(', ') }}</bdi></template>
                    <a v-if="option.source_url" :href="option.source_url" target="_blank" rel="noopener noreferrer" :title="t('acOpenPage')" :aria-label="`${t('acOpenPage')}: ${nameOf(option)}`"><ExternalLink :size="12" /></a></small>
                </span>
                <button type="button" class="ac-btn small" :disabled="Boolean(busy)" :aria-label="`${t('acLinkThis')}: ${nameOf(option)} ${option.variant}`" @click="link(option)"><LoaderCircle v-if="busy === option.prop_id" class="ac-spin" :size="13" /><Link2 v-else :size="13" />{{ t('acLinkThis') }}</button>
              </li>
              <li v-if="!options.length && !loading" class="lk-none">{{ t(search.trim() ? 'acLinkNoneFound' : 'acLinkNone') }}</li>
            </ul>
          </template>
        </template>
      </div>

      <footer>
        <span v-if="!left" class="lk-all"><CheckCircle2 :size="15" />{{ t('acLinkAllDone') }}</span>
        <template v-else-if="skus.length > 1">
          <button type="button" class="ac-btn" :disabled="index === 0" @click="go(index - 1)"><ArrowLeft class="flip" :size="15" />{{ t('acLinkBack') }}</button>
          <button type="button" class="ac-btn" :disabled="index === skus.length - 1" @click="go(index + 1)">{{ t('acLinkSkip') }}<ArrowRight class="flip" :size="15" /></button>
        </template>
        <button type="button" class="ac-btn primary lk-close" @click="emit('close', changed)">{{ t('acLinkDone') }}</button>
      </footer>
    </section>
  </div>
</template>

<style scoped>
/* The head and the buttons stay in view; the SKU and its products scroll between them. */
.ac-modal.lk { display: grid; grid-template-rows: auto minmax(0, 1fr) auto; width: min(820px, 100%); overflow: hidden; }
.lk-body { display: grid; align-content: start; gap: 12px; padding: 16px 22px; overflow: auto; }
.lk-body .ac-notice, .lk-body .ac-alert { margin: 0; }
.lk-file { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px; padding: 10px 14px; border: 1px dashed var(--line-strong); border-radius: var(--radius-md); font-size: 13px; }
.lk-file p { flex: 1 1 300px; margin: 0; color: var(--muted); }
.lk-file strong { display: block; color: var(--text); }
.lk-file label { position: relative; overflow: hidden; }
.lk-file label.busy { opacity: .6; pointer-events: none; }
.lk-file input { position: absolute; inset: 0; opacity: 0; cursor: pointer; }
.lk-listings svg { flex: none; margin-top: 2px; }
.lk-done { display: flex; align-items: center; gap: 8px; margin: 0; color: var(--success, var(--accent-text)); font-size: 13px; font-weight: 650; }
.lk-done svg { flex: none; }
.lk-done .ac-btn { flex: none; margin-inline-start: auto; }
.lk-sku { display: grid; gap: 3px; padding: 14px 16px; border-radius: var(--radius-md); background: var(--panel-2); }
.lk-sku strong { justify-self: start; font-size: 19px; font-weight: 800; overflow-wrap: anywhere; }
.lk-sku span { font-size: 14px; line-height: 1.5; }
.lk-sku small { color: var(--muted); font-size: 12px; font-weight: 600; font-variant-numeric: tabular-nums; }
.lk-is { display: flex; align-items: center; gap: 8px; margin: 0; font-size: 14px; font-weight: 700; }
.lk-is svg { flex: none; color: var(--success, var(--accent-text)); }
.lk-search { flex: none; }
.lk h3 { margin: 4px 0 -4px; color: var(--muted); font-size: 12.5px; font-weight: 750; }
.lk-options { display: grid; gap: 0; margin: 0; padding: 0; list-style: none; }
.lk-options li { display: flex; align-items: center; gap: 12px; padding: 10px 4px; border-bottom: 1px solid var(--line); }
.lk-options li:last-child { border-bottom: 0; }
.lk-photo { display: grid; place-items: center; width: 52px; height: 52px; flex: none; overflow: hidden; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel-2); color: var(--muted); }
.lk-photo img { width: 100%; height: 100%; object-fit: contain; background: #fff; }
.lk-name { flex: 1; display: grid; gap: 2px; min-width: 0; }
.lk-name strong { display: -webkit-box; overflow: hidden; font-size: 13.5px; font-weight: 700; line-height: 1.4; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; }
.lk-name small { color: var(--muted); font-size: 12px; }
.lk-name i { display: inline-block; width: 10px; height: 10px; margin-inline-end: 5px; border: 1px solid var(--line-strong); border-radius: 50%; }
.lk-name a { display: inline-flex; padding: 6px; margin-block: -6px; color: var(--accent-text); vertical-align: middle; }
.lk-options .ac-btn { flex: none; }
.lk-options .lk-none { justify-content: center; padding: 26px 10px; color: var(--muted); font-size: 13px; }
.lk-all { display: inline-flex; align-items: center; gap: 7px; margin-inline-end: auto; color: var(--success, var(--accent-text)); font-size: 13px; font-weight: 700; }
.lk-close { margin-inline-start: auto; }
html[dir='rtl'] .flip { transform: scaleX(-1); }
@media (max-width: 560px) {
  .lk-body { padding-inline: 14px; }
  .lk-options li { flex-wrap: wrap; }
  .lk-name { flex-basis: calc(100% - 64px); }
  .lk-options .ac-btn { width: 100%; }
}
</style>
