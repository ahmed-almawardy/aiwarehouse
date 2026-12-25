<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useAppPreferences } from '../../composables/useAppPreferences'
import type { EntityAutocompleteItem } from '../../types/catalog'
import OptionPhoto from './OptionPhoto.vue'

type CreateOptionHandler = (
  name: string
) => Promise<EntityAutocompleteItem>

const props = withDefaults(defineProps<{
  items: EntityAutocompleteItem[]
  placeholder?: string
  disabled?: boolean
  allowCreate?: boolean
  createOption?: CreateOptionHandler
  maxlength?: number
  /** Label of the create option; `{name}` is replaced by the typed text. */
  createLabel?: string
}>(), {
  items: () => [],
  placeholder: 'Search or enter a new value...',
  disabled: false,
  allowCreate: false,
  maxlength: 160
})

// A class goes on the wrapper; every other attribute (id, aria-invalid, ui...) goes on the input menu.
defineOptions({ inheritAttrs: false })

const emit = defineEmits<{
  select: [item: EntityAutocompleteItem]
  create: [item: EntityAutocompleteItem]
}>()

// Display text.
const model = defineModel<string>({ default: '' })

// Separate selected database ID.
const selectedId = defineModel<string | null>('selectedId', {
  default: null
})

const { t } = useAppPreferences()
/** The list closes when a new name is added and when the input is left (Tab, Enter): by itself it would stay over the next
 *  fields. Pressing one of its options moves the focus into the list first, so that is not leaving. */
const open = ref(false)
function onBlur(event: FocusEvent) {
  if (!(event.relatedTarget as Element | null)?.closest('[role="listbox"]')) open.value = false
}
const creating = ref(false)
const createError = ref('')

const canCreate = computed(() =>
  props.allowCreate &&
  typeof props.createOption === 'function' &&
  !props.disabled &&
  !creating.value
)

function normalize(value: string): string {
  return value.trim().toLocaleLowerCase()
}

/**
 * Update the selected ID whenever the text changes.
 *
 * Exact name match: keep/set the corresponding ID.
 * Partial match or unknown text: clear the ID.
 */
function synchronizeSelectedId(value: string) {
  const name = normalize(value)

  if (!name) {
    selectedId.value = null
    return
  }

  const existing = props.items.find(
    item => normalize(item.label) === name
  )

  selectedId.value = existing?.id ?? null
}

watch(model, (value) => {
  createError.value = ''
  synchronizeSelectedId(value)
})

watch(
  () => props.items,
  () => {
    synchronizeSelectedId(model.value)
  },
  { deep: true }
)

/**
 * Preserve the existing UInputMenu autocomplete behavior.
 *
 * Each item gets its own selection callback so we can capture
 * the merchant ID when the user selects that merchant.
 */
const menuItems = computed(() =>
  props.items.map(item => ({
    ...item,

    onSelect: () => {
      model.value = item.label
      selectedId.value = item.id
      createError.value = ''

      emit('select', item)
    }
  }))
)

/** Photos show once any of the items has one: the others then get a picture sign, so the names stay in line. */
const withPhotos = computed(() => props.items.some(item => item.photo))
const chosenPhoto = computed(() => props.items.find(item => normalize(item.label) === normalize(model.value))?.photo)

/**
 * Keep the input value as a string and enforce maxlength.
 */
const inputValue = computed({
  get: () => model.value,

  set: (value: string) => {
    model.value = value.slice(0, props.maxlength)
  }
})

/**
 * Called when the user chooses the Create option.
 *
 * The parent creates the merchant through its API and returns
 * the newly created merchant's ID and display name.
 */
async function handleCreate(value: string) {
  const name = value.trim()

  if (!name || !canCreate.value || creating.value) {
    return
  }

  open.value = false

  const existing = props.items.find(
    item => normalize(item.label) === normalize(name)
  )

  if (existing) {
    model.value = existing.label
    selectedId.value = existing.id
    emit('select', existing)
    return
  }

  const createOption = props.createOption

  if (!createOption) return

  creating.value = true
  createError.value = ''

  try {
    const created = await createOption(name)

    if (!created?.id || !created.label) {
      console.warn('[AI Warehouse] the created item came back without an id and name', created)
      throw new Error(t('autocompleteCreateFailed'))
    }

    model.value = created.label
    selectedId.value = created.id

    emit('create', created)
  } catch (cause) {
    selectedId.value = null

    createError.value = cause instanceof Error
      ? cause.message
      : t('autocompleteCreateFailed')
  } finally {
    creating.value = false
  }
}
</script>

<template>
  <!-- The arrow leaves the focus in the input: leaving it would close the list the arrow is about to open or close. -->
  <div :class="['entity-autocomplete', $attrs.class]" @mousedown="($event.target as Element).closest('button') && $event.preventDefault()">
    <UInputMenu
      v-bind="{ ...$attrs, class: 'w-full' }"
      :ui="withPhotos ? { item: 'items-center', ...(chosenPhoto ? { base: 'ps-12', leading: 'ps-1.5' } : {}) } : undefined"
      v-model="inputValue"
      v-model:open="open"
      :items="menuItems"
      label-key="label"
      description-key="description"
      value-key="label"
      mode="autocomplete"
      :create-item="
        canCreate
          ? { when: 'always', position: 'bottom' }
          : false
      "
      :disabled="disabled || creating"
      :placeholder="placeholder"
      autocomplete="off"
      @blur="onBlur"
      @create="handleCreate"
    >
      <template v-if="chosenPhoto" #leading><OptionPhoto :src="chosenPhoto" /></template>
      <template v-if="withPhotos" #item-leading="{ item }"><OptionPhoto :src="item.photo" /></template>
      <template #empty="{ searchTerm }">
        {{ searchTerm ? t('autocompleteNoMatches') : t('autocompleteEmpty') }}
      </template>

      <template #create-item-label="{ item }">
        {{ (createLabel || t('autocompleteCreate')).replace('{name}', String(item)) }}
      </template>
    </UInputMenu>

    <small
      v-if="creating"
      class="entity-autocomplete-status"
      role="status"
    >
      {{ t('autocompleteCreating') }}
    </small>

    <small
      v-if="createError"
      class="entity-autocomplete-error"
      role="alert"
    >
      {{ createError }}
    </small>
  </div>
</template>

<style scoped>
.entity-autocomplete {
  width: 100%;
}

.entity-autocomplete-status {
  display: block;
  margin-top: 5px;
  color: var(--muted);
  font-size: 12.5px;
}

.entity-autocomplete-error {
  display: block;
  margin-top: 5px;
  color: var(--danger);
  font-size: 13px;
}
</style>