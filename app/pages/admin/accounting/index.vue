<script setup lang="ts">
/** Accounting templates, a page at a time: each opens its sheet. "New template" creates one. */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Calculator, ChevronLeft, ChevronRight, FileSpreadsheet, LoaderCircle, Plus, Search, Store } from '@lucide/vue'
import AdminShell from '../../../components/AdminShell.vue'
import { useAccountingApi, type AccountingTemplate } from '../../../composables/useAccountingApi'
import { useAppPreferences } from '../../../composables/useAppPreferences'
import { useCurrentUser } from '../../../composables/useCurrentUser'
import { canUseAccounting } from '../../../utils/access'
import { useAutosave } from '../../../composables/useAutosave'

useSeoMeta({ title: 'Accounting · AI Warehouse', description: 'Accounting templates and profit or loss per product.' })

const PAGE_SIZE = 12
const api = useAccountingApi()
const currentUser = useCurrentUser()
const accountingAllowed = () => currentUser.load().then(user => canUseAccounting(user.role), () => false)
const route = useRoute()
const { t, intlLocale } = useAppPreferences()
const items = ref<AccountingTemplate[]>([])
const total = ref(0)
const page = ref(0)
const search = ref('')
const loading = ref(true)
const error = ref('')
const notice = ref(typeof route.query.notice === 'string' ? route.query.notice : '')
const pages = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))
let searchTimer: ReturnType<typeof setTimeout> | undefined
let request = 0

useAutosave('accounting.list', () => ({ search: search.value, page: page.value }), saved => {
  if (typeof saved.search === 'string') search.value = saved.search
  if (typeof saved.page === 'number') page.value = saved.page
})

async function load() {
  const current = ++request
  loading.value = true
  error.value = ''
  try {
    const result = await api.listTemplates({ search: search.value.trim(), limit: PAGE_SIZE, offset: page.value * PAGE_SIZE })
    if (current !== request) return
    if (!result.items.length && page.value > 0) { page.value = Math.max(0, pages.value - 1); return load() }
    items.value = result.items
    total.value = result.total
  } catch (cause) {
    if (current === request) error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (current === request) loading.value = false
  }
}

watch(search, () => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => { page.value = 0; void load() }, 300)
})
const go = (next: number) => { if (next >= 0 && next < pages.value) { page.value = next; void load() } }
const formatNumber = (value: number) => value.toLocaleString(intlLocale.value)
const formatDate = (value: string | null) => (value ? new Intl.DateTimeFormat(intlLocale.value, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value)) : '—')
const open = (template: AccountingTemplate) => navigateTo(`/admin/accounting/${template.id}`)

// Roles without Accounting see AdminShell's "access restricted" card: request nothing they would be refused.
onMounted(async () => { if (await accountingAllowed()) await load() })
onBeforeUnmount(() => clearTimeout(searchTimer))
</script>

