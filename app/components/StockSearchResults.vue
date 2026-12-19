<script setup lang="ts">
/**
 * Stock In / Stock Out: the stock rows that match the search, each one a standalone element (photo, product, colour,
 * received date, merchant, quantity, price and the page's action) so a stock is found without opening its product and
 * variant. The block can be folded away.
 */
import { computed, ref } from 'vue'
import { ChevronDown, ImageOff, LoaderCircle, PackageMinus, PackageOpen } from '@lucide/vue'
import MiniPager from './common/MiniPager.vue'
import { useAdminApi, type MerchantReceipt } from '~/composables/useAdminApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { variantLabel } from '~/utils/variantLabel'

const props = defineProps<{
  rows: MerchantReceipt[]; total: number; page: number; pages: number; loading: boolean
  /** `in`: Add stock · `out`: Withdraw */
  mode: 'in' | 'out'
  /** Whether the action works on this row now (its product has loaded, something is left to withdraw). */
  canAct: (row: MerchantReceipt) => boolean
  highlightId?: string | null
}>()
const emit = defineEmits<{ 'update:page': [page: number]; act: [row: MerchantReceipt] }>()

const api = useAdminApi()
const { t, intlLocale } = useAppPreferences()
const open = ref(true)
const typeLabel = { initial: 'receiptInitial', stock_in: 'receiptStockIn', adjustment: 'receiptAdjustment' } as const
const number = (value: number) => value.toLocaleString(intlLocale.value)
const signed = (value: number) => (value > 0 ? '+' : '') + number(value)
const photo = (row: MerchantReceipt) => (row.photo_url ? api.apiUrl(row.photo_url) : '')
const actionLabel = computed(() => (props.mode === 'out' ? t('withdraw') : t('addStock')))
const actionTitle = computed(() => (props.mode === 'out' ? t('withdrawRow') : t('addStockTitle')))
function date(value?: string | null) {
  return value ? new Intl.DateTimeFormat(intlLocale.value, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value)) : '—'
}
function money(value: string | number, currency = 'EGP') {
  const amount = Number(value)
  if (!Number.isFinite(amount)) return `${value} ${currency}`
  try { return new Intl.NumberFormat(intlLocale.value, { style: 'currency', currency }).format(amount) } catch { return `${amount.toFixed(2)} ${currency}` }
}
</script>

<template>
  <section class="sh-card" :aria-label="t('stockSearchResults')">
    <header class="sh-head">
      <button type="button" class="si-toggle" :aria-expanded="open" aria-controls="stock-search-results" :title="t('toggleStockRecords')" @click="open = !open">
        <ChevronDown class="si-chevron" :class="{ up: open }" :size="16" />
        <strong>{{ t('stockSearchResults') }} ({{ number(total) }})</strong>
        <LoaderCircle v-if="loading" class="spin" :size="14" />
      </button>
      <MiniPager v-if="open" class="so-pager-inline" :page="page" :pages="pages" :label="t('stockSearchResults')" @update:page="emit('update:page', $event)" />
    </header>
    <CollapseTransition>
      <div v-show="open" id="stock-search-results" class="si-collapse-inner">
        <ol class="sh-list" :class="{ busy: loading }">
          <li v-for="row in rows" :key="row.id" class="sh-row" :class="{ fresh: row.id === highlightId }">
            <span class="so-thumb small" :class="{ fallback: !row.photo_url }">
              <img v-if="photo(row)" v-lightbox :title="t('lightboxHint')" :src="photo(row)" :alt="row.color_name || row.product_name" loading="lazy">
              <ImageOff v-else :size="15" />
            </span>
            <span class="sh-product">
              <strong dir="auto">{{ row.product_name }}</strong>
              <small><span class="so-color"><i :style="{ backgroundColor: row.color_hex || 'transparent' }" /><bdi>{{ variantLabel(row) || '—' }}</bdi></span><template v-if="row.brand"> · <bdi>{{ row.brand }}</bdi></template></small>
            </span>
            <span class="si-stock-date"><time :datetime="row.received_at || undefined">{{ date(row.received_at) }}</time><small v-if="row.received_by" dir="ltr">{{ row.received_by }}</small></span>
            <small class="si-type" :class="row.receipt_type">{{ t(typeLabel[row.receipt_type]) }}</small>
            <span class="si-stock-merchant"><bdi>{{ row.merchant_name || '—' }}</bdi><code v-if="row.sku" dir="ltr">{{ row.sku }}</code></span>
            <span v-if="mode === 'out'" class="si-qty"><b>{{ number(row.remaining_quantity) }}</b><small v-if="row.remaining_quantity < row.quantity">{{ t('rowOfReceived').replace('{count}', number(row.quantity)) }}</small></span>
            <span v-else class="si-qty"><b dir="ltr">{{ signed(row.quantity) }}</b><small v-if="row.remaining_quantity < row.quantity">{{ t('rowLeft').replace('{count}', number(row.remaining_quantity)) }}</small></span>
            <span class="sh-price">× {{ money(row.unit_price, row.currency) }}</span>
            <span class="so-action">
              <button type="button" class="so-withdraw small" :disabled="!canAct(row)" :title="actionTitle" @click="emit('act', row)">
                <PackageMinus v-if="mode === 'out'" :size="14" /><PackageOpen v-else :size="14" />{{ actionLabel }}
              </button>
            </span>
          </li>
        </ol>
      </div>
    </CollapseTransition>
  </section>
</template>

<style scoped src="../assets/css/stock-browser.css"></style>
