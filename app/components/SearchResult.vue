<script setup lang="ts">
import { computed } from 'vue'
import { ArrowDown, CheckCircle2, Barcode, Sparkles, Download, FileText, FileSpreadsheet, ChartColumn, CalendarDays, ShieldCheck } from '@lucide/vue'
import type { SearchResponse } from '../types/catalog'
import { resolveMediaUrl } from '../utils/media'
import { useCatalogApi } from '../composables/useCatalogApi'
import { useAppPreferences } from '../composables/useAppPreferences'

const props = defineProps<{ response: SearchResponse }>()
const { apiUrl } = useCatalogApi()
const { t, intlLocale } = useAppPreferences()

const data = computed(() => props.response.result ?? props.response)
const resultType = computed(() => data.value.type || '')
const generatedImages = computed(() => data.value.images ?? [])
const generatedDescription = computed(() => {
  const value = data.value.description as unknown
  if (value && typeof value === 'object') {
    const record = value as Record<string, unknown>
    const arabic = typeof record.description_ar === 'string' ? record.description_ar : ''
    const english = typeof record.description_en === 'string' ? record.description_en : ''
    return arabic || english ? { arabic, english } : null
  }
  if (typeof value === 'string') {
    const arHeader = 'الوصف بالعربية:\n'
    const enHeader = '\n\nEnglish description:\n'
    if (value.startsWith(arHeader) && value.includes(enHeader)) {
      const [arabic, english] = value.slice(arHeader.length).split(enHeader, 2)
      return { arabic: arabic || '', english: english || '' }
    }
  }
  return null
})
const matchedImage = computed(() => resolveMediaUrl(data.value.image, apiUrl))
const matchThreshold = computed(() => data.value.match_threshold_percent)
const reportChartRows = computed(() => data.value.chart_data ?? [])
const reportMaxValue = computed(() => Math.max(1, ...reportChartRows.value.map(item => item.count)))
</script>

