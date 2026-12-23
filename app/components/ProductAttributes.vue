<script setup lang="ts">
/**
 * The product's attributes (Add / Edit product, "Features & Attributes"): any number of "name | value" boxes, kept in the
 * draft until the product is saved. "Add product attribute" opens one long box with a separator a little before its middle:
 * the name, with the names used before as suggestions, then the value, which opens once there is a name. ✓ (or Enter) makes
 * the box read-only, with "Edit" and "Delete"; ✕ (or Escape) gives up what is being typed. After ✓ or Save a side that is
 * wrong is red, from its label to the reason under it.
 *
 * `boxes` is the draft's own list (its rules: utils/features.ts) and `error` the server's message about it, if any.
 */
import { computed, ref } from 'vue'
import { Check, Pencil, Plus, Trash2, X } from '@lucide/vue'
import EntityAutocomplete from './common/EntityAutocomplete.vue'
import type { EntityAutocompleteItem } from '~/types/catalog'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { useRowFocus } from '~/composables/useRowFocus'
import {
  MAX_ATTRIBUTES, MAX_ATTRIBUTE_NAME, MAX_ATTRIBUTE_VALUE, addAttribute, cancelAttribute, confirmAttribute, isEmptyBox, removeAttribute,
  shownErrors, type AttributeBox,
} from '~/utils/features'

const props = defineProps<{ boxes: AttributeBox[]; names: EntityAutocompleteItem[]; error: string }>()
const { t } = useAppPreferences()
const root = ref<HTMLElement | null>(null)
const { show, focus } = useRowFocus(root)

const rows = computed(() => props.boxes.map(box => ({ box, typing: box.typing, errors: shownErrors(props.boxes, box) })))
const placeholderOf = ({ name }: { name: string }) => t(name.trim() ? 'attrValueExample' : 'attrNameFirst')

/** A new name is only a text here: it joins the list of names, and gets its id, when the product is saved. */
const NEW = 'new'
const createName = async (name: string) => ({ id: NEW, label: name })

/** ✓: true once the box is read-only. Otherwise its wrong side turns red and takes the focus. */
function keep(box: AttributeBox): boolean {
  const known = props.names.find(item => item.id === box.typing?.id)
  if (known && box.typing) box.typing.name = known.label // in the letters it was first written in
  const kept = confirmAttribute(props.boxes, box)
  if (!kept) void focus(box.key, '[aria-invalid="true"]')
  return kept
}
function accept(box: AttributeBox) {
  const isNew = !box.name
  if (keep(box)) void (isNew ? focus() : focus(box.key, '.edit'))
}
/** An unfinished box is finished first; an empty one is used again. */
function add() {
  if (!props.boxes.filter(box => box.typing && !isEmptyBox(box)).every(keep)) return
  addAttribute(props.boxes)
  void focus(props.boxes.at(-1)?.key, 'input')
}
function edit(box: AttributeBox) {
  box.typing = { id: box.id, name: box.name, value: box.value }
  void focus(box.key, 'textarea')
}
function cancel(box: AttributeBox) {
  cancelAttribute(props.boxes, box)
  void focus(box.key, '.edit')
}
/** Escape closes the open list of names first. */
function escape(event: KeyboardEvent, box: AttributeBox) {
  if (!box.typing || document.querySelector('[role="listbox"][data-state="open"]')) return
  event.preventDefault()
  cancel(box)
}
/** The second click of a double click does nothing: the next box was under it a moment ago. */
function remove(box: AttributeBox, clicks: number) {
  if (clicks > 1) return
  removeAttribute(props.boxes, box)
  void focus()
}
</script>

