<script setup lang="ts">
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  watch
} from 'vue'

/**
 * An autocomplete option.
 *
 * The component is intentionally based on text values so it can be reused
 * for merchants, brands, categories, suppliers, colors, and other entities.
 */
interface EntityAutocompleteOption {
  label: string
  description?: string | null
  disabled?: boolean
}

type CreateOptionHandler = (
  value: string
) => string | void | Promise<string | void>

const props = withDefaults(
  defineProps<{
    items?: EntityAutocompleteOption[]
    placeholder?: string
    disabled?: boolean
    readonly?: boolean
    required?: boolean
    clearable?: boolean
    allowCreate?: boolean
    loading?: boolean
    maxLength?: number
    id?: string
    name?: string
    ariaLabel?: string
    hint?: string
    error?: string
    emptyText?: string
    loadingText?: string
    createText?: string
    createOption?: CreateOptionHandler
  }>(),
  {
    items: () => [],
    placeholder: 'Search or enter a value...',
    disabled: false,
    readonly: false,
    required: false,
    clearable: true,
    allowCreate: false,
    loading: false,
    maxLength: 160,
    ariaLabel: undefined,
    hint: undefined,
    error: undefined,
    emptyText: 'No matching options found.',
    loadingText: 'Loading options...',
    createText: 'Create new',
    createOption: undefined
  }
)

const emit = defineEmits<{
  select: [item: EntityAutocompleteOption]
  create: [value: string]
  clear: []
}>()

/**
 * The component uses a string model.
 *
 * Example:
 * v-model="productForm.merchant"
 */
const model = defineModel<string>({ default: '' })

const rootElement = ref<HTMLElement | null>(null)
const inputElement = ref<HTMLInputElement | null>(null)

const isOpen = ref(false)
const activeIndex = ref(0)
const creating = ref(false)
const createError = ref('')

function normalize(value: string): string {
  return value.trim().toLocaleLowerCase()
}

const normalizedSearch = computed(() => normalize(model.value))

/**
 * Filter options according to the text entered by the user.
 */
const filteredItems = computed(() => {
  const searchTerm = normalizedSearch.value

  return props.items.filter((item) => {
    if (item.disabled) return false

    if (!searchTerm) return true

    return (
      normalize(item.label).includes(searchTerm) ||
      normalize(item.description || '').includes(searchTerm)
    )
  })
})

/**
 * Do not offer creation when an option with the same name already exists.
 */
const hasExactMatch = computed(() => {
  const searchTerm = normalizedSearch.value

  if (!searchTerm) return false

  return props.items.some(
    item => normalize(item.label) === searchTerm
  )
})

const canCreate = computed(() => {
  return (
    props.allowCreate &&
    Boolean(normalizedSearch.value) &&
    !hasExactMatch.value &&
    !props.disabled &&
    !props.readonly &&
    !props.loading &&
    !creating.value
  )
})

const totalMenuItems = computed(() => {
  return (
    filteredItems.value.length +
    (canCreate.value ? 1 : 0)
  )
})

const displayedError = computed(() => {
  return createError.value || props.error || ''
})

const activeDescendant = computed(() => {
  if (!props.id || !isOpen.value || activeIndex.value < 0) {
    return undefined
  }

  if (activeIndex.value < filteredItems.value.length) {
    return `${props.id}-option-${activeIndex.value}`
  }

  if (
    canCreate.value &&
    activeIndex.value === filteredItems.value.length
  ) {
    return `${props.id}-create-option`
  }

  return undefined
})

watch(model, () => {
  createError.value = ''
})

watch(
  [filteredItems, canCreate],
  () => {
    activeIndex.value = 0
  }
)

/**
 * Open the dropdown when the input receives focus.
 */
function openDropdown() {
  if (props.disabled) return

  isOpen.value = true
  activeIndex.value = 0
  createError.value = ''
}

/**
 * Close the dropdown.
 */
function closeDropdown() {
  isOpen.value = false
  activeIndex.value = 0
}

