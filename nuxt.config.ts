
export default defineNuxtConfig({
  // modules: ['@nuxtjs/tailwindcss', '@nuxt/ui'],
  modules: [ '@nuxt/ui'],
  compatibilityDate: '2026-11-01',
  debug: { templates: true },
  devtools: {
    enabled: process.env.NODE_ENV !== 'production',
    timeline: {
      enabled: true
    }
  },
  // The catalog assistant is a highly interactive workspace. Keep its root
  // route client-rendered while the SSR memory issue is isolated.
  routeRules: {
    '/': { ssr: false },
    // Dev only: Vite DevTools loads its dock scripts from "/@id/..." but Nuxt
    // serves Vite under "/_nuxt/", so those requests fell through to Vue Router
    // (VUE_ROUTER_R0004) and the Vue inspector never loaded.
    ...(process.env.NODE_ENV !== 'production' ? { '/@id/**': { redirect: '/_nuxt/@id/**' } } : {}),
  },
  // Video.js tags must be treated as native custom elements, not Vue components.
  vue: {
    compilerOptions: {
      isCustomElement: (tag) => ['video-player', 'video-skin', 'audio-player', 'audio-skin'].includes(tag),
    },
  },
  css: ['~/assets/css/main.css',],
  runtimeConfig: {
    // Used only by server-side middleware. Never expose this Docker address
    // to the browser; browser requests use the same-origin Nginx routes.
    apiInternalBase: process.env.NUXT_API_INTERNAL_BASE ?? 'http://api:8000',
    public: {
      apiBase: process.env.NUXT_PUBLIC_API_BASE || (process.env.NODE_ENV === 'development' ? 'http://localhost:8000' : '')
    }
  },
  app: {
    pageTransition: { name: 'route-fade', mode: 'out-in' },
    layoutTransition: { name: 'route-fade', mode: 'out-in' },
    head: {
      title: 'AI Warehouse — Product Assistant',
      meta: [
        { name: 'description', content: 'Search your product catalog using photos and barcodes.' },
        { name: 'theme-color', content: '#0b0d12' }
      ]
    }
  },
  typescript: {
    strict: true,
    typeCheck: true
  },
    icon: {
      clientBundle: {
        scan: true
      }
    },
    vite: {
        optimizeDeps: {
          include: [
            '@lucide/vue',
            '@vue/devtools-core',
            '@videojs/html/video/player',
            '@videojs/html/video/skin',
            '@videojs/html/audio/player',
            '@videojs/html/audio/skin',
          ]
        }
      }
})