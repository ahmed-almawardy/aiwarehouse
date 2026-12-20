<script setup lang="ts">
import { computed } from 'vue'
import regions from 'flag-icons/country.json'
import 'flag-icons/css/flag-icons.min.css'
import { useAppPreferences } from '~/composables/useAppPreferences'

const code = defineModel<string | null>({ required: true })
const { t, locale } = useAppPreferences()
const en = new Intl.DisplayNames('en', { type: 'region' })
const ar = new Intl.DisplayNames('ar', { type: 'region' })
const countries = computed(() => regions.filter(region => region.iso).map(region => {
  const id = region.code.toUpperCase()
  const english = en.of(id) || region.name
  const arabic = ar.of(id) || english
  return { id, label: locale.value === 'ar' ? arabic : english, english, arabic, flag: 'fi-' + region.code }
}).sort((a, b) => a.label.localeCompare(b.label, locale.value)))
</script>

<template>
  <UInputMenu
    :model-value="code" class="w-full" :ui="{ base: code ? 'ps-10' : 'ps-2.5' }" clear open-on-click value-key="id" label-key="label"
    :items="countries" :filter-fields="['english', 'arabic', 'id']" :placeholder="t('invCountrySearch')"
    autocomplete="off" @update:model-value="code = $event || null"
  >
    <template #leading><span v-if="code" :class="['fi', 'country-flag', 'fi-' + code.toLowerCase()]" aria-hidden="true" /></template>
    <template #item-leading="{ item }"><span :class="['fi', 'country-flag', item.flag]" aria-hidden="true" /></template>
    <template #empty>{{ t('autocompleteNoMatches') }}</template>
  </UInputMenu>
</template>

<style scoped>
.country-flag { font-size: 15px; border-radius: 2px; box-shadow: 0 0 0 1px var(--line-strong); }
</style>
