<script setup lang="ts">
import { computed } from 'vue'
import { Barcode, Image as ImageIcon } from '@lucide/vue'
import type { CatalogProduct } from '../types/catalog'
import { resolveMediaUrl } from '../utils/media'
import { useCatalogApi } from '../composables/useCatalogApi'
import { useAppPreferences } from '../composables/useAppPreferences'

const props = defineProps<{
  product: CatalogProduct
  relation?: string
}>()

const { apiUrl } = useCatalogApi()
const { t, intlLocale } = useAppPreferences()

const images = computed(() => {
  const values: Array<{ src: string; label?: string }> = []
  const add = (raw?: string, label?: string) => {
    const src = resolveMediaUrl(raw, apiUrl)
    if (src && !values.some(item => item.src === src)) values.push({ src, label })
  }

  add(props.product.image)
  add(props.product.image_path)
  for (const item of props.product.images ?? []) {
    if (typeof item === 'string') add(item)
    else add(item.url || item.path, item.variant)
  }
  return values
})

const productId = computed(() => props.product.id || props.product.product_id)
const barcodeUrl = computed(() => productId.value
  ? apiUrl(`/api/v1/products/${productId.value}/barcode.svg`)
  : undefined)
const confidence = computed(() => {
  if (typeof props.product.score_percent === 'number') return props.product.score_percent
  const value = props.product.confidence ?? props.product.similarity_score
  return typeof value === 'number' ? (value <= 1 ? value * 100 : value) : undefined
})
const relationLabel = computed(() => (props.relation || props.product.relation || '').replaceAll('_', ' '))
</script>

<template>
  <article class="product-card">
    <div class="product-image-wrap">
      <img
        v-if="images[0]"
        v-lightbox
        :src="images[0].src"
        :alt="product.name || 'Product'"
        class="product-image"
        loading="lazy"
      >
      <div v-else class="product-image-placeholder"><ImageIcon :size="23" /></div>
      <span v-if="relationLabel" class="match-label">{{ relationLabel }}</span>
    </div>
    <div class="product-info">
      <div class="product-title-row">
        <div>
          <h3>{{ product.name || t('catalogProduct') }}</h3>
          <p v-if="product.sku" class="muted small">{{ t('skuLabel') }}: {{ product.sku }}</p>
        </div>
        <span v-if="typeof confidence === 'number'" class="confidence">
          {{ confidence.toFixed(1) }}%
        </span>
      </div>
      <div v-if="product.description_ar || product.description_en" class="product-description-bilingual">
        <section v-if="product.description_ar" lang="ar" dir="rtl">
          <strong>الوصف بالعربية</strong>
          <p>{{ product.description_ar }}</p>
          <ol v-if="product.bullets_ar?.length"><li v-for="(bullet, index) in product.bullets_ar" :key="index">{{ bullet }}</li></ol>
        </section>
        <section v-if="product.description_en" lang="en" dir="ltr">
          <strong>English description</strong>
          <p>{{ product.description_en }}</p>
          <ol v-if="product.bullets_en?.length"><li v-for="(bullet, index) in product.bullets_en" :key="index">{{ bullet }}</li></ol>
        </section>
      </div>
      <div v-if="product.product_props?.length" class="product-prop-list">
        <strong class="product-prop-heading">{{ t('productBatches') }} · {{ product.product_props.length }}</strong>
        <div v-for="batch in product.product_props" :key="batch.id" class="product-prop-row">
          <span class="product-prop-color" :style="{ backgroundColor: batch.color_hex || '#808080' }" />
          <span class="product-prop-name">{{ batch.color_name }}</span>
          <strong>{{ Number(batch.price).toLocaleString(intlLocale, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) }} {{ batch.currency }}</strong>
          <span>{{ batch.quantity }} {{ t('units') }}</span>
        </div>
      </div>
      <div class="product-stock-price">
        <span v-if="product.price !== undefined && product.price !== null">{{ t('productPriceLabel') }}: <strong>{{ Number(product.price).toLocaleString(intlLocale, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) }} {{ product.currency || 'EGP' }}</strong></span>
        <span v-if="product.quantity !== undefined">{{ t('stockLabel') }}: <strong>{{ product.quantity }}</strong></span>
      </div>
      <div class="product-meta">
        <span v-if="product.barcode" class="barcode-value">
          <Barcode :size="14" /> {{ product.barcode }}
        </span>
        <span v-else class="muted small">{{ t('noBarcodeAssigned') }}</span>
        <a v-if="barcodeUrl && product.barcode_format === 'CODE_128'" :href="barcodeUrl" target="_blank" rel="noreferrer" class="text-link">{{ t('viewBarcodeLabel') }}</a>
      </div>
    </div>
  </article>
</template>

<style scoped>
.product-prop-list{display:grid;gap:6px;margin:8px 0;padding:9px;border:1px solid var(--border-subtle,var(--line));border-radius:10px;background:var(--surface-muted,var(--panel));color:var(--text-primary,var(--text))}.product-prop-heading{font-size:13px;color:var(--text-secondary,var(--muted))}.product-prop-row{display:flex;align-items:center;gap:7px;flex-wrap:wrap;font-size:13px;color:var(--text-secondary,var(--muted))}.product-prop-color{width:12px;height:12px;border:1px solid rgba(0,0,0,.18);border-radius:50%;flex:none}.product-prop-name{flex:1;min-width:55px}.product-prop-row strong{color:var(--text-primary,var(--text))}
.product-description-bilingual{display:grid;gap:8px;margin:9px 0;color:var(--text);font-size:16px;font-weight:700;letter-spacing:0;line-height:1.8}.product-description-bilingual section{padding:9px 10px;border:1px solid var(--line);border-radius:9px;background:var(--panel)}.product-description-bilingual section[lang="en"]{background:var(--panel)}.product-description-bilingual strong{display:block;color:var(--text);font-size:13px;margin-bottom:4px}.product-description-bilingual p{margin:0;white-space:pre-wrap}.product-description-bilingual ol{margin:4px 0 0;padding-inline-start:1.6em;list-style:decimal}
</style>
