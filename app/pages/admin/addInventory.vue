<script setup lang="ts">
/**
 * Add inventory (Admin/Dev): the same catalogue as /admin/products plus the write actions — add a product
 * with its variants, edit it and delete it (stock is added on Stock In, removed on Stock Out). Which modal is open lives
 * in the Pinia store `stores/inventory.ts` and, like everything typed in it, survives a refresh (auto-save).
 * A valid product closes its dialog at once and is saved in the background; if the save fails the dialog reopens.
 */
import { computed, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { LoaderCircle, PackageMinus, PackagePlus, Pencil, Trash2 } from '@lucide/vue'
import StockOutOrderDialog from '~/components/StockOutOrderDialog.vue'
import AdminShell from '~/components/AdminShell.vue'
import ProductCatalogList from '~/components/ProductCatalogList.vue'
import ProductInventoryModal from '~/components/ProductInventoryModal.vue'
import { useAdminApi, type AdminProduct } from '~/composables/useAdminApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useConfirm } from '~/composables/useConfirm'
import { useAutosave } from '~/composables/useAutosave'
import { useCurrentUser } from '~/composables/useCurrentUser'
import { useInventoryStore } from '~/stores/inventory'
import { useProductDraftStore, type SaveJob } from '~/stores/productDraft'
import { canManageInventory } from '~/utils/access'

useSeoMeta({ title: 'Add inventory — AI Warehouse', description: 'Add products with their variants, merchant SKUs and photos.' })

const api = useAdminApi()
const { confirm } = useConfirm()
const { t, intlLocale } = useAppPreferences()
const currentUser = useCurrentUser()
const inventory = useInventoryStore()
const productDraft = useProductDraftStore()
const { panel, notice, saving } = storeToRefs(inventory)
const list = ref<InstanceType<typeof ProductCatalogList> | null>(null)
const canManage = computed(() => canManageInventory(currentUser.role.value))
/** Prepare to stock-out: the product whose order is open; a product with no units available cannot open it. */
const ordering = ref<AdminProduct | null>(null)
const hasStock = (product: AdminProduct) => product.product_props.some(variant => (variant.unassigned_quantity ?? variant.quantity) > 0)
function onOrdered(product: AdminProduct) {
  ordering.value = null
  if (product) list.value?.replaceProduct(product)
  else void list.value?.reload()
}
const pageError = ref('')

const savingText = computed(() => t('invSavingInBackground')
  .replace('{name}', new Intl.ListFormat(intlLocale.value, { type: 'conjunction' }).format(saving.value.map(item => item.name))))

const panelDraft = useAutosave('addInventory.panel', () => panel.value, saved => inventory.restore(saved))

const open = (kind: 'edit', product: AdminProduct) => inventory.open({ kind, product })
/** Close the modal and record that at once, so a refresh right after a submit does not reopen it. */
function closePanel() {
  inventory.close()
  void panelDraft.flush()
}

/** The dialog passed every check: close it now and save in the background (it reopens if the save fails). */
async function onSubmitted(job: SaveJob) {
  closePanel()
  inventory.track(job)
  try {
    const { product, created } = await productDraft.runSave(job)
    inventory.announce(t(created ? 'invCreated' : 'invUpdated').replace('{name}', product.name))
    await list.value?.reload(product.id)
  } catch (cause) {
    inventory.fail(job, cause)
    if (job.product) await list.value?.reload(job.product.id) // part of an edit may have been saved
  } finally {
    inventory.untrack(job)
  }
}

/** "This product already exists": edit it (and add variants there) instead of adding it twice. */
const openExisting = (product: AdminProduct) => inventory.open({ kind: 'edit', product })

async function removeProduct(product: AdminProduct) {
  if (!await confirm({ message: t('confirmDeleteProduct').replace('{name}', product.name) })) return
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
  <AdminShell active="product-inventory" :title="t('addInventory')" :subtitle="t('addInventorySubtitle')">
    <Transition name="notice-fade">
      <p v-if="saving.length" class="page-saving" role="status"><LoaderCircle :size="14" class="page-spin" />{{ savingText }}</p>
    </Transition>
    <Transition name="notice-fade"><p v-if="notice" class="page-notice" role="status">{{ notice }}</p></Transition>
    <p v-if="pageError" class="page-error" role="alert">{{ pageError }}</p>

    <ProductCatalogList ref="list" draft-key="addInventory.filters" :hint="t('addInventoryHint')">
      <template #overview-actions>
        <button v-if="canManage" type="button" class="add-product-button" @click="inventory.open({ kind: 'add' })">
          <PackagePlus :size="15" />{{ t('addProduct') }}
        </button>
      </template>

      <template #product-actions="{ product }">
        <template v-if="canManage">
          <button
            type="button"
            class="product-edit-button product-order-button"
            :disabled="!hasStock(product)"
            :title="hasStock(product) ? undefined : t('orderNothing')"
            @click="ordering = product"
          >
            <PackageMinus :size="14" />{{ t('orderButton') }}
          </button>
          <button type="button" class="product-edit-button" @click="open('edit', product)">
            <Pencil :size="14" />{{ t('editProductAction') }}
          </button>
          <button type="button" class="product-delete-button" @click="removeProduct(product)">
            <Trash2 :size="14" />{{ t('deleteProductAction') }}
          </button>
        </template>
      </template>
    </ProductCatalogList>

    <StockOutOrderDialog v-if="canManage && ordering" :product="ordering" @close="ordering = null" @done="onOrdered" />
    <template v-if="canManage && panel">
      <ProductInventoryModal v-if="panel.kind === 'add'" @close="closePanel" @submitted="onSubmitted" @open-existing="openExisting" />
      <ProductInventoryModal
        v-else-if="panel.kind === 'edit'"
        :key="panel.product.id"
        :product="panel.product"
        @close="closePanel"
        @submitted="onSubmitted"
        @open-existing="openExisting"
      />
    </template>
  </AdminShell>
</template>

<style scoped>
.page-saving {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  margin: 0 0 14px;
  padding: 8px 12px;
  border-radius: 99px;
  background: var(--accent-soft);
  color: var(--accent-text);
  font-size: 13px;
  font-weight: 700;
  animation: premium-pop var(--dur-base) var(--ease-out);
}

.page-spin { animation: page-spin 1s linear infinite; }
@keyframes page-spin { to { transform: rotate(360deg); } }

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

.add-product-button,
.product-edit-button,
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

.product-order-button:disabled {
  opacity: .5;
  cursor: not-allowed;
}

</style>
