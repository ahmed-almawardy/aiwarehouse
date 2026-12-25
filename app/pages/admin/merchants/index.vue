<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Building2, Check, Package, Plus, RefreshCw, Store, X } from '@lucide/vue'
import AdminShell from '../../../components/AdminShell.vue'
import { useAdminApi, type AdminCurrentUser, type AdminMerchant } from '../../../composables/useAdminApi'
import { useCurrentUser } from '../../../composables/useCurrentUser'
import { useAppPreferences } from '../../../composables/useAppPreferences'
import { useAutosave } from '../../../composables/useAutosave'
import { useFieldErrors } from '../../../composables/useFieldErrors'
import { emailProblem } from '../../../utils/accountRules'

useSeoMeta({ title: 'Merchants · AI Warehouse', description: 'Manage marketplaces, the company website and external dealers receiving inventory.' })
const api = useAdminApi()
const currentUser = useCurrentUser() // shared signed-in user (useState): one request per page load
const { t, intlLocale } = useAppPreferences()
const user = ref<AdminCurrentUser | null>(null)
const merchants = ref<AdminMerchant[]>([])
const loading = ref(true)
const saving = ref(false)
const error = ref('')
const notice = ref('')
const modalOpen = ref(false)
const form = ref({ name: '', merchant_type: 'dealer' as AdminMerchant['merchant_type'], contact_name: '', contact_email: '', contact_phone: '', notes: '' })
const errors = useFieldErrors(() => {
  const { name, contact_email: email } = form.value
  return {
    name: [name, t(!name.trim() ? 'invRequired' : name.trim().length < 2 ? 'nameShort' : '')],
    contact_email: [email, t(email.trim() ? emailProblem(email) : '')],
  }
})
const selectedMerchant = ref<AdminMerchant | null>(null)
const inventoryLoading = ref(false)
const inventory = ref<Array<{ product_id: string; name: string; sku: string | null; color_name: string | null; color_hex: string | null; merchant_quantity: number }>>([])
const canManage = computed(() => ['admin', 'dev'].includes(user.value?.role || ''))

// An open "add merchant" form and its fields survive a page refresh until it is saved or closed.
useAutosave('merchants.create', () => form.value, saved => {
  form.value = { ...form.value, ...saved }
  modalOpen.value = true
}, { active: () => modalOpen.value })

async function load() {
  loading.value = true
  error.value = ''
  try {
    const result = await api.getMerchants(true)
    merchants.value = result.items
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('merchantLoadFailed')
  } finally { loading.value = false }
}

function openCreate() {
  form.value = { name: '', merchant_type: 'dealer', contact_name: '', contact_email: '', contact_phone: '', notes: '' }
  errors.reset()
  notice.value = ''
  modalOpen.value = true
}

async function save() {
  if (!canManage.value || saving.value || !errors.check()) return
  saving.value = true
  notice.value = ''
  try {
    await api.createMerchant({
      name: form.value.name.trim(),
      merchant_type: form.value.merchant_type,
      contact_name: form.value.contact_name.trim() || undefined,
      contact_email: form.value.contact_email.trim() || undefined,
      contact_phone: form.value.contact_phone.trim() || undefined,
      notes: form.value.notes.trim() || undefined
    })
    modalOpen.value = false
    notice.value = t('merchantCreated')
    await load()
  } catch (cause) {
    errors.refuse(cause, t('merchantSaveFailed'))
  } finally { saving.value = false }
}

async function toggleActive(item: AdminMerchant) {
  if (!canManage.value || item.is_system) return
  error.value = ''
  try {
    await api.updateMerchant(item.id, { is_active: !item.is_active })
    await load()
    if (selectedMerchant.value?.id === item.id) selectedMerchant.value = merchants.value.find(row => row.id === item.id) || null
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('merchantSaveFailed')
  }
}

async function viewInventory(item: AdminMerchant) {
  selectedMerchant.value = item
  inventoryLoading.value = true
  inventory.value = []
  try {
    const result = await api.getMerchantInventory(item.id)
    inventory.value = result.items
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('merchantInventoryFailed')
  } finally { inventoryLoading.value = false }
}

