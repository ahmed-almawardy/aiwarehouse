<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Check, LoaderCircle, ShieldCheck, X, XCircle } from '@lucide/vue'
import { useAdminApi, type AdminProductApproval } from '../composables/useAdminApi'
import { useAppPreferences } from '../composables/useAppPreferences'

const props = defineProps<{ requestId: string | null }>()
const emit = defineEmits<{ close: []; decided: [] }>()
const api = useAdminApi()
const { locale } = useAppPreferences()
const isArabic = computed(() => locale.value === 'ar')
const request = ref<AdminProductApproval | null>(null)
const loading = ref(false)
const submitting = ref(false)
const declineFormOpen = ref(false)
const rejectionReason = ref('')
const error = ref('')
const success = ref('')
const analysisFields = computed(() => Object.entries(request.value?.description_data || {}))

function analysisLabel(key: string): string {
  const names: Record<string, string> = {
    subject: 'Product name / اسم المنتج',
    description_ar: 'Arabic description / الوصف العربي',
    description_en: 'English description / الوصف الإنجليزي',
    primary_color_name: 'Detected color / اللون المكتشف',
    primary_color_hex: 'Detected color HEX / رمز اللون',
    primary_color_confidence: 'Color confidence / دقة اللون',
    objects: 'Objects / العناصر',
    colors: 'Colors / الألوان',
    materials: 'Materials / الخامات',
    preservation_constraints: 'Preservation constraints / قيود الحفاظ',
    generation_prompt: 'Image generation prompt / وصف توليد الصور'
  }
  return names[key] || key.replaceAll('_', ' ')
}

function analysisText(value: unknown): string {
  if (Array.isArray(value)) return value.map(item => typeof item === 'string' ? item : JSON.stringify(item)).join(', ')
  if (value && typeof value === 'object') return JSON.stringify(value, null, 2)
  if (value === null || value === undefined) return ''
  return String(value)
}

const labels = computed(() => isArabic.value ? {
  title: 'مراجعة طلب إنشاء منتج', pending: 'بانتظار الموافقة', moderator: 'المشرف مقدم الطلب',
  original: 'الصورة الأصلية', generated: 'الصور المولدة', details: 'بيانات المنتج',
  description: 'الوصف الكامل', price: 'السعر', quantity: 'الكمية', color: 'اللون',
  confirm: 'تأكيد وإضافة المنتج', decline: 'رفض الطلب', reason: 'سبب الرفض (اختياري)',
  reasonPlaceholder: 'اكتب سبب الرفض أو اتركه فارغاً لاستخدام [Not Applicable]',
  confirmDecline: 'تأكيد الرفض', cancel: 'إلغاء', close: 'إغلاق', loading: 'جارٍ تحميل الطلب…',
  approved: 'تمت الموافقة على الطلب وإضافة المنتج إلى قاعدة البيانات.',
  rejected: 'تم رفض الطلب وإرسال الإشعار إلى المشرف.',
  alreadyDecided: 'تم اتخاذ قرار بشأن هذا الطلب مسبقاً.', created: 'تاريخ الإرسال',
  currency: 'العملة'
} : {
  title: 'Review product creation request', pending: 'Awaiting approval', moderator: 'Submitted by moderator',
  original: 'Original photo', generated: 'Generated images', details: 'Product details',
  description: 'Full description', price: 'Price', quantity: 'Quantity', color: 'Color',
  confirm: 'Confirm & create product', decline: 'Decline request', reason: 'Reason for rejection (optional)',
  reasonPlaceholder: 'Enter a reason or leave empty to use [Not Applicable]',
  confirmDecline: 'Confirm decline', cancel: 'Cancel', close: 'Close', loading: 'Loading request…',
  approved: 'Request approved and product added to the database.',
  rejected: 'Request declined and the moderator has been notified.',
  alreadyDecided: 'A decision has already been made for this request.', created: 'Submitted',
  currency: 'Currency'
})

watch(() => props.requestId, async id => {
  request.value = null
  error.value = ''
  success.value = ''
  declineFormOpen.value = false
  rejectionReason.value = ''
  if (!id) return
  loading.value = true
  try {
    request.value = await api.getProductApproval(id)
    if (request.value.status !== 'pending') error.value = labels.value.alreadyDecided
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Could not load the approval request.'
  } finally {
    loading.value = false
  }
}, { immediate: true })

