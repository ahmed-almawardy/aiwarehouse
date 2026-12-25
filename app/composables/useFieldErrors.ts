import { computed, onBeforeUnmount, onMounted, reactive, ref, useId } from 'vue'
import { ApiError } from '../utils/apiError'
import { useAppPreferences } from './useAppPreferences'

/** A field's value now, and what is wrong with it in the page's language ('' when it is right). */
type Rule = [value: unknown, problem: string]
interface Refusal { names: string[]; values: unknown[]; text: string }

/** Known server messages about one field (their i18n keys): shown under it when the form has that field. */
const FIELD_OF_MESSAGE: Record<string, string> = {
  srv_emailTaken: 'email', srv_phoneTaken: 'phone', srv_passwordLength: 'password', srv_merchantNameTaken: 'name', srv_nameTaken: 'name',
  srv_roomNameLength: 'name', srv_wrongRoomPassword: 'password', srv_tooManyPasswords: 'password', callWrongPassword: 'password', callTooManyAttempts: 'password',
}

/**
 * What is wrong in a form, under the field it is about, with that field outlined in red (see `.field-error` in main.css).
 * - A field is marked when it is left with a wrong value in it (`leave`), and every field on save (`check`).
 * - The message and the red go by themselves as soon as the value is right.
 * - What the server refused (`refuse`, `fail`) stays until that value changes; about no field, it is `rest()`, for the form's bottom.
 * In the template: `@focusout="errors.leave"` on the form, `v-bind="errors.field('email')"` on the input, `<FieldError>` under it.
 */
export function useFieldErrors(rules: () => Record<string, Rule>) {
  const { t } = useAppPreferences()
  const form = useId()
  const now = computed(rules)
  const shown = reactive(new Set<string>())
  const refusals = ref<Refusal[]>([])

  const id = (name: string) => `${form}-${name}`
  const refusalOf = (name: string) => refusals.value.find(({ names, values }) =>
    names.includes(name) && names.every((other, index) => now.value[other]?.[0] === values[index]))
  const problem = (name: string) => (shown.has(name) && now.value[name]?.[1]) || ''
  const wrong = (name: string) => Boolean(problem(name) || refusalOf(name))
  /** A refusal of several fields together (email and password) is written once, under the last of them. */
  const owner = (name: string) => (problem(name) ? name : refusalOf(name)?.names.at(-1) ?? name)
  const message = (name: string) => problem(name) || (owner(name) === name ? refusalOf(name)?.text ?? '' : '')
  const field = (name: string) => ({
    'data-field': id(name), 'aria-invalid': wrong(name), 'aria-describedby': wrong(name) ? id(owner(name)) : undefined,
  })
  const everyValue = () => JSON.stringify(Object.values(now.value).map(([value]) => value))
  const general = ref({ text: '', values: '' })
  const rest = () => (general.value.values === everyValue() ? general.value.text : '')

  function focusFirst(names: string[]) {
    // After the red is drawn: a screen reader then reads the message with the field.
    setTimeout(() => {
      const wanted = new Set(names.filter(wrong).map(id))
      const input = [...document.querySelectorAll<HTMLElement>('[data-field]')].find(element => wanted.has(element.dataset.field!))
      input?.focus({ preventScroll: true })
      input?.scrollIntoView({ block: 'nearest' })
    })
  }
  /** Marks these fields (all of them by default) and focuses the first wrong one; true when nothing is wrong. */
  function check(names = Object.keys(now.value)) {
    refusals.value = []
    general.value = { text: '', values: '' }
    for (const name of names) shown.add(name)
    if (!names.some(wrong)) return true
    focusFirst(names)
    return false
  }
  function fail(text: string, ...names: string[]) {
    if (!names.length) { general.value = { text, values: everyValue() }; return }
    refusals.value.push({ names, values: names.map(name => now.value[name]?.[0]), text })
    focusFirst(names)
  }
  /** A failed save: under the field the server means (its 422 list, or a message known to be about one), else in `rest()`. */
  function refuse(cause: unknown, fallback: string) {
    const named = cause instanceof ApiError ? Object.keys(now.value).filter(name => cause.issues?.some(issue => issue.loc.at(-1) === name)) : []
    if (named.length) {
      for (const name of named) fail(t(name.endsWith('email') ? 'emailInvalid' : 'fieldRefused'), name)
      return
    }
    const text = (cause instanceof Error && cause.message) || fallback
    const about = Object.keys(FIELD_OF_MESSAGE).find(key => t(key) === text)
    const name = about ? FIELD_OF_MESSAGE[about]! : ''
    fail(text, ...(now.value[name] ? [name] : []))
  }
  let opened = 0 // a field left just before the form was closed says nothing in the one opened after it
  const waiting = new Set<string>()
  function reset() {
    opened += 1
    waiting.clear()
    shown.clear()
    refusals.value = []
    general.value = { text: '', values: '' }
  }

  /* A message pushes what is under it down. Drawn while a button is being pressed, it would move the button away from the
     press and the click would be lost: a field left by a press is marked once the press is over. */
  let pressing = false
  const press = () => { pressing = true }
  const release = () => { setTimeout(() => { pressing = false; for (const name of waiting) shown.add(name); waiting.clear() }) }
  function leave(event: FocusEvent) {
    const left = (event.target as HTMLElement).dataset.field
    const name = Object.keys(now.value).find(key => id(key) === left)
    if (!name || !String(now.value[name]![0] ?? '').trim()) return // left empty: said on save, not to someone passing by
    const leftIn = opened
    setTimeout(() => { if (leftIn === opened) (pressing ? waiting : shown).add(name) }, 120)
  }
  onMounted(() => {
    window.addEventListener('pointerdown', press, true)
    window.addEventListener('pointerup', release, true)
    window.addEventListener('pointercancel', release, true)
  })
  onBeforeUnmount(() => {
    window.removeEventListener('pointerdown', press, true)
    window.removeEventListener('pointerup', release, true)
    window.removeEventListener('pointercancel', release, true)
  })

  return { id, field, message, wrong, rest, leave, check, fail, refuse, reset }
}
export type FieldErrors = ReturnType<typeof useFieldErrors>