<template>
  <section v-if="resultType === 'product_activity_report'" class="activity-report-card">
    <header class="activity-report-heading">
      <div class="activity-report-icon"><ChartColumn :size="18" /></div>
      <div><strong>{{ t('reportTitle') }}</strong><span>{{ data.period_label }} · {{ data.timezone }}</span></div>
      <small>{{ Number(data.event_count || 0).toLocaleString(intlLocale) }} {{ t('events') }}</small>
    </header>
    <div class="activity-report-metrics">
      <article v-for="item in reportChartRows" :key="item.key" class="activity-report-metric">
        <div><span>{{ item.label }}</span><strong>{{ item.count.toLocaleString() }}</strong></div>
        <div class="activity-report-track"><span :style="{ width: `${item.count / reportMaxValue * 100}%` }" /></div>
      </article>
    </div>
    <div class="activity-report-downloads">
      <a v-if="data.downloads?.pdf" :href="apiUrl(data.downloads.pdf)" download><FileText :size="15" /> {{ t('downloadPdf') }}</a>
      <a v-if="data.downloads?.excel" :href="apiUrl(data.downloads.excel)" download><FileSpreadsheet :size="15" /> {{ t('downloadExcel') }}</a>
      <a v-if="data.downloads?.chart" :href="apiUrl(data.downloads.chart)" download><Download :size="15" /> {{ t('downloadChart') }}</a>
    </div>
    <a v-if="data.downloads?.chart" class="activity-report-chart-preview" :href="apiUrl(data.downloads.chart)" target="_blank" rel="noreferrer">
      <img :src="apiUrl(data.downloads.chart)" :alt="t('reportTitle')" loading="lazy">
    </a>
    <p v-if="data.truncated" class="activity-report-note">{{ t('reportPreviewLimit') }}</p>
    <div v-if="data.events_preview?.length" class="activity-report-recent">
      <strong>{{ t('reportRecentChanges') }}</strong>
      <div v-for="event in data.events_preview" :key="event.id"><span>{{ event.product_name }} · {{ event.event_label }}</span><small>{{ event.created_at ? new Date(event.created_at).toLocaleString() : '' }}</small></div>
    </div>
  </section>

  <section v-else-if="resultType === 'report_request_clarification' || resultType === 'report_permission_denied'" class="database-answer-card">
    {{ data.message || t('reportPeriod') }}
  </section>

  <section v-else-if="resultType === 'database_answer'" class="database-answer-card">
    <div class="database-answer-heading">
      <strong>{{ t('databaseAssistantLabel') }} · {{ t(data.role || 'normal') }}</strong>
      <span v-if="data.available_tables?.length">
        {{ data.available_tables.length }} {{ t('availableCatalogTables') }}
      </span>
    </div>
    <small>{{ t('sqlOperationsDisabled') }}.</small>
  </section>

  <div v-else-if="resultType === 'barcode_scan'" class="result-stack">
    <div v-if="!data.results?.length" class="empty-result">{{ t('noBarcodeImage') }}</div>
    <div v-for="(row, index) in data.results || []" :key="`${row.barcode || 'barcode'}-${index}`">
      <template v-if="row.product">
        <div class="result-caption"><CheckCircle2 :size="15" /> {{ t('barcodeFound') }}: {{ row.barcode }}</div>
        <ProductCard :product="row.product" :relation="t('exactMatch')" />
      </template>
      <div v-else class="not-found-card">
        <Barcode :size="18" />
        <div>
          <strong>{{ row.barcode }}</strong>
          <p class="muted small">{{ t('barcodeNotRegistered') }}</p>
        </div>
      </div>
    </div>
  </div>

  <section v-else-if="resultType === 'product_prop_created' && data.product" class="batch-created-result">
    <div class="result-caption"><CheckCircle2 :size="15" /> {{ t('batchCreatedOnExistingProduct') }}</div>
    <ProductCard :product="data.product" :relation="t('existingProduct')" />
    <div v-if="data.product_prop" class="batch-created-summary">
      <span class="batch-created-swatch" :style="{ backgroundColor: data.product_prop.color_hex || '#808080' }" />
      <strong>{{ data.product_prop.color_name }}</strong>
      <span>{{ Number(data.product_prop.price).toLocaleString(intlLocale, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) }} {{ data.product_prop.currency }}</span>
      <span>{{ data.product_prop.quantity }} {{ t('units') }}</span>
    </div>
  </section>

  <section v-else-if="resultType === 'product_batch_pending'" class="database-answer-card">
    {{ data.message || t('productBatchNeedsDetails') }}
  </section>

  <section v-else-if="resultType === 'product_approval_decision'" class="approval-chat-result" :data-status="data.approval_status">
    <header><ShieldCheck :size="17" /><strong>{{ data.approval_status === 'approved' ? t('productApprovalAccepted') : t('productApprovalDeclined') }}</strong></header>
    <p v-if="data.reason">{{ t('productApprovalReason') }}: {{ data.reason }}</p>
  </section>

  <section v-else-if="resultType === 'product_approval_pending' || resultType === 'product_approval_unavailable'" class="approval-chat-result" :data-status="resultType">
    <header><ShieldCheck :size="17" /><strong>{{ resultType === 'product_approval_pending' ? t('productApprovalPending') : t('productApprovalUnavailable') }}</strong></header>
    <p>{{ data.message || '' }}</p>
    <div v-if="generatedImages.length" class="approval-chat-images">
      <a v-for="(item, index) in generatedImages" :key="`${item.variant || 'image'}-${index}`" :href="resolveMediaUrl(item.url || item.path, apiUrl)" target="_blank" rel="noreferrer">
        <img v-if="resolveMediaUrl(item.url || item.path, apiUrl)" :src="resolveMediaUrl(item.url || item.path, apiUrl)" :alt="item.variant || `Generated image ${index + 1}`" loading="lazy">
        <span>{{ item.variant || `Image ${index + 1}` }}</span>
      </a>
    </div>
  </section>

  <ProductCard
    v-else-if="resultType === 'barcode_match' && data.product"
    :product="data.product"
    :relation="t('exactMatch')"
  />

  <div v-else-if="resultType === 'dev_product_search'" class="result-stack">
    <div class="result-caption"><CheckCircle2 :size="15" /> {{ t('productSearchResults') }}: {{ data.products?.length ?? 0 }} {{ t('foundProductCount') }}</div>
    <p v-if="!data.products?.length" class="empty-result">{{ t('noProducts') }}</p>
    <ProductCard v-for="(product, index) in data.products || []" :key="product.id || product.product_id || index" :product="product" :relation="product.relation || data.relation || t('existingProduct')" />
  </div>

  <div v-else-if="resultType === 'image_match' || data.products?.length" class="result-stack">
    <div class="result-caption"><CheckCircle2 :size="15" /> {{ t('matchFound') }}: {{ data.products?.length ?? 0 }} {{ t('foundProductCount') }}<span v-if="typeof matchThreshold === 'number'"> · {{ t('minMatch') }} {{ matchThreshold }}%</span></div>
    <ProductCard v-for="(product, index) in data.products || []" :key="product.id || product.product_id || index" :product="product" :relation="product.relation || data.relation || t('visualMatch')" />
  </div>

  <ProductCard
    v-else-if="resultType === 'existing' && data.product"
    :product="data.product"
    :relation="t('existingProduct')"
  />

  <div v-else-if="resultType === 'existing' && matchedImage" class="generated-grid">
    <a :href="matchedImage" target="_blank" rel="noreferrer" class="generated-tile">
      <img :src="matchedImage" alt="Matched catalog image" loading="lazy">
      <span>{{ t('openMatchedImage') }}</span>
    </a>
  </div>

  <div v-else-if="resultType === 'generated' || data.images?.length" class="generated-section">
    <div class="result-caption"><Sparkles :size="15" /> {{ t('existingCatalogMatch') }}</div>
    <div v-if="generatedDescription" class="generated-description-bilingual">
      <section v-if="generatedDescription.arabic" lang="ar" dir="rtl">
        <strong>الوصف بالعربية</strong>
        <p>{{ generatedDescription.arabic }}</p>
      </section>
      <section v-if="generatedDescription.english" lang="en" dir="ltr">
        <strong>English description</strong>
        <p>{{ generatedDescription.english }}</p>
      </section>
    </div>
    <p v-else-if="data.description" class="muted small description-note">{{ t('descriptionPrepared') }}</p>
    <div class="generated-grid">
      <a
        v-for="(item, index) in generatedImages"
        :key="`${item.variant || 'variant'}-${index}`"
        :href="resolveMediaUrl(item.url || item.path, apiUrl)"
        target="_blank"
        rel="noreferrer"
        class="generated-tile"
      >
        <img
          v-if="resolveMediaUrl(item.url || item.path, apiUrl)"
          :src="resolveMediaUrl(item.url || item.path, apiUrl)"
          :alt="`${item.variant || `Variant ${index + 1}`} product variation`"
          loading="lazy"
        >
        <span>{{ item.variant || `Variant ${index + 1}` }} <ArrowDown :size="13" /></span>
      </a>
    </div>
  </div>

  <div v-else-if="resultType === 'not_found'" class="empty-result">
    {{ t('noBarcodeProduct') }}
  </div>

  <pre v-else class="raw-result">{{ JSON.stringify(data, null, 2) }}</pre>