function merchantTypeLabel(type: string) {
  const key: Record<string, string> = { marketplace: 'marketplace', website: 'websiteMerchant', dealer: 'dealer', legacy: 'legacyUnassigned', other: 'otherMerchant' }
  return t(key[type] || 'otherMerchant')
}

function handleMerchantsChanged() {
  void load()
  if (selectedMerchant.value) void viewInventory(selectedMerchant.value)
}
function handleProductsChanged() {
  if (selectedMerchant.value) void viewInventory(selectedMerchant.value)
}
onMounted(async () => {
  window.addEventListener('aiwarehouse:merchants-changed', handleMerchantsChanged)
  window.addEventListener('aiwarehouse:products-changed', handleProductsChanged)
  try { user.value = await currentUser.load() } catch { user.value = null }
  if (!canManage.value) { error.value = t('accessRestricted'); loading.value = false; return }
  await load()
})
onBeforeUnmount(() => {
  window.removeEventListener('aiwarehouse:merchants-changed', handleMerchantsChanged)
  window.removeEventListener('aiwarehouse:products-changed', handleProductsChanged)
})
</script>

<template>
  <AdminShell active="merchants" :title="t('merchants')" :subtitle="t('merchantsSubtitle')">
    <section class="merchant-page-actions">
      <div><strong>{{ t('merchantDirectory') }}</strong><p>{{ t('merchantDirectoryHint') }}</p></div>
      <button class="merchant-primary-button" @click="openCreate"><Plus :size="16"/> {{ t('addMerchant') }}</button>
    </section>
    <p v-if="notice" class="merchant-notice" role="status">{{ notice }}</p>
    <p v-if="error" class="merchant-error" role="alert">{{ error }}</p>
    <AppLoader v-if="loading" />
    <div v-else class="merchant-layout">
      <section class="merchant-list-card">
        <header><div><Store :size="17"/><strong>{{ t('registeredMerchants') }}</strong></div><button title="Refresh" @click="load"><RefreshCw :size="15"/></button></header>
        <article v-for="item in merchants" :key="item.id" class="merchant-row" :class="{ selected: selectedMerchant?.id === item.id }">
          <button class="merchant-select" @click="viewInventory(item)"><span class="merchant-icon"><Building2 :size="18"/></span><span class="merchant-copy"><strong>{{ item.name }}</strong><small>{{ merchantTypeLabel(item.merchant_type) }} · {{ item.is_active ? t('active') : t('inactive') }}</small></span><span :class="['merchant-status', { inactive: !item.is_active }]"/></button>
          <button v-if="!item.is_system" class="merchant-toggle" @click="toggleActive(item)">{{ item.is_active ? t('deactivate') : t('activate') }}</button>
        </article>
        <p v-if="!merchants.length" class="merchant-empty">{{ t('noMerchants') }}</p>
      </section>
      <section class="merchant-inventory-card">
        <header><div><Package :size="17"/><strong>{{ selectedMerchant ? selectedMerchant.name : t('merchantInventory') }}</strong></div><span v-if="selectedMerchant">{{ t('stockAtThisMerchant') }}</span></header>
        <div v-if="!selectedMerchant" class="merchant-empty-state"><Store :size="28"/><strong>{{ t('chooseMerchant') }}</strong><p>{{ t('chooseMerchantHint') }}</p></div>
        <AppLoader v-else-if="inventoryLoading" compact />
        <div v-else-if="inventory.length" class="merchant-inventory-table">
          <div v-for="item in inventory" :key="item.product_id" class="merchant-inventory-item"><span class="swatch" :style="{ backgroundColor: item.color_hex || '#808080' }"/><span class="merchant-inventory-name"><strong>{{ item.name }}</strong><small>{{ item.sku || item.color_name || '—' }}</small></span><strong>{{ item.merchant_quantity.toLocaleString(intlLocale) }}</strong></div>
        </div>
        <div v-else class="merchant-empty-state"><Package :size="25"/><strong>{{ t('noStockAtMerchant') }}</strong></div>
      </section>
    </div>
    <div v-if="modalOpen" class="merchant-modal-backdrop" @click.self="modalOpen = false">
      <section class="merchant-modal" role="dialog" aria-modal="true" aria-labelledby="merchant-modal-title">
        <header><div><p>{{ t('merchantDirectory') }}</p><h2 id="merchant-modal-title">{{ t('addMerchant') }}</h2></div><button @click="modalOpen = false" :aria-label="t('cancel')"><X :size="18"/></button></header>
        <form novalidate @submit.prevent="save" @focusout="errors.leave">
          <div class="wide"><label>{{ t('merchantName') }} *<input v-model="form.name" v-bind="errors.field('name')" required maxlength="160" :placeholder="t('merchantNamePlaceholder')"/></label><FieldError :errors="errors" name="name"/></div>
          <label>{{ t('merchantType') }} *<select v-model="form.merchant_type"><option value="marketplace">{{ t('marketplace') }}</option><option value="website">{{ t('websiteMerchant') }}</option><option value="dealer">{{ t('dealer') }}</option><option value="other">{{ t('otherMerchant') }}</option></select></label>
          <label>{{ t('contactName') }}<input v-model="form.contact_name" maxlength="160"/></label>
          <div><label>{{ t('contactEmail') }}<input v-model="form.contact_email" v-bind="errors.field('contact_email')" type="email" dir="ltr" maxlength="320"/></label><FieldError :errors="errors" name="contact_email"/></div>
          <label>{{ t('contactPhone') }}<input v-model="form.contact_phone" maxlength="60"/></label>
          <label class="wide">{{ t('notes') }}<textarea v-model="form.notes" rows="3" maxlength="2000"/></label>
          <p v-if="errors.rest()" class="merchant-error wide" role="alert">{{ errors.rest() }}</p>
          <footer><button type="button" @click="modalOpen = false">{{ t('cancel') }}</button><button type="submit" :disabled="saving"><Check :size="15"/>{{ saving ? t('loading') : t('saveMerchant') }}</button></footer>
        </form>
      </section>
    </div>
  </AdminShell>
