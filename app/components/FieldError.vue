<script setup lang="ts">
import type { FieldErrors } from '../composables/useFieldErrors'

/** What is wrong with a field, in red under it; nothing while it is right (useFieldErrors). */
defineProps<{ errors: Pick<FieldErrors, 'id' | 'message'>; name: string }>()
</script>

<template>
  <small v-if="errors.message(name)" :id="errors.id(name)" class="field-error" role="alert">{{ errors.message(name) }}</small>
</template>
