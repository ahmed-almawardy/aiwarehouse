<script setup lang="ts">
/** "New" / "Updated": a product or variant a store import saved, until this person opens the product. */
import { useAppPreferences } from '~/composables/useAppPreferences'
import type { BadgeKind } from '~/composables/useStoreImportApi'

defineProps<{ kind: BadgeKind | null }>()
const { t } = useAppPreferences()
</script>

<template>
  <span v-if="kind" :class="['import-badge', kind]" :title="t(kind === 'new' ? 'badgeNewHint' : 'badgeUpdatedHint')">{{ t(kind === 'new' ? 'badgeNew' : 'badgeUpdated') }}</span>
</template>

<style scoped>
.import-badge { display: inline-flex; align-items: center; height: 19px; padding: 0 8px; flex: none; border-radius: 99px; font-size: 11px; font-weight: 800; letter-spacing: .02em; vertical-align: middle; white-space: nowrap; }
.import-badge.new { background: var(--success); color: #fff; box-shadow: 0 0 0 3px color-mix(in srgb, var(--success) 20%, transparent); }
.import-badge.updated { background: var(--info, #3b82f6); color: #fff; box-shadow: 0 0 0 3px color-mix(in srgb, var(--info, #3b82f6) 20%, transparent); }
</style>
