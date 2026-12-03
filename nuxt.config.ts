const isProduction = process.env.NODE_ENV === 'production'
const isDevelopment = !isProduction

export default defineNuxtConfig({
  modules: ['@nuxt/ui'],

  compatibilityDate: '2026-11-01',

  // Keep template diagnostics in development only.
  debug: {
    templates: isDevelopment,
  },

  devtools: {
    enabled: isDevelopment,
    timeline: {
      enabled: isDevelopment,
    },
  },

  // Build a Nitro server intended to run on Bun.
  nitro: {
    preset: 'bun',
  },

  routeRules: {
    // Keep the existing client-rendered landing page behavior.
    '/': { ssr: false },

    // Development-only redirect required by the existing Vite DevTools setup.
    ...(isDevelopment
      ? { '/@id/**': { redirect: '/_nuxt/@id/**' } }
      : {}),
  },

  // These Video.js tags are browser custom elements, not Vue components.
  vue: {
    compilerOptions: {
      isCustomElement: (tag) =>
        ['video-player', 'video-skin', 'audio-player', 'audio-skin'].includes(tag),
    },
  },

  css: ['~/assets/css/main.css'],

  runtimeConfig: {
    // Server-only address used inside Docker. Do not expose it to the browser.
    apiInternalBase: process.env.NUXT_API_INTERNAL_BASE ?? 'http://api:8000',

    public: {
      // Production uses same-origin Nginx routes. Development can use localhost.
      apiBase:
        process.env.NUXT_PUBLIC_API_BASE ||
        (isDevelopment ? 'http://localhost:8000' : ''),
    },
  },

  app: {
    pageTransition: { name: 'route-fade', mode: 'out-in' },
    layoutTransition: { name: 'route-fade', mode: 'out-in' },
    head: {
      title: 'AI Warehouse — Product Assistant',
      meta: [
        {
          name: 'description',
          content: 'Search your product catalog using photos and barcodes.',
        },
        { name: 'theme-color', content: '#0b0d12' },
      ],
    },
  },

  typescript: {
    strict: true,
    // Check during production builds without slowing every dev-server startup.
    typeCheck: 'build',
  },

  // Bundle locally used icons into the client build.
  icon: {
    clientBundle: {
      scan: true,
    },
  },

  vite: {
    optimizeDeps: {
      // Preserve the explicit pre-bundling needed by the current UI packages.
      include: [
        '@lucide/vue',
        '@vue/devtools-core',
        '@videojs/html/video/player',
        '@videojs/html/video/skin',
        '@videojs/html/audio/player',
        '@videojs/html/audio/skin',
      ],
    },
  },
})