</template>

<style scoped>
.merchant-page-actions{display:flex;align-items:center;justify-content:space-between;gap:18px;padding:20px 22px;border:1px solid var(--accent-border);border-radius:15px;background:linear-gradient(110deg,var(--accent-soft),var(--panel));margin-bottom:18px}.merchant-page-actions strong{font-size:17px;color:var(--text)}.merchant-page-actions p{font-size:14px;color:var(--muted);margin:5px 0 0}.merchant-primary-button{height:38px;border:0;border-radius:9px;background:color-mix(in srgb, var(--accent) 55%, var(--panel));color:var(--accent-contrast);display:flex;align-items:center;gap:8px;padding:0 13px;font-weight:750;font-size:14px;white-space:nowrap;flex-shrink:0;cursor:pointer}.merchant-layout{display:grid;grid-template-columns:minmax(290px,.95fr) minmax(0,1.3fr);gap:16px}.merchant-list-card,.merchant-inventory-card{border:1px solid var(--line);border-radius:14px;background:var(--panel);overflow:hidden}.merchant-list-card>header,.merchant-inventory-card>header{height:55px;border-bottom:1px solid var(--line);padding:0 16px;display:flex;align-items:center;justify-content:space-between;gap:10px}.merchant-list-card>header>div,.merchant-inventory-card>header>div{display:flex;align-items:center;gap:8px;color:var(--muted)}.merchant-list-card>header strong,.merchant-inventory-card>header strong{font-size:14px;color:var(--text)}.merchant-list-card>header button{border:1px solid var(--line);border-radius:8px;background:var(--panel);color:var(--muted);width:30px;height:30px;display:grid;place-items:center;cursor:pointer}.merchant-row{display:flex;align-items:center;gap:7px;padding:8px 12px;border-bottom:1px solid var(--line)}.merchant-row.selected{background:var(--panel-2)}.merchant-select{display:flex;align-items:center;gap:10px;flex:1;min-width:0;border:0;background:transparent;text-align:start;cursor:pointer;padding:3px}.merchant-icon{width:34px;height:34px;display:grid;place-items:center;border-radius:10px;background:var(--accent-soft);color:var(--accent-text)}.merchant-copy{display:grid;gap:4px;min-width:0;flex:1}.merchant-copy strong{font-size:14px;color:var(--text)}.merchant-copy small{font-size:12.5px;color:var(--muted-2)}.merchant-status{width:7px;height:7px;border-radius:50%;background:var(--success)}.merchant-status.inactive{background:color-mix(in srgb, var(--warning) 57%, var(--panel))}.merchant-toggle{height:28px;padding:0 8px;border:1px solid var(--line);background:var(--panel);border-radius:7px;color:var(--muted);font-size:12.5px;font-weight:750;cursor:pointer}.merchant-inventory-card>header>span{font-size:12.5px;color:var(--muted-2)}.merchant-empty-state{min-height:240px;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:8px;color:var(--muted-2);text-align:center;padding:20px}.merchant-empty-state strong{font-size:15px;color:var(--muted)}.merchant-empty-state p{font-size:13px;margin:0}.merchant-inventory-table{padding:8px 14px}.merchant-inventory-item{display:flex;align-items:center;gap:9px;padding:11px 4px;border-bottom:1px solid var(--line)}.merchant-inventory-item:last-child{border-bottom:0}.merchant-inventory-item>strong{font-size:14px;color:var(--text)}.swatch{width:15px;height:15px;border:1px solid color-mix(in srgb, var(--muted-2) 13%, transparent);border-radius:50%;flex-shrink:0}.merchant-inventory-name{flex:1;min-width:0;display:grid;gap:4px}.merchant-inventory-name strong{font-size:13px;color:var(--muted)}.merchant-inventory-name small{font-size:12.5px;color:var(--muted-2)}.spin{animation:spin .9s linear infinite}@keyframes spin{to{transform:rotate(360deg)}}.merchant-empty{padding:25px;text-align:center;color:var(--muted-2);font-size:14px}.merchant-notice,.merchant-error{padding:10px 13px;border-radius:8px;font-size:13px;margin-bottom:12px}.merchant-notice{background:var(--panel-3);color:var(--success)}.merchant-error{background:var(--panel-2);color:var(--danger)}.merchant-modal-backdrop{position:fixed;inset:0;z-index:120;background:color-mix(in srgb, var(--ink) 66%, transparent);display:grid;place-items:center;padding:18px}.merchant-modal{width:min(520px,100%);max-height:92vh;overflow:auto;border-radius:15px;background:var(--panel);box-shadow:0 25px 80px #08132655}.merchant-modal>header{display:flex;align-items:flex-start;justify-content:space-between;padding:19px 21px;border-bottom:1px solid var(--line)}.merchant-modal>header p{margin:0 0 5px;font-size:12.5px;color:var(--muted-2);font-weight:800;text-transform:uppercase;letter-spacing:1px}.merchant-modal>header h2{margin:0;font-size:20px;color:var(--text)}.merchant-modal>header button{width:30px;height:30px;border:0;border-radius:8px;background:var(--panel-2);color:var(--muted);display:grid;place-items:center}.merchant-modal form{padding:18px 21px;display:grid;grid-template-columns:1fr 1fr;gap:12px}.merchant-modal form :is(label,div){display:grid;align-content:start;gap:6px;min-width:0;font-size:13px;font-weight:750;color:var(--muted)}.merchant-modal form input,.merchant-modal form select,.merchant-modal form textarea{width:100%;border:1px solid var(--line);border-radius:8px;padding:9px 10px;background:var(--panel);color:var(--text);font:inherit;font-size:14px}.merchant-modal form .wide{grid-column:1/-1}.merchant-modal form .merchant-error{margin:0}.merchant-modal form footer{grid-column:1/-1;display:flex;justify-content:flex-end;gap:8px;padding-top:10px;border-top:1px solid var(--line)}.merchant-modal form footer button{height:35px;padding:0 12px;border:1px solid var(--line);background:var(--panel);color:var(--muted);border-radius:8px;font-size:13px;font-weight:750;cursor:pointer}.merchant-modal form footer button[type=submit]{border-color:var(--accent);background:color-mix(in srgb, var(--accent) 55%, var(--panel));color:var(--accent-contrast);display:flex;align-items:center;gap:6px}.merchant-modal form footer button:disabled{opacity:.6}@media(max-width:820px){.merchant-layout{grid-template-columns:1fr}}@media(max-width:560px){.merchant-page-actions{align-items:flex-start;flex-direction:column}.merchant-modal form{grid-template-columns:1fr}.merchant-modal form>*{grid-column:1/-1}}
</style>
