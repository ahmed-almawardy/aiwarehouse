<script setup lang="ts">
/**
 * One smooth motion for every dropdown, menu and expandable section.
 *
 * The block opens and closes as a whole: its height, vertical padding, margins and borders grow from (or shrink to)
 * nothing while it fades and drifts a few pixels, so nothing jumps at the start or the end. The fade runs ahead of
 * the height on the way in and finishes before the height on the way out, which keeps the text from being squashed.
 * It is quick: 150 ms for a short block, 240 ms at most for a tall one, and closing is faster than opening. If the user toggles it again mid-way, the new motion starts
 * from the exact point the old one reached instead of snapping.
 *
 * Use it around ONE element, with v-if or v-show:  <CollapseTransition><div v-if="open">…</div></CollapseTransition>
 * It does nothing when the visitor prefers reduced motion.
 */
const OPEN_EASE = 'cubic-bezier(.16, 1, .3, 1)' // starts fast, settles softly
const CLOSE_EASE = 'cubic-bezier(.2, .8, .2, 1)' // leaves at once, no slow start

/** The properties that make up the box of the block, collapsed to 0 when it is closed. */
const BOX = [
  'height', 'minHeight', 'paddingTop', 'paddingBottom', 'marginTop', 'marginBottom', 'borderTopWidth', 'borderBottomWidth',
] as const

const running = new WeakMap<HTMLElement, Animation>()
const overflowBefore = new WeakMap<HTMLElement, string>()
const willChangeBefore = new WeakMap<HTMLElement, string>()

const reducedMotion = () =>
  typeof window === 'undefined' || typeof window.matchMedia !== 'function' ||
  window.matchMedia('(prefers-reduced-motion: reduce)').matches

/** The block as it looks right now (also in the middle of a motion), as keyframe values. */
function snapshot(node: HTMLElement): Keyframe {
  const style = getComputedStyle(node)
  const frame: Keyframe = { opacity: style.opacity, transform: style.transform === 'none' ? 'translateY(0px)' : style.transform }
  for (const key of BOX) frame[key] = style[key]
  return frame
}

/** The block with every box property at 0: how it looks when it is closed. */
function closedFrame(lift: number): Keyframe {
  const frame: Keyframe = { opacity: 0, transform: `translateY(${lift}px)` }
  for (const key of BOX) frame[key] = '0px'
  return frame
}

/** A longer block takes a little longer: 150 ms for a short one, at most 240 ms. */
const durationFor = (height: number) => Math.round(Math.min(240, Math.max(150, 110 + Math.sqrt(height) * 6)))

function release(node: HTMLElement) {
  node.style.overflow = overflowBefore.get(node) ?? ''
  node.style.willChange = willChangeBefore.get(node) ?? ''
  overflowBefore.delete(node)
  willChangeBefore.delete(node)
}

/** Drop the motion that is running and give back where it had got to (null when nothing was running). */
function interrupt(node: HTMLElement): Keyframe | null {
  const animation = running.get(node)
  if (!animation) return null
  const reached = snapshot(node)
  running.delete(node)
  animation.cancel()
  return reached
}

function play(node: HTMLElement, direction: 'enter' | 'leave', done: () => void) {
  const reached = interrupt(node)
  if (reached === null) {
    overflowBefore.set(node, node.style.overflow)
    willChangeBefore.set(node, node.style.willChange)
  }
  if (reducedMotion() || typeof node.animate !== 'function') {
    release(node)
    done()
    return
  }

  const natural = snapshot(node) // measured with no motion applied: the open size
  const naturalHeight = node.getBoundingClientRect().height // only used to pick the duration
  const open: Keyframe = { ...natural, opacity: 1, transform: 'translateY(0px)' }
  node.style.overflow = 'hidden'
  node.style.willChange = 'height, opacity, transform'

  const entering = direction === 'enter'
  const from: Keyframe = entering ? (reached ?? closedFrame(-8)) : (reached ?? open)
  const to: Keyframe = entering ? open : closedFrame(-6)
  // The fade is a separate key frame: in front of the height on the way in, finished early on the way out.
  const fade: Keyframe = entering ? { opacity: 1, offset: 0.55 } : { opacity: 0, offset: 0.5 }
  const base = entering ? 1 : 0.75
  const animation = node.animate([{ ...from, offset: 0 }, fade, { ...to, offset: 1 }], {
    duration: Math.round(durationFor(naturalHeight) * base),
    easing: entering ? OPEN_EASE : CLOSE_EASE,
    fill: entering ? 'none' : 'forwards', // closing holds its last frame until the element is hidden or removed
  })
  running.set(node, animation)

  animation.finished.then(() => {
    if (running.get(node) !== animation) return // a newer motion took over
    running.delete(node)
    release(node)
    done()
    if (!entering) animation.cancel() // the element is gone or hidden: drop the held frame
  }, () => { /* cancelled by a newer motion: it calls done itself */ })
}

const enter = (element: Element, done: () => void) => play(element as HTMLElement, 'enter', done)
const leave = (element: Element, done: () => void) => play(element as HTMLElement, 'leave', done)
// A cancelled motion is followed at once by the opposite one, which continues from where this one stopped.
const cancelled = () => {}
</script>

<template>
  <Transition
    :css="false"
    @enter="enter"
    @leave="leave"
    @enter-cancelled="cancelled"
    @leave-cancelled="cancelled"
  >
    <slot />
  </Transition>
</template>