/**
 * Select an existing option.
 */
function selectItem(item: EntityAutocompleteOption) {
  if (props.disabled || props.readonly || item.disabled) return

  model.value = item.label

  createError.value = ''
  closeDropdown()

  emit('select', item)
}

/**
 * Create a new value.
 *
 * When createOption is provided, the parent component is responsible
 * for persisting the new entity through its API.
 *
 * The callback should return the saved display name.
 */
async function createCurrentValue() {
  const value = model.value.trim()

  if (!value || !canCreate.value || creating.value) return

  // Protect against duplicate values.
  const existing = props.items.find(
    item => normalize(item.label) === normalize(value)
  )

  if (existing) {
    selectItem(existing)
    return
  }

  creating.value = true
  createError.value = ''

  try {
    const result = props.createOption
      ? await props.createOption(value)
      : value

    const savedValue =
      typeof result === 'string' && result.trim()
        ? result.trim()
        : value

    model.value = savedValue

    closeDropdown()

    emit('create', savedValue)
  } catch (cause) {
    createError.value =
      cause instanceof Error
        ? cause.message
        : 'Could not create this item.'

    isOpen.value = true
  } finally {
    creating.value = false
  }
}

/**
 * Clear the current value and return focus to the input.
 */
async function clearValue() {
  if (props.disabled || props.readonly) return

  model.value = ''

  createError.value = ''
  activeIndex.value = 0
  isOpen.value = true

  emit('clear')

  await nextTick()

  inputElement.value?.focus()
}

/**
 * Keyboard navigation.
 *
 * ArrowDown / ArrowUp: Navigate options.
 * Enter: Select the active option or create a new value.
 * Escape: Close the dropdown.
 * Tab: Close the dropdown without interrupting normal tab navigation.
 */
function handleKeydown(event: KeyboardEvent) {
  if (props.disabled || props.readonly) {
    if (event.key === 'Escape') closeDropdown()
    return
  }

  if (event.key === 'ArrowDown') {
    event.preventDefault()

    if (!isOpen.value) {
      openDropdown()
      return
    }

    moveActive(1)
    return
  }

  if (event.key === 'ArrowUp') {
    event.preventDefault()

    if (!isOpen.value) {
      openDropdown()
      activeIndex.value = Math.max(0, totalMenuItems.value - 1)
      return
    }

    moveActive(-1)
    return
  }

  if (event.key === 'Enter' && isOpen.value) {
    const item = filteredItems.value[activeIndex.value]

    if (item) {
      event.preventDefault()
      selectItem(item)
      return
    }

    if (
      canCreate.value &&
      activeIndex.value === filteredItems.value.length
    ) {
      event.preventDefault()
      void createCurrentValue()
    }

    return
  }

  if (event.key === 'Escape') {
    closeDropdown()
    return
  }

  if (event.key === 'Tab') {
    closeDropdown()
  }
}

function moveActive(direction: 1 | -1) {
  const count = totalMenuItems.value

  if (!count) {
    activeIndex.value = 0
    return
  }

  activeIndex.value =
    (activeIndex.value + direction + count) % count
}

/**
 * Close the dropdown when clicking outside the component.
 */
function handleOutsidePointer(event: PointerEvent) {
  const target = event.target

  if (
    target instanceof Node &&
    rootElement.value &&
    !rootElement.value.contains(target)
  ) {
    closeDropdown()
  }
}

onMounted(() => {
  document.addEventListener('pointerdown', handleOutsidePointer)
})

onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', handleOutsidePointer)
})
</script>