<template>
  <div ref="root" class="attributes">
    <p v-if="!boxes.length" class="hint">{{ t('attrHint') }}</p>
    <ul v-else role="list" :aria-label="t('featAttributes')">
      <li
        v-for="{ box, typing, errors } in rows" :key="box.key" :data-key="box.key" :class="['box', { typing, invalid: errors.name || errors.value }]"
        @keydown.esc="escape($event, box)"
      >
        <template v-if="typing">
          <label :for="`attribute-${box.key}`" :class="['name', { wrong: errors.name }]">{{ t('attrName') }}</label>
          <EntityAutocomplete
            :id="`attribute-${box.key}`" v-model="typing.name" :selected-id="typing.id" :class="['side', 'name', { wrong: errors.name }]"
            :items="names" allow-create :create-option="createName" :create-label="t('invAddOption')" :placeholder="t('attrNameExample')"
            :maxlength="MAX_ATTRIBUTE_NAME" :open-on-click="names.length > 0" :ui="{ content: 'min-w-56' }" :aria-invalid="!!errors.name"
            @update:selected-id="typing.id = $event === NEW ? null : $event"
            @select="focus(box.key, 'textarea')" @create="focus(box.key, 'textarea')"
          />
          <small v-if="errors.name" class="inv-error name" role="alert">{{ t(errors.name) }}</small>

          <label :for="`attribute-${box.key}-value`" :class="['value', { wrong: errors.value }]">{{ t('attrValue') }}</label>
          <!-- What the input shows again, unseen, in the same cell: it gives the box its height. -->
          <span :class="['side', 'value', { wrong: errors.value, off: !typing.name.trim() }]" :data-text="typing.value || placeholderOf(typing)">
            <textarea
              :id="`attribute-${box.key}-value`" :value="typing.value" rows="1" :maxlength="MAX_ATTRIBUTE_VALUE" enterkeyhint="done"
              :disabled="!typing.name.trim()" :placeholder="placeholderOf(typing)" :aria-invalid="!!errors.value"
              @input="typing.value = ($event.target as HTMLTextAreaElement).value; show($event.target as Element)" @keydown.enter.prevent="accept(box)"
            />
          </span>
          <small v-if="errors.value" class="inv-error value" role="alert">{{ t(errors.value) }}</small>

          <span class="actions">
            <button type="button" class="ok" :disabled="isEmptyBox(box)" :aria-label="t('attrKeep')" :title="t('attrKeep')" @click="accept(box)">
              <Check :size="17" :stroke-width="2.6" />
            </button>
            <button type="button" :aria-label="t('cancel')" :title="t('cancel')" @click="cancel(box)"><X :size="16" /></button>
          </span>
        </template>
        <template v-else>
          <strong class="side name"><bdi>{{ box.name }}</bdi></strong>
          <span class="side value"><bdi>{{ box.value }}</bdi></span>
          <span class="actions">
            <button type="button" class="edit" :aria-label="`${t('attrEdit')}: ${box.name}`" :title="t('attrEdit')" @click="edit(box)"><Pencil :size="15" /></button>
            <button type="button" class="delete" :aria-label="`${t('attrDelete')}: ${box.name}`" :title="t('attrDelete')" @click="remove(box, $event.detail)"><Trash2 :size="15" /></button>
          </span>
        </template>
      </li>
    </ul>
    <small v-if="error" class="inv-error" role="alert">{{ error }}</small>
    <button type="button" class="add" :disabled="boxes.length >= MAX_ATTRIBUTES" @click="add"><Plus :size="14" />{{ t('attrAdd') }}</button>
  </div>
</template>

<style scoped>
.attributes { --target: 36px; display: grid; justify-items: start; gap: 12px; min-width: 0; }
.attributes ul { display: grid; gap: 10px; width: 100%; margin: 0; padding: 0; list-style: none; }
.hint { margin: 0; color: var(--muted); font-size: 13px; line-height: 1.6; }

/* One long box around the two sides: the labels are over it, the buttons after it, and what is wrong under it. */
.box { display: grid; grid-template-columns: minmax(0, 43fr) minmax(0, 57fr) auto; animation: premium-pop var(--dur-base) var(--ease-out); }
.box::before { content: ''; grid-area: 2 / 1 / 3 / 3; border: 1px solid var(--line); border-radius: var(--radius-sm); background: var(--panel); }
.box.typing::before { border-color: var(--line-strong); background: var(--input-bg); }
.box.typing:focus-within::before { border-color: var(--accent); box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 18%, transparent); }
.box.invalid:focus-within::before { box-shadow: 0 0 0 4px color-mix(in srgb, var(--danger) 18%, transparent); }
.box, .add { scroll-margin-block: 12px; }
.box.typing { scroll-margin-bottom: 60px; } /* "Add product attribute" shows under it */

