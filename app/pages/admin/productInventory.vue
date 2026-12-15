<script setup lang="ts">
/**
 * Product inventory (Admin/Dev, /admin/productInventory): the product catalogue plus the write actions — add a product
 * with its variants, photos and videos, edit it and delete it (stock is added on Stock In, removed on Stock Out). Which modal is open lives
 * in the Pinia store `stores/inventory.ts` and, like everything typed in it, survives a refresh (auto-save).
 * A valid product closes its dialog at once and is saved in the background; if the save fails the dialog reopens.
 * "Send to website" (Add product only) saves the product and sends it to the website as one action with one combined toast.
 * Every save, edit and delete ends with a 5-second toast and an audit line (composables/useActionToast.ts).
 * "Import from link" reads a product from an Amazon, Noon or Jumia link and opens Add product filled in with it
 * (ProductImportDialog); the product is created only when the user saves it there. A store that refuses our server is
 * imported through the person's browser: the "Send to AI Warehouse" bookmark on the product page calls this page.
 */
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { Link2, LoaderCircle, PackageMinus, PackagePlus, Pencil, Trash2 } from '@lucide/vue'
import StockOutOrderDialog from '~/components/StockOutOrderDialog.vue'
import AdminShell from '~/components/AdminShell.vue'
import ProductCatalogList from '~/components/ProductCatalogList.vue'
import ProductImportDialog from '~/components/ProductImportDialog.vue'
import ProductInventoryModal from '~/components/ProductInventoryModal.vue'
import { useAdminApi, type AdminProduct } from '~/composables/useAdminApi'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useActionToast } from '~/composables/useActionToast'
import { useConfirm } from '~/composables/useConfirm'
import { useAutosave } from '~/composables/useAutosave'
import { useCurrentUser } from '~/composables/useCurrentUser'
import { useInventoryStore } from '~/stores/inventory'
import { useMerchantsStore } from '~/stores/merchants'
import { useProductDraftStore, type ImportInfo, type SaveJob } from '~/stores/productDraft'
import type { Draft } from '~/utils/inventoryDraft'
import { canManageInventory } from '~/utils/access'
import { isStoreOrigin, type BrowserJob } from '~/utils/browserImport'

useSeoMeta({ title: 'Product inventory — AI Warehouse', description: 'Add and manage products with their variants, merchant SKUs, photos and videos.' })

const api = useAdminApi()
const { t, intlLocale, locale } = useAppPreferences()
const { confirm } = useConfirm()
const currentUser = useCurrentUser()
const actionToast = useActionToast()
const inventory = useInventoryStore()
const productDraft = useProductDraftStore()
const { panel, saving } = storeToRefs(inventory)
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
  .replace('{name}', new Intl.ListFormat(locale.value, { type: 'conjunction' }).format(saving.value.map(item => item.name))))

// A photo or video deleted inside the open dialog is gone from the server: show it in the list at once.
watch(() => productDraft.ui.mediaChanged, () => { void list.value?.reload() })

const panelDraft = useAutosave('addInventory.panel', () => panel.value, saved => inventory.restore(saved))

const open = (kind: 'edit', product: AdminProduct) => inventory.open({ kind, product })

/** Import from a link: the dialog reads the store page, then Add product opens with what it found. */
const importing = ref(false)
const merchants = useMerchantsStore()
/** "Send to AI Warehouse" (utils/browserImport.ts): the bookmark on a store's product page says hello until it is
 *  answered; the import dialog then reads the product through it. A bookmark that opened this tab adds ?import=browser. */
