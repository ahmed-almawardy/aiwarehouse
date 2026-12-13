<script setup lang="ts">
/**
 * The delete confirmation (see composables/useConfirm.ts). Cancel is focused first, so pressing Enter never deletes by
 * accident; Escape, Cancel and a click outside the box close it without deleting. It sits above every other dialog and
 * takes the Escape key before them, so the dialog underneath (e.g. Add inventory) stays open.
 */
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { TriangleAlert } from '@lucide/vue'
import { useAppPreferences } from '~/composables/useAppPreferences'
import { answerConfirm, confirmState } from '~/composables/useConfirm'

const { t } = useAppPreferences()
const cancelButton = ref<HTMLButtonElement | null>(null)
const confirmButton = ref<HTMLButtonElement | null>(null)
let opener: HTMLElement | null = null

function onKey(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.preventDefault()
    event.stopImmediatePropagation() // the dialog below must not close too
    answerConfirm(false)
  } else if (event.key === 'Tab') { // keep the focus inside the two buttons
    const first = cancelButton.value
    const last = confirmButton.value
    if (!first || !last) return
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
  }
}

watch(() => confirmState.open, async open => {
  if (open) {
    opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
    window.addEventListener('keydown', onKey, true) // capture: runs before the other dialogs' Escape handlers
    await nextTick()
    cancelButton.value?.focus()
  } else {
    window.removeEventListener('keydown', onKey, true)
    opener?.focus?.()
    opener = null
  }
})
onBeforeUnmount(() => window.removeEventListener('keydown', onKey, true))
</script>

<template>
  <ClientOnly>
  <Teleport to="body">
    <div v-if="confirmState.open" class="cd-backdrop" role="presentation" @click.self="answerConfirm(false)">
      <section class="cd-box" role="alertdialog" aria-modal="true" aria-labelledby="cd-title" aria-describedby="cd-message">
        <div class="cd-icon" aria-hidden="true"><TriangleAlert :size="22" /></div>
        <h2 id="cd-title">{{ confirmState.options.title || t('confirmDeleteTitle') }}</h2>
        <p id="cd-message" dir="auto">{{ confirmState.options.message }}</p>
        <div class="cd-actions">
          <button ref="cancelButton" type="button" class="cd-cancel" @click="answerConfirm(false)">{{ t('cancel') }}</button>
          <button ref="confirmButton" type="button" class="cd-confirm" @click="answerConfirm(true)">
            {{ confirmState.options.confirmLabel || t('confirmDeleteAction') }}
          </button>
        </div>
      </section>
    </div>
  </Teleport>
  </ClientOnly>
</template>

<style scoped>
.cd-backdrop { position: fixed; inset: 0; z-index: 400; display: grid; place-items: center; padding: 16px; background: var(--scrim); backdrop-filter: blur(3px); }
.cd-box { width: min(420px, 100%); display: grid; justify-items: center; gap: 10px; padding: 24px 22px 20px; border: 1px solid var(--line); border-radius: var(--radius-xl); background: var(--panel); color: var(--text); box-shadow: var(--shadow); text-align: center; animation: cd-pop var(--dur-base) var(--ease-out); }
.cd-icon { display: grid; place-items: center; width: 46px; height: 46px; border-radius: 50%; background: var(--danger-soft); color: var(--danger); }
.cd-box h2 { margin: 2px 0 0; font-size: 18px; }
.cd-box p { margin: 0; color: var(--muted); font-size: 14px; line-height: 1.7; overflow-wrap: anywhere; }
.cd-actions { display: flex; gap: 10px; width: 100%; margin-top: 10px; }
.cd-actions button { flex: 1; min-height: 42px; padding: 0 16px; border-radius: var(--radius-sm); font: inherit; font-size: 14px; font-weight: 750; cursor: pointer; transition: background var(--dur-fast), border-color var(--dur-fast), box-shadow var(--dur-fast); }
.cd-cancel { border: 1px solid var(--line-strong); background: var(--panel-2); color: var(--text); }
.cd-cancel:hover { border-color: var(--accent-border); }
.cd-confirm { border: 1px solid var(--danger); background: var(--danger); color: #fff; }
.cd-confirm:hover { filter: brightness(1.08); }
.cd-actions button:focus-visible { outline: none; box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 28%, transparent); }
.cd-confirm:focus-visible { box-shadow: 0 0 0 4px color-mix(in srgb, var(--danger) 30%, transparent); }
@keyframes cd-pop { from { opacity: 0; transform: translateY(8px) scale(.98); } to { opacity: 1; transform: none; } }
@media (prefers-reduced-motion: reduce) { .cd-box { animation: none; } }
</style>
