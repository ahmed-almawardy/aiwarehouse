<script setup lang="ts">
/**
 * The bullets under one of the product's descriptions (Add / Edit product), numbered in an <ol>. "Add a bullet" opens a
 * rounded input at the end of the list; ✓ (or Enter) makes the bullet read-only in its place, and the pen before its ✓
 * opens it again. ✕ (or Escape) gives up what is being typed; on a read-only bullet ✕ removes it.
 *
 * Two short bullets share a row, a long one takes the whole row, and an input grows with its text. The list reads in its
 * own language's direction, whatever the interface's. `bullets` is the draft's own list (its rules: utils/bullets.ts) and
 * `of` names the description it is under.
 */
import { nextTick, ref } from 'vue'
import { Check, Pencil, Plus, X } from '@lucide/vue'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { MAX_BULLETS, MAX_BULLET_LENGTH, addBullet, cancelBullet, confirmBullet, removeBullet, type Bullet } from '~/utils/bullets'

const props = defineProps<{ bullets: Bullet[]; lang: string; dir: 'rtl' | 'ltr'; of: string }>()
const { t } = useAppPreferences()
const root = ref<HTMLElement | null>(null)

/** Move the window just enough to show a whole bullet, with "Add a bullet" under the one being typed (at once: typing cancels a smooth scroll). */
const show = (element?: Element | null) => element?.closest('li, .add')?.scrollIntoView({ block: 'nearest', behavior: 'instant' })
/** The focus goes on to what comes next: the open input, the pen of the bullet just edited, or "Add a bullet". */
async function focus(bullet?: Bullet) {
  await nextTick()
  const own = bullet && root.value?.querySelector<HTMLElement>(`[data-key="${bullet.key}"] :is(textarea, .edit)`)
  const target = own || root.value?.querySelector<HTMLElement>('.add')
  target?.focus({ preventScroll: true })
  show(target)
}
function add() {
  addBullet(props.bullets)
  void focus(props.bullets.at(-1))
}
function edit(bullet: Bullet) {
  bullet.typing = bullet.text
  void focus(bullet)
}
function accept(bullet: Bullet) {
  const isNew = !bullet.text
  if (confirmBullet(bullet)) void focus(isNew ? undefined : bullet)
}
function cancel(bullet: Bullet) {
  cancelBullet(props.bullets, bullet)
  void focus(bullet)
}
/** The second click of a double click does nothing: the next bullet, or this one's "Cancel", was under it a moment ago. */
function remove(bullet: Bullet, clicks: number) {
  if (clicks > 1) return
  removeBullet(props.bullets, bullet)
  void focus()
}
</script>

<template>
  <div ref="root" class="bullets">
    <ol v-if="bullets.length" role="list" :lang="lang" :dir="dir" :aria-label="`${t('invBullets')}: ${of}`">
      <li v-for="(bullet, index) in bullets" :key="bullet.key" :data-key="bullet.key" :class="{ typing: bullet.typing !== null }">
        <template v-if="bullet.typing !== null">
          <!-- The input's text again, unseen, in the same cell: it gives the input its height. -->
          <span class="field" :data-text="bullet.typing">
            <textarea
              v-model="bullet.typing" rows="1" :maxlength="MAX_BULLET_LENGTH" enterkeyhint="done" :placeholder="t('invBulletPlaceholder')"
              :aria-label="`${t('invBullet')} ${index + 1}: ${of}`" @input="nextTick(() => show($event.target as Element))"
              @keydown.enter.prevent="accept(bullet)" @keydown.esc.prevent="cancel(bullet)"
            />
          </span>
          <button type="button" class="ok" :disabled="!bullet.typing.trim()" :aria-label="t('invConfirmBullet')" :title="t('invConfirmBullet')" @click="accept(bullet)">
            <Check :size="16" :stroke-width="2.6" />
          </button>
          <button type="button" :aria-label="t('cancel')" :title="t('cancel')" @click="cancel(bullet)"><X :size="15" /></button>
        </template>
        <template v-else>
          <span class="text">{{ bullet.text }}</span>
          <button type="button" class="edit" :aria-label="`${t('invEditBullet')} ${index + 1}`" :title="t('invEditBullet')" @click="edit(bullet)">
            <Pencil :size="14" />
          </button>
          <Check :size="16" :stroke-width="2.6" class="done" aria-hidden="true" />
          <button type="button" class="remove" :aria-label="`${t('invRemoveBullet')} ${index + 1}`" :title="t('invRemoveBullet')" @click="remove(bullet, $event.detail)">
            <X :size="15" />
          </button>
        </template>
      </li>
    </ol>
    <button type="button" class="add" :disabled="bullets.length >= MAX_BULLETS" :aria-label="`${t('invAddBullet')}: ${of}`" @click="add">
      <Plus :size="14" />{{ t('invAddBullet') }}
    </button>
  </div>
