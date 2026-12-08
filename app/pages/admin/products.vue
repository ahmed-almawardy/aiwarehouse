<script setup lang="ts">
/** Products: the catalogue in view-only mode for every role. Products are added and managed on /admin/addInventory. */
import AdminShell from '~/components/AdminShell.vue'
import ProductCatalogList from '~/components/ProductCatalogList.vue'
import { useAppPreferences } from '~/composables/useAppPreferences'

useSeoMeta({
  title: 'Products — AI Warehouse',
  description: 'Review product details, variants, merchant balances, photos and barcodes.'
})

const { t } = useAppPreferences()
</script>

<template>
  <AdminShell active="products" :title="t('products')" :subtitle="t('productsSubtitle')">
    <ProductCatalogList draft-key="products.filters" :hint="t('catalogViewOnly')" />
  </AdminShell>
</template>