</template>

<style scoped>
.batch-created-result{display:grid;gap:8px}.batch-created-summary{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:10px 12px;border:1px solid var(--border-subtle,#dfe6f0);border-radius:10px;background:var(--surface-muted,#f8faff);color:var(--text-primary,#26354d);font-size:13px}.batch-created-swatch{width:13px;height:13px;border:1px solid rgba(0,0,0,.18);border-radius:50%}
.activity-report-card{display:grid;gap:14px;padding:16px;border:1px solid #dfe6f0;border-radius:15px;background:#fff;box-shadow:0 8px 28px rgba(23,42,69,.06);color:#24334b}.activity-report-heading{display:flex;align-items:center;gap:10px}.activity-report-icon{width:37px;height:37px;display:grid;place-items:center;border-radius:11px;color:#476ef0;background:#edf1ff}.activity-report-heading>div:nth-child(2){display:grid;gap:3px;flex:1}.activity-report-heading strong{font-size:15px}.activity-report-heading span{font-size:12px;color:#8290a5}.activity-report-heading>small{font-size:12px;color:#708098;font-weight:700}.activity-report-metrics{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px 14px}.activity-report-metric{display:grid;gap:6px}.activity-report-metric>div:first-child{display:flex;align-items:center;justify-content:space-between;gap:8px}.activity-report-metric span{font-size:12px;color:#75839a}.activity-report-metric strong{font-size:14px;color:#26354d}.activity-report-track{height:6px;border-radius:99px;background:#edf1f6;overflow:hidden}.activity-report-track>span{display:block;height:100%;border-radius:inherit;background:linear-gradient(90deg,#476ef0,#78a0ff)}.activity-report-downloads{display:flex;flex-wrap:wrap;gap:8px}.activity-report-downloads a{display:inline-flex;align-items:center;gap:7px;padding:8px 10px;border:1px solid #dfe6f0;border-radius:9px;background:#f8faff;color:#405baf;text-decoration:none;font-size:12px;font-weight:750}.activity-report-downloads a:hover{border-color:#bdcbfb;background:#eff3ff}.activity-report-chart-preview{display:block;overflow:hidden;border:1px solid #e7ecf3;border-radius:10px;background:#fff}.activity-report-chart-preview img{display:block;width:100%;height:auto}.activity-report-note{margin:0;color:#8995a8;font-size:11px}.activity-report-recent{display:grid;gap:7px}.activity-report-recent>strong{font-size:12px;color:#33425b}.activity-report-recent>div{display:flex;justify-content:space-between;gap:10px;padding-top:7px;border-top:1px solid #eef1f5}.activity-report-recent>div span{font-size:12px;color:#56647a}.activity-report-recent>div small{font-size:11px;color:#98a3b4;white-space:nowrap}@media(max-width:560px){.activity-report-metrics{grid-template-columns:1fr}.activity-report-heading>small{display:none}.activity-report-recent>div{flex-direction:column;gap:3px}}

.approval-chat-result{display:grid;gap:9px;padding:12px;border:1px solid #dce5fb;border-radius:12px;background:#f7f9ff;color:#35445e}.approval-chat-result[data-status="product_approval_unavailable"]{border-color:#f1d8d4;background:#fff8f6}.approval-chat-result header{display:flex;align-items:center;gap:8px;color:#536fe4;font-size:13px}.approval-chat-result[data-status="product_approval_unavailable"] header{color:#b45c52}.approval-chat-result p{margin:0;font-size:13px;line-height:1.6;color:#66748a}.approval-chat-images{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}.approval-chat-images a{min-width:0;overflow:hidden;border:1px solid #e4e9f1;border-radius:9px;background:#fff;color:#68758a;text-decoration:none;font-size:11px}.approval-chat-images img{display:block;width:100%;height:100px;object-fit:contain;background:#f4f6fa}.approval-chat-images span{display:block;padding:6px;text-transform:capitalize}@media(max-width:500px){.approval-chat-images img{height:78px}}
.generated-description-bilingual{display:grid;gap:8px;margin:10px 0}.generated-description-bilingual section{padding:10px 12px;border:1px solid #e5eaf2;border-radius:9px;background:#f8faff}.generated-description-bilingual section[lang="en"]{background:#fbfcfe}.generated-description-bilingual strong{font-size:13px;color:#35445e}.generated-description-bilingual p{margin:5px 0 0;color:#4a5b73;font-size:14px;line-height:1.75;white-space:pre-wrap}
</style>