</template>

<style scoped>
.bullets { --target: 28px; display: grid; justify-items: start; gap: 8px; min-width: 0; }
.bullets ol { display: flex; flex-wrap: wrap; gap: 8px; width: 100%; margin: 0; padding: 0; list-style: none; counter-reset: bullet; }
/* Half a row each, unless the text needs more: then the whole row. */
.bullets li {
  counter-increment: bullet; display: flex; flex: 1 1 calc(50% - 4px); align-items: flex-start; gap: 4px; min-width: fit-content; max-width: 100%; padding: 5px;
  border: 1px solid var(--accent-border); border-radius: 20px; background: var(--panel); animation: premium-pop var(--dur-base) var(--ease-out);
}
.bullets li::before {
  content: counter(bullet); flex: none; min-width: 24px; margin-block: calc((var(--target) - 24px) / 2); margin-inline: 1px 4px; border-radius: 99px;
  background: var(--accent-soft); color: var(--accent-text); font-size: 12px; font-weight: 800; line-height: 24px; text-align: center;
}
.bullets li, .add { scroll-margin-block: 12px; }
.bullets li.typing { flex-basis: 100%; border-color: var(--accent); background: var(--input-bg); scroll-margin-bottom: 56px; }
.bullets li.typing:focus-within { box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 18%, transparent); }
.text, .field { flex: 1; min-width: 0; color: var(--text); font-size: 14px; font-weight: 500; line-height: 24px; overflow-wrap: anywhere; }
.text, .field::after, .field textarea { padding-block: calc((var(--target) - 24px) / 2); }
.field { display: grid; }
.field::after { content: attr(data-text) ' '; visibility: hidden; white-space: pre-wrap; }
.field::after, .field textarea { grid-area: 1 / 1; min-width: 0; }
html[data-theme] .field textarea {
  width: 100%; padding-inline: 0; border: 0 !important; border-radius: 0; outline: none !important; background: transparent !important; box-shadow: none !important;
  color: inherit; font: inherit; overflow: hidden; overflow-wrap: anywhere; resize: none;
}
.bullets li button, .done { flex: none; display: grid; place-items: center; height: var(--target); }
.bullets li button { width: var(--target); padding: 0; border: 0; border-radius: 99px; background: transparent; color: var(--muted); cursor: pointer; }
.bullets li button:not(.ok):hover { background: var(--accent-soft); color: var(--accent-text); }
html[data-theme] .bullets li button:focus-visible { outline-offset: -2px !important; border-radius: 99px; } /* the ring stays inside the bullet */
.bullets li button.remove:hover { background: var(--danger-soft); color: var(--danger); }
.bullets li .ok { background: var(--accent); color: var(--accent-contrast); }
.bullets li .ok:disabled { background: var(--panel-3); color: var(--muted-2); cursor: not-allowed; }
.done { width: 16px; color: var(--success); }
.add {
  display: inline-flex; align-items: center; gap: 5px; height: 32px; padding-inline: 10px 13px; border: 1px dashed var(--accent-border); border-radius: 99px;
  background: transparent; color: var(--accent-text); font: inherit; font-size: 12.5px; font-weight: 700; cursor: pointer;
}
.add:hover:enabled { background: var(--accent-soft); }
.add:disabled { opacity: .5; cursor: not-allowed; }
@media (pointer: coarse) {
  .bullets { --target: 36px; }
  .bullets li { border-radius: 24px; }
  .add { height: 40px; }
}
</style>
