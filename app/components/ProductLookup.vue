<script setup lang="ts">
import { computed, ref } from 'vue'
import { useAppPreferences } from '~/composables/useAppPreferences'
import type { EntityAutocompleteItem } from '~/types/catalog'
import OptionPhoto from './common/OptionPhoto.vue'

const props = defineProps<{
  id: string; title: string; value: string | null; items: EntityAutocompleteItem[]
  disabled: boolean; loading: boolean; error: string
}>()
const emit = defineEmits<{ select: [id: string | null | undefined]; create: [name: string] }>()
const { t } = useAppPreferences()
const search = ref('')
const withPhotos = computed(() => props.items.some(row => row.photo))
const chosenPhoto = computed(() => props.items.find(row => row.id === props.value)?.photo)
const canCreate = computed(() => {
  const name = search.value.trim().toLowerCase()
  return name && !props.items.some(row => row.label.toLowerCase() === name)
})
</script>

<template>
  <div :class="['inv-field', 'entity-autocomplete', { invalid: error }]">
    <label :for="id">{{ title }}</label>
    <UInputMenu :id="id" :model-value="value" :items="items" value-key="id" label-key="label"
      :ui="withPhotos ? { item: 'items-center', ...(chosenPhoto ? { base: 'ps-12', leading: 'ps-1.5' } : {}) } : undefined" clear open-on-click class="w-full" autocomplete="off" :maxlength="160" :aria-invalid="!!error"
      :disabled="disabled" :loading="loading" :placeholder="t('invSearchOrCreate')"
      v-model:search-term="search" :create-item="canCreate ? 'always' : false"
      @update:model-value="emit('select', $event)" @create="emit('create', $event)">
      <template v-if="chosenPhoto" #leading><OptionPhoto :src="chosenPhoto" /></template>
      <template v-if="withPhotos" #item-leading="{ item }"><OptionPhoto :src="item.photo" /></template>
      <template #create-item-label="{ item }">{{ t('invAddOption').replace('{name}', String(item)) }}</template>
      <template #empty>{{ t('invSearchOrCreate') }}</template>
    </UInputMenu>
    <small v-if="error" role="alert" class="inv-error">{{ error }}</small>
  </div>
</template>