async function confirmRequest() {
  if (!props.requestId || submitting.value || request.value?.status !== 'pending') return
  submitting.value = true
  error.value = ''
  try {
    await api.confirmProductApproval(props.requestId)
    if (request.value) request.value.status = 'approved'
    success.value = labels.value.approved
    emit('decided')
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Could not approve this request.'
    try { request.value = await api.getProductApproval(props.requestId) } catch { /* Keep the original request visible. */ }
  } finally {
    submitting.value = false
  }
}

async function confirmDecline() {
  if (!props.requestId || submitting.value || request.value?.status !== 'pending') return
  submitting.value = true
  error.value = ''
  try {
    const reason = rejectionReason.value.trim() || '[Not Applicable]'
    await api.declineProductApproval(props.requestId, reason)
    if (request.value) request.value.status = 'rejected'
    success.value = labels.value.rejected
    declineFormOpen.value = false
    emit('decided')
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Could not decline this request.'
    try { request.value = await api.getProductApproval(props.requestId) } catch { /* Keep the original request visible. */ }
  } finally {
    submitting.value = false
  }
}

function imageUrl(path: string) {
  return api.apiUrl(path)
}
</script>

<template>
  <div v-if="requestId" class="approval-modal-backdrop" @click.self="emit('close')">
    <section class="approval-modal" role="dialog" aria-modal="true" :aria-label="labels.title" :dir="isArabic ? 'rtl' : 'ltr'">
      <header class="approval-modal-header">
        <div class="approval-modal-title-wrap">
          <span class="approval-modal-icon"><ShieldCheck :size="20" /></span>
          <div><h2>{{ labels.title }}</h2><p>{{ request?.product_name || labels.pending }}</p></div>
        </div>
        <button type="button" class="approval-icon-button" :aria-label="labels.close" @click="emit('close')"><X :size="19" /></button>
      </header>

      <div v-if="loading" class="approval-state"><LoaderCircle class="approval-spin" :size="22" /> {{ labels.loading }}</div>
      <div v-else-if="request" class="approval-modal-body">
        <div class="approval-meta-row">
          <span class="approval-status" :data-status="request.status">{{ request.status === 'pending' ? labels.pending : request.status }}</span>
          <span>{{ labels.moderator }}: <strong>{{ request.moderator.name }} ({{ request.moderator.email }})</strong></span>
          <small v-if="request.created_at">{{ labels.created }}: {{ new Date(request.created_at).toLocaleString() }}</small>
        </div>

        <section class="approval-section">
          <h3>{{ labels.original }}</h3>
          <div class="approval-original-image"><img :src="imageUrl(request.original_image_url)" :alt="labels.original"></div>
        </section>

        <section class="approval-section">
          <h3>{{ labels.generated }}</h3>
          <div class="approval-generated-grid">
            <figure v-for="image in request.generated_images" :key="image.variant">
              <img :src="imageUrl(image.url)" :alt="image.variant">
              <figcaption>{{ image.variant }}</figcaption>
            </figure>
          </div>
        </section>

        <section class="approval-section">
          <h3>{{ labels.details }}</h3>
          <div class="approval-facts">
            <div><small>{{ labels.price }}</small><strong>{{ Number(request.price).toLocaleString(isArabic ? 'ar-EG' : 'en-US', { minimumFractionDigits: 2 }) }} {{ request.currency }}</strong></div>
            <div><small>{{ labels.quantity }}</small><strong>{{ request.quantity }}</strong></div>
            <div><small>{{ labels.color }}</small><strong class="approval-color-value"><i :style="{ background: request.color_hex }" />{{ request.color_name }} · {{ request.color_hex }}</strong></div>
          </div>
          <p class="approval-description">{{ request.description }}</p>
        </section>

        <section v-if="analysisFields.length" class="approval-section">
          <h3>{{ isArabic ? 'كامل البيانات التي أنشأها الذكاء الاصطناعي' : 'Complete AI-generated data' }}</h3>
          <div class="approval-analysis-list">
            <article v-for="([key, value]) in analysisFields" :key="key">
              <strong>{{ analysisLabel(key) }}</strong>
              <pre>{{ analysisText(value) }}</pre>
            </article>
          </div>
        </section>

        <p v-if="error" class="approval-error" role="alert">{{ error }}</p>
        <p v-if="success" class="approval-success" role="status"><Check :size="16" /> {{ success }}</p>
        <section v-if="declineFormOpen && request.status === 'pending'" class="approval-decline-form">
          <label for="approval-rejection-reason">{{ labels.reason }}</label>
          <textarea id="approval-rejection-reason" v-model="rejectionReason" rows="3" maxlength="2000" :placeholder="labels.reasonPlaceholder" />
          <div><button type="button" class="approval-secondary-button" :disabled="submitting" @click="declineFormOpen = false">{{ labels.cancel }}</button><button type="button" class="approval-danger-button" :disabled="submitting" @click="confirmDecline">{{ submitting ? '…' : labels.confirmDecline }}</button></div>
        </section>
      </div>
      <p v-else-if="error" class="approval-error approval-load-error" role="alert">{{ error }}</p>

      <footer v-if="request && !success && !declineFormOpen" class="approval-modal-footer">
        <button type="button" class="approval-danger-button" :disabled="submitting || request.status !== 'pending'" @click="declineFormOpen = true"><XCircle :size="16" /> {{ labels.decline }}</button>
        <button type="button" class="approval-confirm-button" :disabled="submitting || request.status !== 'pending'" @click="confirmRequest"><LoaderCircle v-if="submitting" class="approval-spin" :size="16" /><Check v-else :size="16" /> {{ labels.confirm }}</button>
      </footer>
      <footer v-else-if="success" class="approval-modal-footer"><button type="button" class="approval-confirm-button" @click="emit('close')">{{ labels.close }}</button></footer>
    </section>
  </div>