<template>
  <div
    ref="rootElement"
    class="entity-autocomplete"
    :class="{
      'is-disabled': disabled,
      'is-open': isOpen,
      'has-error': Boolean(displayedError)
    }"
    :aria-busy="loading || creating"
  >
    <!-- Input -->
    <div
      class="entity-autocomplete-control"
      :class="{
        'control-disabled': disabled,
        'control-open': isOpen,
        'control-error': Boolean(displayedError)
      }"
    >
      <!-- Search icon -->
      <svg
        class="entity-autocomplete-search-icon"
        xmlns="http://www.w3.org/2000/svg"
        width="16"
        height="16"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        stroke-linecap="round"
        stroke-linejoin="round"
        aria-hidden="true"
      >
        <circle cx="11" cy="11" r="8" />
        <path d="m21 21-4.35-4.35" />
      </svg>

      <input
        :id="id"
        ref="inputElement"
        v-model="model"
        type="text"
        :name="name"
        :placeholder="placeholder"
        :disabled="disabled"
        :readonly="readonly"
        :required="required"
        :maxlength="maxLength"
        :aria-label="ariaLabel"
        :aria-expanded="isOpen"
        :aria-controls="id ? `${id}-listbox` : undefined"
        :aria-activedescendant="activeDescendant"
        :aria-invalid="Boolean(displayedError)"
        aria-autocomplete="list"
        autocomplete="off"
        spellcheck="false"
        class="entity-autocomplete-input"
        @focus="openDropdown"
        @keydown="handleKeydown"
      />

      <!-- Clear button -->
      <button
        v-if="clearable && model && !disabled && !readonly"
        type="button"
        class="entity-autocomplete-clear"
        aria-label="Clear value"
        title="Clear"
        @pointerdown.prevent
        @click="clearValue"
      >
        <svg
          xmlns="http://www.w3.org/2000/svg"
          width="14"
          height="14"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
        >
          <path d="M18 6 6 18" />
          <path d="m6 6 12 12" />
        </svg>
      </button>

      <!-- Dropdown indicator -->
      <svg
        class="entity-autocomplete-chevron"
        :class="{ rotated: isOpen }"
        xmlns="http://www.w3.org/2000/svg"
        width="15"
        height="15"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        stroke-linecap="round"
        stroke-linejoin="round"
        aria-hidden="true"
      >
        <path d="m6 9 6 6 6-6" />
      </svg>
    </div>

    <!-- Dropdown -->
    <div
      v-if="isOpen"
      :id="id ? `${id}-listbox` : undefined"
      class="entity-autocomplete-dropdown"
      role="listbox"
    >
      <!-- Loading -->
      <div
        v-if="loading || creating"
        class="entity-autocomplete-message"
        role="status"
      >
        <span class="entity-autocomplete-spinner" />
        {{ creating ? 'Creating...' : loadingText }}
      </div>

      <template v-else>
        <!-- Existing options -->
        <button
          v-for="(item, index) in filteredItems"
          :id="id ? `${id}-option-${index}` : undefined"
          :key="item.label"
          type="button"
          role="option"
          :aria-selected="activeIndex === index"
          class="entity-autocomplete-option"
          :class="{ 'option-active': activeIndex === index }"
          @mouseenter="activeIndex = index"
          @pointerdown.prevent
          @click="selectItem(item)"
        >
          <span class="entity-autocomplete-option-icon">
            <svg
              xmlns="http://www.w3.org/2000/svg"
              width="15"
              height="15"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="1.8"
              stroke-linecap="round"
              stroke-linejoin="round"
            >
              <path d="M20 7h-9" />
              <path d="M14 17H5" />
              <circle cx="17" cy="17" r="3" />
              <circle cx="7" cy="7" r="3" />
            </svg>
          </span>

          <span class="entity-autocomplete-option-content">
            <strong>{{ item.label }}</strong>

            <small v-if="item.description">
              {{ item.description }}
            </small>
          </span>

          <svg
            v-if="activeIndex === index"
            class="entity-autocomplete-option-check"
            xmlns="http://www.w3.org/2000/svg"
            width="15"
            height="15"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
          >
            <path d="m5 12 4 4L19 6" />
          </svg>
        </button>

        <!-- Create new option -->
        <button
          v-if="canCreate"
          :id="id ? `${id}-create-option` : undefined"
          type="button"
          role="option"
          :aria-selected="activeIndex === filteredItems.length"
          class="entity-autocomplete-create"
          :class="{
            'option-active': activeIndex === filteredItems.length
          }"
          @mouseenter="activeIndex = filteredItems.length"
          @pointerdown.prevent
          @click="createCurrentValue"
        >
          <span class="entity-autocomplete-create-icon">+</span>

          <span class="entity-autocomplete-option-content">
            <strong>
              {{ createText }} "{{ model.trim() }}"
            </strong>

            <small>
              Add this as a new value
            </small>
          </span>
        </button>

        <!-- No results -->
        <div
          v-if="filteredItems.length === 0 && !canCreate"
          class="entity-autocomplete-message"
          role="status"
        >
          {{ emptyText }}
        </div>

        <!-- No exact match information -->
        <div
          v-if="filteredItems.length > 0 && canCreate"
          class="entity-autocomplete-footer"
        >
          Select an existing option or create a new one.
        </div>
      </template>
    </div>

    <!-- Hint -->
    <small
      v-if="hint && !displayedError && !creating"
      class="entity-autocomplete-hint"
    >
      {{ hint }}
    </small>

    <!-- Creating status -->
    <small
      v-if="creating"
      class="entity-autocomplete-status"
      role="status"
    >
      Saving new value...
    </small>

    <!-- Error -->
    <small
      v-if="displayedError"
      class="entity-autocomplete-error"
      role="alert"
    >
      {{ displayedError }}
    </small>
  </div>
