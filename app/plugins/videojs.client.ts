// Register Video.js custom elements only in the browser. The player is rendered
// inside a client-only chat panel, so it must not run during Nuxt server
// rendering. Importing these modules registers <video-player>, <video-skin>,
// <audio-player> and <audio-skin> (skin CSS is bundled with each skin module).

import '@videojs/html/video/player'
import '@videojs/html/video/skin'
import '@videojs/html/audio/player'
import '@videojs/html/audio/skin'

// Nuxt requires every plugin file to export a plugin definition.
export default defineNuxtPlugin(() => {
  // Intentionally empty: importing Video.js performs the registration.
})