<template>
  <AdminShell active="accounting" :title="t('accounting')" :subtitle="t('acSubtitle')">
    <section class="ac-toolbar">
      <label class="ac-search">
        <Search :size="16" />
        <input v-model="search" type="search" :placeholder="t('acSearch')" :aria-label="t('acSearch')" maxlength="120">
      </label>
      <NuxtLink to="/admin/accounting/new" class="ac-btn primary"><Plus :size="16" />{{ t('acNewTemplate') }}</NuxtLink>
    </section>

    <Transition name="notice-fade"><p v-if="notice" class="ac-notice" role="status">{{ notice }}</p></Transition>
    <p v-if="error" class="ac-alert" role="alert">{{ error }}</p>

    <section class="ac-card ac-list-card" :aria-busy="loading">
      <div v-if="loading && !items.length" class="ac-empty"><LoaderCircle class="ac-spin" :size="22" />{{ t('loading') }}</div>
      <div v-else-if="!items.length" class="ac-empty">
        <Calculator :size="30" />
        <strong>{{ search ? t('acNoTemplatesFound') : t('acNoTemplates') }}</strong>
        <NuxtLink v-if="!search" to="/admin/accounting/new" class="ac-btn primary"><Plus :size="16" />{{ t('acNewTemplate') }}</NuxtLink>
      </div>
      <ol v-else class="ac-template-list" :class="{ busy: loading }">
        <li v-for="template in items" :key="template.id">
          <button type="button" class="ac-template" :aria-label="`${t('acOpenTemplate')}: ${template.name}`" @click="open(template)">
            <span class="ac-template-icon"><FileSpreadsheet :size="20" /></span>
            <span class="ac-template-main">
              <strong dir="auto">{{ template.name }}</strong>
              <small><Store :size="13" /><bdi>{{ template.merchant.name || '—' }}</bdi></small>
            </span>
            <span class="ac-template-stat">{{ t('acColumnsCount').replace('{count}', formatNumber(template.columns.length)) }}</span>
            <span class="ac-template-stat">{{ t('acRowsCount').replace('{count}', formatNumber(template.row_count)) }}</span>
            <span class="ac-template-date"><small>{{ t('acUpdated') }}</small><time :datetime="template.updated_at || undefined">{{ formatDate(template.updated_at) }}</time></span>
            <ChevronRight class="flip-rtl ac-template-go" :size="18" />
          </button>
        </li>
      </ol>
      <nav v-if="pages > 1" class="ac-pager" :aria-label="t('acTemplates')">
        <button type="button" class="ac-icon-btn" :disabled="page === 0" :aria-label="t('previousPage')" @click="go(page - 1)"><ChevronLeft class="flip-rtl" :size="16" /></button>
        <span>{{ t('acPageOf').replace('{page}', formatNumber(page + 1)).replace('{pages}', formatNumber(pages)) }}</span>
        <button type="button" class="ac-icon-btn" :disabled="page + 1 >= pages" :aria-label="t('nextPage')" @click="go(page + 1)"><ChevronRight class="flip-rtl" :size="16" /></button>
      </nav>
    </section>
  </AdminShell>
</template>

<style src="../../../assets/css/accounting.css"></style>
<style scoped>
.ac-list-card { padding: 8px; }
.ac-template-list { display: grid; gap: 4px; margin: 0; padding: 0; list-style: none; transition: opacity var(--dur-fast); }
.ac-template-list.busy { opacity: .55; }
.ac-template-list li { animation: motion-drop var(--dur-base) var(--ease-out) backwards; }
.ac-template-list li:nth-child(2) { animation-delay: 30ms; }
.ac-template-list li:nth-child(3) { animation-delay: 60ms; }
.ac-template-list li:nth-child(n+4) { animation-delay: 90ms; }
.ac-template { width: 100%; display: grid; grid-template-columns: 42px minmax(0, 1.6fr) minmax(90px, .5fr) minmax(90px, .5fr) minmax(150px, .8fr) 20px; align-items: center; gap: 14px; padding: 12px 14px; border: 1px solid transparent; border-radius: var(--radius-md); background: transparent; color: var(--text); font: inherit; text-align: start; cursor: pointer; transition: background var(--dur-fast) var(--ease-out), border-color var(--dur-fast) var(--ease-out), transform var(--dur-fast) var(--ease-out); }
.ac-template:hover, .ac-template:focus-visible { border-color: var(--accent-border); background: var(--panel-2); }
.ac-template:hover .ac-template-go { transform: translateX(3px); color: var(--accent-text); }
html[dir='rtl'] .ac-template:hover .ac-template-go { transform: translateX(-3px) scaleX(-1); }
.ac-template-icon { width: 42px; height: 42px; display: grid; place-items: center; border-radius: var(--radius-md); background: var(--accent-soft); color: var(--accent-text); }
.ac-template-main { display: grid; gap: 3px; min-width: 0; }
.ac-template-main strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 14.5px; }
.ac-template-main small { display: inline-flex; align-items: center; gap: 5px; color: var(--muted); font-size: 12.5px; }
.ac-template-stat { color: var(--muted); font-size: 13px; font-variant-numeric: tabular-nums; }
.ac-template-date { display: grid; gap: 1px; font-size: 12.5px; }
.ac-template-date small { color: var(--muted-2); font-size: 11px; }
.ac-template-go { color: var(--muted-2); transition: transform var(--dur-fast) var(--ease-out), color var(--dur-fast) var(--ease-out); }
.ac-pager { display: flex; align-items: center; justify-content: center; gap: 12px; padding: 12px 0 6px; color: var(--muted); font-size: 13px; font-weight: 650; }
html[dir='rtl'] .flip-rtl { transform: scaleX(-1); }
@media (max-width: 760px) {
  .ac-template { grid-template-columns: 42px minmax(0, 1fr) 20px; }
  .ac-template-stat, .ac-template-date { display: none; }
}
</style>
