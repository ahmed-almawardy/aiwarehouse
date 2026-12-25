<script setup lang="ts">
import { ref, watch } from 'vue'
import { Image as ImageIcon } from '@lucide/vue'

/** The small photo of a suggestion in a search list (a category, a manufacturer …), or a quiet picture sign in its place. */
const props = defineProps<{ src?: string | null }>()
const broken = ref(false)
watch(() => props.src, () => { broken.value = false })
</script>

<template>
  <span class="option-photo" aria-hidden="true">
    <img v-if="src && !broken" :src="src" alt="" loading="lazy" @error="broken = true"><ImageIcon v-else :size="14" />
  </span>
</template>

<style scoped>
.option-photo { display: inline-grid; place-items: center; flex: none; width: var(--option-photo, 30px); height: var(--option-photo, 30px); overflow: hidden; border: 1px solid var(--line); border-radius: 7px; background: var(--panel-3); color: var(--muted-2); }
.option-photo img { width: 100%; height: 100%; object-fit: cover; }
</style>