const browserJob = shallowRef<BrowserJob | null>(null)
const startInBrowser = ref(false)
function onStoreMessage(event: MessageEvent) {
  const data = event.data
  if (!canManage.value || data?.type !== 'aiwh:hello' || !isStoreOrigin(event.origin) || typeof data.url !== 'string' || !event.source) return
  ;(event.source as WindowProxy).postMessage({ type: 'aiwh:ready', text: t('browserImportHelperReading') }, event.origin)
  if (browserJob.value?.run === data.run) return
  browserJob.value = { source: event.source, origin: event.origin, url: data.url, run: String(data.run) }
  importing.value = true
}
watch(importing, open => {
  if (!open) {
    browserJob.value = null
    startInBrowser.value = false
  }
})
async function onImported(draft: Draft, info: ImportInfo) {
  importing.value = false
  await merchants.load(true) // the store's dealer may have just been added
  productDraft.loadImported(draft, info)
  inventory.open({ kind: 'add' })
}
/** Close the modal and record that at once, so a refresh right after a submit does not reopen it. */
function closePanel() {
  inventory.close()
  void panelDraft.flush()
}

/** Save-and-send is one user action, so show one combined toast after both steps finish. */
async function sendToWebsite(product: AdminProduct, createdDetail?: string) {
  try {
    await api.sendProductToWebsite(product.id)
    actionToast.done('sentToWebsite', {
      name: product.name,
      detail: [t('auditCreated'), createdDetail].filter(Boolean).join(' · '),
    })
  } catch (cause) {
    const creationAudit = actionToast.auditLine('created', { detail: createdDetail })
    const reason = cause instanceof Error ? cause.message : undefined
    actionToast.failed(t('invSendToWebsiteFailed'), [creationAudit, reason].filter(Boolean).join(' · '))
  }
}

/** The dialog passed every check: close it now and save it in the background (it reopens if the save fails). */
async function onSubmitted(job: SaveJob) {
  closePanel()
  inventory.track(job)
  try {
    const { product, created } = await productDraft.runSave(job)
    const variants = job.draft.variants.length
    const detail = variants ? t('auditVariantCount').replace('{count}', String(variants)) : undefined
    if (created && job.sendToWebsite) {
      await sendToWebsite(product, detail)
    } else {
      actionToast.done(created ? 'created' : 'updated', { name: product.name, detail })
    }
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
  if (!await confirm({ message: t('confirmDeleteProduct').replace('{name}', product.name) })) return // deleted only after the user confirms
  pageError.value = ''
  try {
    await api.deleteProduct(product.id)
    actionToast.done('deleted', { name: product.name })
    await list.value?.reload()
  } catch (cause) {
    pageError.value = cause instanceof Error ? cause.message : t('invDeleteFailed')
  }
}

const route = useRoute()
onMounted(() => {
  currentUser.load().catch(() => undefined)
  window.addEventListener('message', onStoreMessage)
  if (route.query.import === 'browser') {
    startInBrowser.value = importing.value = true
    void navigateTo({ query: { ...route.query, import: undefined } }, { replace: true })
  }
})
onBeforeUnmount(() => window.removeEventListener('message', onStoreMessage))
</script>

<template>
  <AdminShell active="product-inventory" :title="t('navProductInventory')" :subtitle="t('addInventorySubtitle')">
    <Transition name="notice-fade">
      <p v-if="saving.length" class="page-saving" role="status"><LoaderCircle :size="14" class="page-spin" />{{ savingText }}</p>
    </Transition>
    <p v-if="pageError" class="page-error" role="alert">{{ pageError }}</p>

    <ProductCatalogList ref="list" draft-key="addInventory.filters" :hint="t('addInventoryHint')">
      <template #overview-actions>
        <button v-if="canManage" type="button" class="add-product-button" @click="importing = true">
          <Link2 :size="15" />{{ t('importFromLink') }}
        </button>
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

    <ProductImportDialog v-if="canManage && importing" :browser-job="browserJob" :start-in-browser="startInBrowser" @close="importing = false" @imported="onImported" />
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

.page-error {
  margin: 0 0 14px;
  padding: 10px 14px;
  border-radius: var(--radius-sm);
  font-size: 13.5px;
  animation: premium-pop var(--dur-base) var(--ease-out);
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
