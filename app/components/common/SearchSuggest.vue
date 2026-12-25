<script setup lang="ts">
import { computed, nextTick, ref, useId, watch } from 'vue'
import { LoaderCircle } from '@lucide/vue'
import { useAppPreferences } from '../../composables/useAppPreferences'
import type { EntityAutocompleteItem } from '../../types/catalog'
import OptionPhoto from './OptionPhoto.vue'

/**
 * The small list under a search bar while someone types: the first of what the page has just found, each with its photo.
 * It asks for nothing itself: `items` are the page's own results, which it loads as the search changes. The page keeps its bar (the
 * slot) and gives the input `v-bind="field"`. Arrows move in the list, Enter picks (or closes it, when none is marked) and Escape
 * closes; so does leaving the bar. `fill`: the chosen name becomes the search.
 */
const props = defineProps<{ items: EntityAutocompleteItem[]; loading: boolean; fill?: boolean }>()
const query = defineModel<string>('query', { required: true })
const emit = defineEmits<{ pick: [item: EntityAutocompleteItem] }>()
const SHOWN = 6
const LONGEST = 160 // what a search takes; a longer name is found by its start

const { t } = useAppPreferences()
const id = useId()
const root = ref<HTMLElement>()
const open = ref(false)
const answered = ref(false) // until the first answer to what is being typed, the page still has what it showed before
const marked = ref(-1)
const shown = computed(() => (answered.value ? props.items.slice(0, SHOWN) : []))
const field = computed(() => ({
  role: 'combobox', autocomplete: 'off', 'aria-autocomplete': 'list' as const, 'aria-expanded': open.value,
  'aria-controls': open.value ? id : undefined, 'aria-activedescendant': open.value && marked.value >= 0 ? `${id}-${marked.value}` : undefined,
}))

watch(() => props.items, () => { answered.value = true; marked.value = -1 })
watch(() => props.loading, loading => { if (!loading) answered.value = true }) // a search that failed says so on the page
watch(query, text => { if (!text.trim()) open.value = false })

function onInput(event: Event) {
  // v-model waits for the whole word on phone keyboards: the search follows every letter.
  const text = (event.target as HTMLInputElement).value
  query.value = text
  if (!text.trim()) { open.value = false; return }
  if (!open.value) answered.value = false
  open.value = true
  marked.value = -1
}
function pick(item: EntityAutocompleteItem) {
  open.value = false
  if (props.fill) query.value = item.label.slice(0, LONGEST)
  emit('pick', item)
}
function onKey(event: KeyboardEvent) {
  if (event.isComposing) return
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    if (!query.value.trim()) return
    event.preventDefault()
    if (!open.value) { open.value = answered.value = true; return }
    const count = shown.value.length
    if (!count) return
    marked.value = event.key === 'ArrowDown' ? (marked.value + 1) % count : (marked.value <= 0 ? count : marked.value) - 1
    void nextTick(() => root.value?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' }))
  } else if (open.value && event.key === 'Enter') {
    event.preventDefault()
    const item = shown.value[marked.value]
    if (item) pick(item)
    else open.value = false
  } else if (open.value && event.key === 'Escape') { // only the list: the browser would empty a search field too
    event.preventDefault()
    event.stopPropagation()
    open.value = false
  }
}
function onLeave(event: FocusEvent) {
  if (!root.value?.contains(event.relatedTarget as Node | null)) open.value = false
}
/** The name in three parts, the middle one what was typed. */
function parts(label: string) {
  const typed = query.value.trim()
  const at = typed ? label.toLowerCase().indexOf(typed.toLowerCase()) : -1
  return at < 0 ? [label, '', ''] : [label.slice(0, at), label.slice(at, at + typed.length), label.slice(at + typed.length)]
}
</script>

<template>
  <div ref="root" class="suggest" @input="onInput" @keydown="onKey" @focusout="onLeave">
    <slot :field="field" />
    <!-- Pressing the list leaves the focus in the bar: leaving it would close the list before the press is over. -->
    <div v-if="open" class="suggest-list" @mousedown.prevent>
      <ul v-if="shown.length" :id="id" role="listbox" :aria-label="t('suggestLabel')">
        <li
          v-for="(item, index) in shown" :id="`${id}-${index}`" :key="item.id" role="option" :aria-selected="index === marked"
          @mousemove="marked = index" @click="pick(item)"
        >
          <OptionPhoto :src="item.photo" />
          <span>
            <strong dir="auto"><template v-for="(part, place) in parts(item.label)" :key="place"><mark v-if="place === 1 && part">{{ part }}</mark><template v-else>{{ part }}</template></template></strong>
            <small v-if="item.description"><template v-for="(part, place) in item.description.split(' · ')" :key="place">{{ place ? ' · ' : '' }}<bdi>{{ part }}</bdi></template></small>
          </span>
        </li>
      </ul>
      <p v-else :id="id" role="status">
        <template v-if="answered">{{ t('autocompleteNoMatches') }}</template>
        <template v-else><LoaderCircle :size="15" class="suggest-wait" />{{ t('searching') }}</template>
      </p>
      <button v-if="shown.length" type="button" tabindex="-1" @click="open = false">{{ t('suggestAll') }}</button>
    </div>
  </div>
</template>

<style scoped>
.suggest { position: relative; display: flex; min-width: 0; }
.suggest > :slotted(*) { flex: 1; min-width: 0; max-width: none; }
.suggest-list {
  position: absolute; z-index: 40; inset-block-start: calc(100% + 6px); inset-inline: 0; max-width: 640px; overflow: hidden; border: 1px solid var(--line-strong);
  border-radius: var(--radius-md); background: var(--panel); box-shadow: var(--shadow); animation: suggest-in var(--dur-fast) var(--ease-out);
}
@keyframes suggest-in { from { opacity: 0; transform: translateY(-4px); } }
.suggest-list ul { display: grid; max-height: min(396px, 56vh); margin: 0; padding: 6px; overflow-y: auto; list-style: none; }
.suggest-list li { --option-photo: 42px; display: flex; align-items: center; gap: 11px; min-width: 0; padding: 7px 9px; border-radius: var(--radius-sm); cursor: pointer; }
.suggest-list li[aria-selected='true'] { background: var(--accent-soft); }
/* A name is as wide as it is, beside its photo: an English one in Arabic starts at its left and is cut at its right. */
.suggest-list li > span:last-child { display: grid; flex: 1; justify-items: start; gap: 2px; min-width: 0; }
.suggest-list :is(strong, small) { display: block; max-width: 100%; overflow: hidden; text-align: start; text-overflow: ellipsis; white-space: nowrap; }
.suggest-list strong { color: var(--text); font-size: 13.5px; font-weight: 600; }
.suggest-list small { color: var(--muted); font-size: 12.5px; }
.suggest-list mark { border-radius: 3px; background: color-mix(in srgb, var(--accent) 24%, transparent); color: inherit; }
.suggest-list p { display: flex; align-items: center; gap: 8px; margin: 0; padding: 14px; font-size: 13.5px; }
.suggest-list button { width: 100%; min-height: 40px; border: 0; border-top: 1px solid var(--line); background: var(--panel-2); color: var(--accent-text); font: inherit; font-size: 13px; font-weight: 700; cursor: pointer; }
.suggest-list button:hover { background: var(--accent-soft); }
.suggest-wait { animation: suggest-spin 1s linear infinite; }
@keyframes suggest-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .suggest-list { animation: none; } }
</style>