.name { grid-column: 1; }
.value { grid-column: 2; }
.box > label { grid-row: 1; padding: 0 12px 6px; color: var(--muted); font-size: 13px; font-weight: 650; }
html[data-theme] .box > label.wrong { color: var(--danger) !important; } /* the theme makes every label muted that way */
.side { grid-row: 2; min-width: 0; color: var(--text); font-size: 14px; font-weight: 500; line-height: 22px; overflow-wrap: anywhere; }
.side.name { border-start-start-radius: var(--radius-sm); border-end-start-radius: var(--radius-sm); }
.side.value { border-inline-start: 1px solid var(--line-strong); border-start-end-radius: var(--radius-sm); border-end-end-radius: var(--radius-sm); }
.box:not(.typing) .side { padding: 10px 12px; }
.box:not(.typing) .name { font-weight: 700; }
.side.off { background: var(--panel-3); }
.side.wrong { border-color: var(--danger); background: color-mix(in srgb, var(--danger-soft) 55%, var(--input-bg)); box-shadow: inset 0 0 0 1px var(--danger); }
.box .inv-error { grid-row: 3; padding: 6px 12px 0; }

/* The inputs have no box of their own. */
html[data-theme] .side :deep(input), html[data-theme] .side textarea {
  width: 100%; border: 0 !important; border-radius: 0; outline: none !important; background: transparent !important; box-shadow: none !important; font: inherit;
}
html[data-theme] .side :deep(input) { height: 42px; padding: 0 12px; padding-inline-end: 34px; }
.side[data-text] { display: grid; }
.side[data-text]::after { content: attr(data-text) ' '; visibility: hidden; white-space: pre-wrap; }
.side[data-text]::after, .side textarea { grid-area: 1 / 1; min-width: 0; padding: 10px 12px; }
.side textarea { letter-spacing: inherit; text-rendering: inherit; overflow: hidden; overflow-wrap: anywhere; resize: none; } /* as wide as the unseen text */
.side.off textarea { cursor: not-allowed; }
html[data-theme] .side.off textarea::placeholder { color: var(--muted) !important; }

.actions { grid-area: 2 / 3; display: flex; align-items: flex-start; gap: 4px; padding: 3px 0; padding-inline-start: 8px; }
.actions button { display: grid; place-items: center; width: var(--target); height: var(--target); padding: 0; border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--muted); cursor: pointer; }
.actions button:not(.ok):hover { background: var(--accent-soft); color: var(--accent-text); }
.actions button.delete:hover { background: var(--danger-soft); color: var(--danger); }
.actions .ok { background: var(--accent); color: var(--accent-contrast); }
.actions .ok:disabled { background: var(--panel-3); color: var(--muted-2); cursor: not-allowed; }

.add {
  display: inline-flex; align-items: center; gap: 5px; min-height: 36px; padding-inline: 12px 15px; border: 1px dashed var(--accent-border); border-radius: 99px;
  background: transparent; color: var(--accent-text); font: inherit; font-size: 13px; font-weight: 700; cursor: pointer;
}
.add:hover:enabled { background: var(--accent-soft); }
.add:disabled { opacity: .5; cursor: not-allowed; }

/* A phone: the open box takes the whole row, with its messages and buttons under it, and the name's arrow makes room for the name. */
@container (max-width: 480px) {
  .box.typing { grid-template-columns: minmax(0, 43fr) minmax(0, 57fr); }
  .box.typing .actions { grid-area: 5 / 1 / 6 / 3; justify-content: flex-end; padding: 8px 0 0; }
  .box .inv-error { grid-column: 1 / 3; }
  .box .inv-error.value { grid-row: 4; }
  .side :deep([data-slot='trailing']) { display: none; }
  html[data-theme] .side :deep(input) { padding-inline: 10px; }
  .side[data-text]::after, .side textarea, .box:not(.typing) .side { padding-inline: 10px; }
}
/* The narrowest ones: the read-only box too. */
@container (max-width: 300px) {
  .box { grid-template-columns: minmax(0, 43fr) minmax(0, 57fr); }
  .box .actions { grid-area: 5 / 1 / 6 / 3; justify-content: flex-end; padding: 4px 0 0; }
}
@media (pointer: coarse) { .attributes { --target: 40px; } .actions { padding-block: 1px; } .add { min-height: 40px; } }
</style>