</template>

<style scoped>
.entity-autocomplete {
  position: relative;
  width: 100%;
  min-width: 0;
}

/* Input wrapper */
.entity-autocomplete-control {
  position: relative;
  display: flex;
  align-items: center;
  width: 100%;
  min-height: 39px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: var(--panel);
  transition:
    border-color 0.18s ease,
    background 0.18s ease,
    box-shadow 0.18s ease;
}

.entity-autocomplete-control:focus-within {
  border-color: var(--accent-border);
  background: var(--panel);
  box-shadow: 0 0 0 3px color-mix(in srgb, color-mix(in srgb, var(--accent) 100%, transparent) 8%, transparent);
}

.entity-autocomplete-control.control-open {
  border-color: var(--accent-border);
  background: var(--panel);
}

.entity-autocomplete-control.control-error {
  border-color: var(--danger);
}

.entity-autocomplete-control.control-error:focus-within {
  border-color: var(--danger);
  box-shadow: 0 0 0 3px color-mix(in srgb, color-mix(in srgb, var(--danger) 100%, transparent) 8%, transparent);
}

.entity-autocomplete-control.control-disabled {
  background: var(--panel-3);
  cursor: not-allowed;
  opacity: 0.65;
}

.entity-autocomplete-search-icon {
  flex-shrink: 0;
  margin-left: 11px;
  color: var(--muted-2);
}

/* Input */
.entity-autocomplete-input {
  flex: 1;
  width: 100%;
  min-width: 0;
  height: 37px;
  padding: 0 9px;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--text);
  font-family: inherit;
  font-size: 14px;
  font-weight: 600;
}

.entity-autocomplete-input::placeholder {
  color: var(--muted-2);
  font-weight: 600;
}

.entity-autocomplete-input:disabled {
  cursor: not-allowed;
}

.entity-autocomplete-input:read-only {
  cursor: default;
}

/* Clear button */
.entity-autocomplete-clear {
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 25px;
  height: 25px;
  margin-right: 2px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--muted-2);
  cursor: pointer;
}

.entity-autocomplete-clear:hover {
  background: var(--panel-2);
  color: var(--muted);
}

/* Chevron */
.entity-autocomplete-chevron {
  flex-shrink: 0;
  margin: 0 10px 0 5px;
  color: var(--muted-2);
  pointer-events: none;
  transition: transform 0.18s ease;
}

.entity-autocomplete-chevron.rotated {
  transform: rotate(180deg);
}

