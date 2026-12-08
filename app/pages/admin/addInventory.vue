<script setup lang="ts">
/**
 * Add inventory (Admin/Dev): the same catalogue as /admin/products plus the write actions — add a product
 * with its variants, edit it, restock variants, receive stock at a merchant and delete. Which modal is open lives
 * in the Pinia store `stores/inventory.ts` and, like everything typed in it, survives a refresh (auto-save).
 */
import { computed, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { PackageCheck, PackagePlus, Pencil, RefreshCcw, Trash2 } from '@lucide/vue'
import AdminShell from '~/components/AdminShell.vue'
import ProductCatalogList from '~/components/ProductCatalogList.vue'
import ProductInventoryModal from '~/components/ProductInventoryModal.vue'
import MerchantStockModal from '~/components/MerchantStockModal.vue'
import { useAdminApi, type AdminProduct } from '~/composables/useAdminApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useAutosave } from '~/composables/useAutosave'
import { useCurrentUser } from '~/composables/useCurrentUser'
import { useInventoryStore } from '~/stores/inventory'
import { canManageInventory } from '~/utils/access'

useSeoMeta({ title: 'Add inventory — CatalogAI', description: 'Add products with their variants, merchant SKUs and photos.' })

const api = useAdminApi()
const { t, intlLocale } = useAppPreferences()
const currentUser = useCurrentUser()
const inventory = useInventoryStore()
const { panel, notice } = storeToRefs(inventory)
const list = ref<InstanceType<typeof ProductCatalogList> | null>(null)
const canManage = computed(() => canManageInventory(currentUser.role.value))
const pageError = ref('')

const panelDraft = useAutosave('addInventory.panel', () => panel.value, saved => inventory.restore(saved))

const open = (kind: 'edit' | 'stock' | 'restock', product: AdminProduct) => inventory.open({ kind, product })
/** Close the modal and record that at once, so a refresh right after a submit does not reopen it. */
function closePanel() {
  inventory.close()
  void panelDraft.flush()
}

async function onSaved(product: AdminProduct, created: boolean) {
  closePanel()
  inventory.announce(t(created ? 'invCreated' : 'invUpdated').replace('{name}', product.name))
  await list.value?.reload(product.id)
}

/** "This product already exists": edit it (and add variants there) instead of adding it twice. */
const openExisting = (product: AdminProduct) => inventory.open({ kind: 'edit', product })

async function onStocked(product: AdminProduct) {
  closePanel()
  list.value?.replaceProduct(product)
  await list.value?.refreshInventory(product.id)
  inventory.announce(t('invStocked').replace('{name}', product.name))
}

function onRestocked(product: AdminProduct, count: number) {
  closePanel()
  list.value?.replaceProduct(product)
  inventory.announce(t('restockDone').replace('{count}', count.toLocaleString(intlLocale.value)))
}

async function removeProduct(product: AdminProduct) {
  if (!window.confirm(t('confirmDeleteProduct').replace('{name}', product.name))) return
  pageError.value = ''
  try {
    await api.deleteProduct(product.id)
    await list.value?.reload()
  } catch (cause) {
    pageError.value = cause instanceof Error ? cause.message : t('invDeleteFailed')
  }
}

onMounted(() => { currentUser.load().catch(() => undefined) })
</script>

<template>
  <AdminShell active="add-inventory" :title="t('addInventory')" :subtitle="t('addInventorySubtitle')">
    <p v-if="notice" class="page-notice" role="status">{{ notice }}</p>
    <p v-if="pageError" class="page-error" role="alert">{{ pageError }}</p>

    <ProductCatalogList ref="list" draft-key="addInventory.filters" :hint="t('addInventoryHint')">
      <template #overview-actions>
        <button v-if="canManage" type="button" class="add-product-button" @click="inventory.open({ kind: 'add' })">
          <PackagePlus :size="15" />{{ t('addProduct') }}
        </button>
      </template>

      <template #product-actions="{ product }">
        <template v-if="canManage">
          <button type="button" class="product-edit-button" @click="open('edit', product)">
            <Pencil :size="14" />{{ t('editProductAction') }}
          </button>
          <button
            v-if="product.product_props.length"
            type="button"
            class="product-restock-button"
            :title="t('restockHint')"
            @click="open('restock', product)"
          >
            <RefreshCcw :size="14" />{{ t('restockAction') }}
          </button>
          <button type="button" class="product-delete-button" @click="removeProduct(product)">
            <Trash2 :size="14" />{{ t('deleteProductAction') }}
          </button>
        </template>
      </template>

      <template #inventory-actions="{ product }">
        <button v-if="canManage && product.product_props.length" type="button" class="product-edit-button" @click="open('stock', product)">
          <PackageCheck :size="14" />{{ t('stockAtMerchant') }}
        </button>
      </template>
    </ProductCatalogList>

    <template v-if="canManage && panel">
      <ProductInventoryModal v-if="panel.kind === 'add'" @close="closePanel" @saved="onSaved" @open-existing="openExisting" />
      <ProductInventoryModal
        v-else-if="panel.kind === 'edit'"
        :key="panel.product.id"
        :product="panel.product"
        @close="closePanel"
        @saved="onSaved"
        @open-existing="openExisting"
      />
      <MerchantStockModal v-else-if="panel.kind === 'stock'" :product="panel.product" @close="closePanel" @stocked="onStocked" />
      <LazyRestockBatchesModal v-else :product="panel.product" @close="closePanel" @restocked="onRestocked" />
    </template>
  </AdminShell>
</template>

<style scoped>
.page-notice,
.page-error {
  margin: 0 0 14px;
  padding: 10px 14px;
  border-radius: var(--radius-sm);
  font-size: 13.5px;
  animation: premium-pop var(--dur-base) var(--ease-out);
}

.page-notice {
  background: var(--success-soft);
  color: var(--success);
}

.page-error {
  background: var(--danger-soft);
  color: var(--danger);
}

.product-restock-button {
  border: 1px solid var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent-text);
}

.add-product-button,
.product-edit-button,
.product-restock-button,
.product-delete-button {
  height: 34px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  border: 1px solid var(--accent-border);
  background: var(--panel-2);
  color: var(--accent-text);
  padding: 0 11px;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 800;
  cursor: pointer;
}

.add-product-button:hover,
.product-edit-button:hover {
  background: var(--accent-soft);
}

.product-delete-button {
  border-color: color-mix(in srgb, var(--danger) 30%, var(--panel));
  background: var(--panel-2);
  color: var(--danger);
}

.product-delete-button:hover {
  background: var(--danger-soft);
}

</style>