</template>

<style scoped>
.approval-modal-backdrop{position:fixed;inset:0;z-index:1500;background:rgba(12,20,35,.58);display:grid;place-items:center;padding:20px;backdrop-filter:blur(5px)}.approval-modal{width:min(820px,100%);max-height:min(92vh,900px);display:flex;flex-direction:column;background:#fff;border:1px solid #e5eaf2;border-radius:20px;box-shadow:0 28px 90px rgba(7,17,35,.32);color:#1e2a3d;overflow:hidden}.approval-modal-header{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:18px 22px;border-bottom:1px solid #e9edf3}.approval-modal-title-wrap{display:flex;align-items:center;gap:12px;min-width:0}.approval-modal-icon{width:40px;height:40px;flex:none;display:grid;place-items:center;background:#edf2ff;color:#526ce2;border-radius:13px}.approval-modal-title-wrap h2{font-size:18px;line-height:1.25;margin:0;font-weight:800}.approval-modal-title-wrap p{margin:4px 0 0;color:#8591a3;font-size:13px}.approval-icon-button{width:34px;height:34px;display:grid;place-items:center;background:transparent;border:0;border-radius:9px;color:#79869a;cursor:pointer}.approval-icon-button:hover{background:#f2f4f8}.approval-modal-body{overflow:auto;padding:18px 22px;display:grid;gap:20px}.approval-meta-row{display:flex;align-items:center;flex-wrap:wrap;gap:9px 15px;font-size:12px;color:#7c899d}.approval-meta-row strong{color:#40506a}.approval-meta-row small{color:#9aa5b4}.approval-status{padding:5px 9px;border-radius:999px;background:#fff7e8;color:#a66b16;font-size:11px;font-weight:800;text-transform:uppercase;letter-spacing:.6px}.approval-status[data-status="approved"]{background:#eaf8f0;color:#278558}.approval-status[data-status="rejected"]{background:#fff0ef;color:#bf514d}.approval-section{display:grid;gap:10px}.approval-section h3{font-size:13px;margin:0;color:#65748a;text-transform:uppercase;letter-spacing:.8px}.approval-original-image{max-height:240px;display:grid;place-items:center;background:#f7f9fc;border:1px solid #e8edf4;border-radius:13px;overflow:hidden}.approval-original-image img{max-height:240px;max-width:100%;object-fit:contain}.approval-generated-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}.approval-generated-grid figure{margin:0;min-width:0;border:1px solid #e8edf4;border-radius:11px;overflow:hidden;background:#fafbfd}.approval-generated-grid img{width:100%;height:150px;object-fit:contain;display:block;background:#f5f7fa}.approval-generated-grid figcaption{padding:7px 9px;color:#65748a;font-size:12px;text-transform:capitalize}.approval-facts{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}.approval-facts>div{display:grid;gap:5px;padding:11px;border:1px solid #e9edf3;border-radius:10px;background:#fafbfd}.approval-facts small{font-size:11px;color:#8793a6}.approval-facts strong{font-size:14px;color:#2e3c52}.approval-color-value{display:flex;align-items:center;gap:7px}.approval-color-value i{width:13px;height:13px;border-radius:50%;border:1px solid #cbd2dc}.approval-analysis-list{display:grid;gap:8px}.approval-analysis-list article{display:grid;gap:5px;padding:10px 12px;border:1px solid #e9edf3;border-radius:9px;background:#fafbfd}.approval-analysis-list strong{font-size:12px;color:#65748a;text-transform:capitalize}.approval-analysis-list pre{white-space:pre-wrap;overflow-wrap:anywhere;margin:0;color:#485870;font:13px/1.65 Inter,ui-sans-serif,system-ui,sans-serif}.approval-description{white-space:pre-wrap;line-height:1.75;font-size:14px;color:#526078;margin:0;padding:13px;border:1px solid #e9edf3;border-radius:10px;background:#fafbfd}.approval-error{margin:0;padding:10px 12px;border:1px solid #f1caca;border-radius:9px;background:#fff5f4;color:#b34c4b;font-size:13px}.approval-load-error{margin:18px 22px}.approval-success{display:flex;align-items:center;gap:8px;margin:0;padding:11px 12px;border-radius:9px;background:#edf8f1;color:#26774e;font-size:14px}.approval-state{min-height:220px;display:flex;align-items:center;justify-content:center;gap:9px;color:#7f8ba0;font-size:14px}.approval-spin{animation:approval-spin .9s linear infinite}@keyframes approval-spin{to{transform:rotate(360deg)}}.approval-modal-footer{display:flex;justify-content:flex-end;gap:9px;padding:15px 22px;border-top:1px solid #e9edf3;background:#fbfcfe}.approval-modal-footer button,.approval-decline-form button{min-height:38px;display:inline-flex;align-items:center;justify-content:center;gap:7px;padding:0 13px;border-radius:9px;font-size:13px;font-weight:750;cursor:pointer}.approval-confirm-button{border:1px solid #4466dc;background:#4e70e8;color:#fff}.approval-confirm-button:hover{background:#3f60d3}.approval-danger-button{border:1px solid #f0d2d1;background:#fff5f4;color:#b94e4e}.approval-danger-button:hover{background:#ffedeb}.approval-secondary-button{border:1px solid #e1e6ed;background:#fff;color:#647188}.approval-modal-footer button:disabled,.approval-decline-form button:disabled{opacity:.55;cursor:not-allowed}.approval-decline-form{display:grid;gap:9px;padding:13px;border:1px solid #f0d7d5;border-radius:11px;background:#fffafa}.approval-decline-form label{font-size:13px;font-weight:750;color:#6e5360}.approval-decline-form textarea{width:100%;resize:vertical;min-height:74px;padding:10px;border:1px solid #e3d7d8;border-radius:8px;font:inherit;font-size:13px;color:#37465d;outline:none}.approval-decline-form textarea:focus{border-color:#d18a87;box-shadow:0 0 0 3px #d18a871c}.approval-decline-form>div{display:flex;justify-content:flex-end;gap:8px}@media(max-width:600px){.approval-modal-backdrop{padding:9px}.approval-modal{max-height:96vh;border-radius:15px}.approval-modal-header{padding:14px}.approval-modal-body{padding:14px;gap:15px}.approval-generated-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.approval-generated-grid figure:first-child{grid-column:1/-1}.approval-generated-grid img{height:125px}.approval-facts{grid-template-columns:1fr}.approval-modal-footer{padding:12px}.approval-modal-footer button{flex:1;padding:0 8px;font-size:12px}}
</style>
