/**
 * "Features & Attributes" of a product (Add / Edit product), all optional. Features: four short texts and whether it needs
 * assembly. Attributes: any number of "name | value" boxes, in the order they were added. Pure functions, used by
 * ProductFeatures.vue, ProductAttributes.vue and the draft, unit-tested by scripts/check-frontend-regressions.mjs.
 */
export const FEATURE_TEXTS = ['recommended_use', 'special_features', 'included_components', 'care_instructions'] as const
export const FEATURE_KEYS = [...FEATURE_TEXTS, 'assembly_required'] as const
/** The API's limits (backend: schemas/product.py). */
export const MAX_FEATURE_LENGTH = 100
export const MAX_ATTRIBUTES = 200
export const MAX_ATTRIBUTE_NAME = 160
export const MAX_ATTRIBUTE_VALUE = 255

type FeatureTexts<T> = Record<typeof FEATURE_TEXTS[number], T>
/** `assembly_required` is null while nobody said. An empty text is '' in the draft and null in the API. */
export type Features = FeatureTexts<string> & { assembly_required: boolean | null }
export type SavedFeatures = FeatureTexts<string | null> & { assembly_required: boolean | null }

const featureTexts = <T>(each: (key: typeof FEATURE_TEXTS[number]) => T) =>
  Object.fromEntries(FEATURE_TEXTS.map(key => [key, each(key)])) as FeatureTexts<T>
export const readFeatures = (saved?: Partial<SavedFeatures> | null): Features =>
  ({ ...featureTexts(key => saved?.[key] ?? ''), assembly_required: saved?.assembly_required ?? null })
export const writeFeatures = (product: Features): SavedFeatures =>
  ({ ...featureTexts(key => product[key].trim() || null), assembly_required: product.assembly_required })

/** An attribute as the API takes it (by id) and returns it (with its name). */
export interface SavedAttribute { attribute_id: string; name?: string; value: string }
/** What a box holds. A name typed for the first time has no id until the product is saved. */
export interface AttributeText { id: string | null; name: string; value: string }
/** A box is read-only after ✓ (`typing` null). While it is open `typing` is what is in it (`refused`: ✓ or Save found it
 *  wrong, so it says why); a new one has no `name` yet. */
export interface AttributeBox extends AttributeText { key: number; typing: (AttributeText & { refused?: boolean }) | null }

const tidy = (text: string) => text.split(/\s+/).filter(Boolean).join(' ')
const sameName = (a: string, b: string) => tidy(a).toLowerCase() === tidy(b).toLowerCase()
/** What the box holds now, typed or kept, spaces tidied. */
const contents = (box: AttributeBox): AttributeText => {
  const { id, name, value } = box.typing ?? box
  return { id, name: tidy(name), value: tidy(value) }
}
export const isEmptyBox = (box: AttributeBox) => !contents(box).name && !contents(box).value

export const readAttributes = (saved?: SavedAttribute[] | null): AttributeBox[] =>
  (saved ?? []).map(({ attribute_id, name, value }, index) => ({ key: index + 1, id: attribute_id, name: name ?? '', value, typing: null }))

/** What is saved. A box still open counts as typed; an empty one is left out. */
export const writeAttributes = (boxes: AttributeBox[]): SavedAttribute[] =>
  boxes.filter(box => !isEmptyBox(box)).map(contents).map(({ id, value }) => ({ attribute_id: id ?? '', value }))

/** The texts whose name was typed for the first time: each needs an id before the product is saved. */
export const newNames = (boxes: AttributeBox[]): AttributeText[] =>
  boxes.map(box => box.typing ?? box).filter(text => !text.id && tidy(text.name))

/** What is wrong with an open box, by side (i18n keys): both sides are filled or neither, and an attribute is there once. */
export function attributeErrors(boxes: AttributeBox[], { key, typing }: AttributeBox): { name?: string; value?: string } {
  if (!typing) return {}
  const { name, value } = typing
  if (!name.trim()) return value.trim() ? { name: 'attrNameMissing' } : {}
  const taken = boxes.some(other => other.key !== key && [other.name, other.typing?.name ?? ''].some(text => sameName(text, name)))
  return { ...(taken ? { name: 'attrTwice' } : {}), ...(value.trim() ? {} : { value: 'attrValueMissing' }) }
}
/** What an open box says is wrong: nothing before it was refused, but a value that lost its name says so at once. */
export const shownErrors = (boxes: AttributeBox[], box: AttributeBox) =>
  box.typing?.refused || !box.typing?.name.trim() ? attributeErrors(boxes, box) : {}
/** The first thing to fix in the list, or ''. */
export const attributesError = (boxes: AttributeBox[], errorsOf = attributeErrors) => boxes.flatMap(box => Object.values(errorsOf(boxes, box)))[0] ?? ''

/** ✓: the box becomes read-only with what is in it. False while a side is wrong (the box says which from now on), or
 *  nothing is typed. */
export function confirmAttribute(boxes: AttributeBox[], box: AttributeBox): boolean {
  if (!box.typing || isEmptyBox(box)) return false
  box.typing.refused = Object.keys(attributeErrors(boxes, box)).length > 0
  if (!box.typing.refused) Object.assign(box, contents(box), { typing: null })
  return !box.typing
}
/** A refused Save: every open box with a wrong side says so. */
export function refuseAttributes(boxes: AttributeBox[]) {
  for (const box of boxes) if (box.typing && Object.keys(attributeErrors(boxes, box)).length) box.typing.refused = true
}

export const removeAttribute = (boxes: AttributeBox[], box: AttributeBox) => { boxes.splice(boxes.indexOf(box), 1) }

/** Leave the box without ✓: it is what it was before (a new one goes away). */
export function cancelAttribute(boxes: AttributeBox[], box: AttributeBox) {
  if (box.name) box.typing = null
  else removeAttribute(boxes, box)
}

/** "Add product attribute": a new box opens at the end of the list, in place of any left empty. */
export function addAttribute(boxes: AttributeBox[]) {
  for (const box of boxes.filter(isEmptyBox)) removeAttribute(boxes, box)
  const empty = (): AttributeText => ({ id: null, name: '', value: '' })
  if (boxes.length < MAX_ATTRIBUTES) boxes.push({ key: Math.max(0, ...boxes.map(item => item.key)) + 1, ...empty(), typing: empty() })
}
