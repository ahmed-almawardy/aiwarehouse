import type { Directive } from 'vue'
import { useLightbox } from '~/composables/useLightbox'

/**
 * `v-lightbox` on an <img>: a click opens the photo in the lightbox instead of the row, tab or file picker it sits in.
 * `v-lightbox="'product-42'"` groups photos: the viewer then pages through every visible photo of that group.
 */
const GROUP = 'lightboxGroup'

function sourceOf(image: HTMLImageElement) {
  return image.currentSrc || image.src
}

export default defineNuxtPlugin((nuxtApp) => {
  const lightbox = useLightbox()

  function onClick(event: MouseEvent) {
    const image = event.currentTarget as HTMLImageElement
    if (!sourceOf(image)) return
    event.preventDefault()
    event.stopPropagation()
    const group = image.dataset[GROUP]
    const images = group
      ? [...document.querySelectorAll<HTMLImageElement>('img[data-lightbox-group]')].filter(item => item.dataset[GROUP] === group)
      : [image]
    const seen = new Set<string>()
    const items = images.filter(item => {
      const src = sourceOf(item)
      if (!src || seen.has(src)) return false
      seen.add(src)
      return true
    }).map(item => ({ src: sourceOf(item), alt: item.alt }))
    lightbox.open(items, Math.max(0, items.findIndex(item => item.src === sourceOf(image))))
  }

  const directive: Directive<HTMLImageElement, string | undefined> = {
    mounted(el, binding) {
      el.classList.add('lightbox-zoomable')
      if (binding.value) el.dataset[GROUP] = binding.value
      el.addEventListener('click', onClick)
    },
    updated(el, binding) {
      if (binding.value) el.dataset[GROUP] = binding.value
      else delete el.dataset[GROUP]
    },
    beforeUnmount(el) {
      el.removeEventListener('click', onClick)
    },
    getSSRProps() {
      return { class: 'lightbox-zoomable' }
    },
  }
  nuxtApp.vueApp.directive('lightbox', directive)
})

declare module 'vue' {
  interface GlobalDirectives { vLightbox: Directive<HTMLImageElement, string | undefined> }
}
