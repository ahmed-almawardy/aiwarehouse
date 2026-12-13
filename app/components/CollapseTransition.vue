<script setup lang="ts">
/**
 * Height-aware motion for dropdowns and expandable sections.
 * Optional cascadeSelector animates menu items from the middle outward on open,
 * then retracts the outer items toward the middle on close.
 */
const props = defineProps<{ cascadeSelector?: string }>()

const activeAnimations = new WeakMap<HTMLElement, Animation[]>()
const originalOverflow = new WeakMap<HTMLElement, string>()

function stopActive(node: HTMLElement) {
  const previous = activeAnimations.get(node)
  if (!previous) return
  activeAnimations.delete(node)
  for (const animation of previous) {
    animation.onfinish = null
    animation.oncancel = null
    animation.cancel()
  }
}

function createCascadeAnimations(node: HTMLElement, direction: 'enter' | 'leave') {
  if (!props.cascadeSelector) return { animations: [] as Animation[], duration: 0 }

  let items: HTMLElement[] = []
  try {
    items = Array.from(node.querySelectorAll<HTMLElement>(props.cascadeSelector))
  } catch {
    // An invalid optional selector should never prevent the dropdown itself from opening.
    return { animations: [] as Animation[], duration: 0 }
  }
  if (!items.length) return { animations: [] as Animation[], duration: 0 }

  const center = (items.length - 1) / 2
  const ordered = items
    .map((item, index) => ({ item, index, distance: Math.abs(index - center) }))
    .sort((a, b) => direction === 'enter'
      ? a.distance - b.distance || a.index - b.index
      : b.distance - a.distance || a.index - b.index)

  // Keep the full cascade within a short, controlled window, even for long lists.
  const step = items.length > 1 ? Math.min(26, 180 / (items.length - 1)) : 0
  const itemDuration = direction === 'enter' ? 245 : 215
  const rankByItem = new Map<HTMLElement, number>()
  ordered.forEach(({ item }, rank) => rankByItem.set(item, rank))

  const animations = items.map((item, index) => {
    // Items begin/end a few pixels toward the menu's center, then settle into their row.
    const inwardOffset = index < center ? 6 : index > center ? -6 : 0
    const frames: Keyframe[] = direction === 'enter'
      ? [
          { opacity: 0, transform: `translate3d(0, ${inwardOffset}px, 0) scale(.88)`, filter: 'blur(1px)' },
          { opacity: 1, transform: 'translate3d(0, 0, 0) scale(1)', filter: 'blur(0)' },
        ]
      : [
          { opacity: 1, transform: 'translate3d(0, 0, 0) scale(1)', filter: 'blur(0)' },
          { opacity: 0, transform: `translate3d(0, ${inwardOffset}px, 0) scale(.88)`, filter: 'blur(1px)' },
        ]

    return item.animate(frames, {
      duration: itemDuration,
      delay: (rankByItem.get(item) ?? 0) * step,
      easing: 'cubic-bezier(.2, .75, .25, 1)',
      fill: 'both',
    })
  })

  return {
    animations,
    duration: itemDuration + Math.max(0, ordered.length - 1) * step,
  }
}

function run(element: Element, frames: Keyframe[], done: () => void, baseDuration: number, direction: 'enter' | 'leave') {
  const node = element as HTMLElement
  stopActive(node)

  if (typeof window === 'undefined' || typeof node.animate !== 'function' || (typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches)) {
    node.style.overflow = originalOverflow.get(node) ?? node.style.overflow
    originalOverflow.delete(node)
    done()
    return
  }

  if (!originalOverflow.has(node)) originalOverflow.set(node, node.style.overflow)
  node.style.overflow = 'hidden'

  const cascade = createCascadeAnimations(node, direction)
  const duration = Math.max(baseDuration, cascade.duration)
  const containerAnimation = node.animate(frames, {
    duration,
    easing: 'cubic-bezier(.22, 1, .36, 1)',
    fill: 'none',
  })
  const animations = [containerAnimation, ...cascade.animations]
  activeAnimations.set(node, animations)

  void Promise.all(animations.map(animation => animation.finished.catch(() => undefined))).then(() => {
    if (activeAnimations.get(node) !== animations) return
    activeAnimations.delete(node)
    // Remove finished WAAPI effects so hover/focus styles return to normal.
    for (const animation of cascade.animations) animation.cancel()
    node.style.overflow = originalOverflow.get(node) ?? ''
    originalOverflow.delete(node)
    done()
  })
}

function enter(element: Element, done: () => void) {
  const height = (element as HTMLElement).getBoundingClientRect().height
  run(element, [
    { height: '0px', opacity: 0, transform: 'translateY(-7px) scale(.992)' },
    { height: `${height}px`, opacity: 1, transform: 'translateY(0) scale(1)' },
  ], done, 260, 'enter')
}

function leave(element: Element, done: () => void) {
  const height = (element as HTMLElement).getBoundingClientRect().height
  run(element, [
    { height: `${height}px`, opacity: 1, transform: 'translateY(0) scale(1)' },
    { height: '0px', opacity: 0, transform: 'translateY(-5px) scale(.992)' },
  ], done, 210, 'leave')
}

function cancel(element: Element) {
  const node = element as HTMLElement
  stopActive(node)
  node.style.overflow = originalOverflow.get(node) ?? ''
  originalOverflow.delete(node)
}
</script>

<template>
  <Transition
    :css="false"
    @enter="enter"
    @leave="leave"
    @enter-cancelled="cancel"
    @leave-cancelled="cancel"
  >
    <slot />
  </Transition>
</template>