/* Dropdown */
.entity-autocomplete-dropdown {
  position: absolute;
  z-index: 120;
  top: calc(100% + 6px);
  left: 0;
  width: 100%;
  max-height: min(270px, 45vh);
  overflow-y: auto;
  padding: 5px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--panel);
  box-shadow: 0 12px 30px #172b4b18;
  animation: entity-dropdown-enter 0.14s ease-out;
}

@keyframes entity-dropdown-enter {
  from {
    opacity: 0;
    transform: translateY(-4px);
  }

  to {
    opacity: 1;
    transform: translateY(0);
  }
}

/* Existing option */
.entity-autocomplete-option {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  min-height: 38px;
  padding: 8px 9px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--muted);
  text-align: left;
  cursor: pointer;
  transition:
    background 0.12s ease,
    color 0.12s ease;
}

.entity-autocomplete-option:hover,
.entity-autocomplete-option.option-active {
  background: var(--panel-2);
  color: var(--accent-text);
}

.entity-autocomplete-option-icon {
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 27px;
  height: 27px;
  border-radius: 7px;
  background: var(--panel-2);
  color: var(--muted);
}

.option-active .entity-autocomplete-option-icon {
  background: var(--accent-soft);
  color: var(--accent-text);
}

.entity-autocomplete-option-content {
  display: grid;
  flex: 1;
  min-width: 0;
  gap: 3px;
}

.entity-autocomplete-option-content strong {
  overflow: hidden;
  color: inherit;
  font-size: 13px;
  font-weight: 750;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.entity-autocomplete-option-content small {
  overflow: hidden;
  color: var(--muted-2);
  font-size: 12.5px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.entity-autocomplete-option-check {
  flex-shrink: 0;
  color: var(--accent-text);
}

/* Create option */
.entity-autocomplete-create {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  min-height: 43px;
  margin-top: 5px;
  padding: 8px 9px;
  border: 0;
  border-top: 1px solid var(--line);
  border-radius: 0 0 7px 7px;
  background: var(--panel);
  color: var(--accent-text);
  text-align: left;
  cursor: pointer;
  transition: background 0.12s ease;
}

.entity-autocomplete-create:hover,
.entity-autocomplete-create.option-active {
  background: var(--panel-2);
}

.entity-autocomplete-create-icon {
  display: grid;
  flex-shrink: 0;
  place-items: center;
  width: 27px;
  height: 27px;
  border: 1px solid var(--accent-border);
  border-radius: 7px;
  background: var(--accent-soft);
  color: var(--accent-text);
  font-size: 21px;
  font-weight: 600;
  line-height: 1;
}

.entity-autocomplete-create .entity-autocomplete-option-content strong {
  color: var(--accent-text);
}

/* Empty and loading messages */
.entity-autocomplete-message {
  padding: 14px 10px;
  color: var(--muted-2);
  font-size: 13px;
  text-align: center;
}

.entity-autocomplete-footer {
  padding: 8px 9px 5px;
  border-top: 1px solid var(--line);
  color: var(--muted-2);
  font-size: 12.5px;
  text-align: center;
}

/* Helper messages */
.entity-autocomplete-hint,
.entity-autocomplete-status,
.entity-autocomplete-error {
  display: block;
  margin-top: 5px;
  font-size: 12.5px;
  font-weight: 600;
  line-height: 1.5;
}

.entity-autocomplete-hint {
  color: var(--muted-2);
}

.entity-autocomplete-status {
  color: var(--accent-text);
}

.entity-autocomplete-error {
  color: var(--danger);
}

/* Loading spinner */
.entity-autocomplete-spinner {
  display: inline-block;
  width: 12px;
  height: 12px;
  margin-right: 5px;
  border: 2px solid var(--accent-border);
  border-top-color: var(--accent);
  border-radius: 50%;
  vertical-align: -3px;
  animation: entity-spin 0.7s linear infinite;
}

@keyframes entity-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>