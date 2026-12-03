const excludedInputTypes = new Set([
  'hidden',
  'submit',
  'button',
  'reset',
  'checkbox',
  'radio',
  'file',
  'image',
  'color',
  'range',
])

export default defineNuxtPlugin(() => {
  document.addEventListener(
    'keydown',
    (event: KeyboardEvent) => {
      if (
        event.key !== 'Enter' ||
        event.shiftKey ||
        event.ctrlKey ||
        event.altKey ||
        event.metaKey ||
        event.isComposing
      ) {
        return
      }

      const target = event.target

      if (!(target instanceof HTMLInputElement)) return

      const form = target.closest('form')
      if (!form) return

      const isEntityAutocomplete = Boolean(
        target.closest('.entity-autocomplete')
      )

      // For EntityAutocomplete, preserve Enter when
      // a visible suggestion is currently highlighted.
      if (isEntityAutocomplete) {
        const hasActiveSuggestion =
          target.getAttribute('aria-expanded') === 'true' &&
          Boolean(target.getAttribute('aria-activedescendant'))

        if (hasActiveSuggestion) return
      } else {
        // Preserve other autocomplete components.
        if (
          target.closest('[role="combobox"]') ||
          target.hasAttribute('aria-autocomplete') ||
          target.getAttribute('aria-expanded') === 'true'
        ) {
          return
        }
      }

      if (excludedInputTypes.has(target.type.toLowerCase())) return

      const fields = Array.from(
        form.querySelectorAll<
          HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement
        >('input, select, textarea')
      ).filter((field) => {
        if (field.disabled) return false

        if (
          (field instanceof HTMLInputElement ||
            field instanceof HTMLTextAreaElement) &&
          field.readOnly
        ) {
          return false
        }
        if (field.tabIndex < 0) return false
        if (field.getClientRects().length === 0) return false

        if (
          field instanceof HTMLInputElement &&
          excludedInputTypes.has(field.type.toLowerCase())
        ) {
          return false
        }

        return true
      })

      const currentIndex = fields.indexOf(target)

      if (currentIndex === -1) return

      event.preventDefault()

      if (isEntityAutocomplete) {
        event.stopPropagation()
      }

      fields[currentIndex + 1]?.focus()
    },
    true
  )
})