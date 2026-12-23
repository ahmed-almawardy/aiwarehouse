
export default defineNuxtConfig({
  // Tailwind v4 comes from tailwindcss + @nuxt/ui (do not add the v3-based @nuxtjs/tailwindcss module).
  // Pinia holds shared client state (stores/*): the product draft, merchants and the open inventory modal.
  modules: ['@nuxt/ui', 'nuxt-charts', '@pinia/nuxt'],
  // Register only the chart types the app uses, and per page (not globally),
  // so the chart library is downloaded only by pages that draw charts.
  nuxtCharts: { global: false, include: ['BarChart', 'DonutChart'] },
  // Production server runs on Bun's native HTTP server (`bun .output/server/index.mjs`).
  // Set NITRO_PRESET=node-server at build time to produce a Node.js server instead.
  nitro: { preset: process.env.NITRO_PRESET || 'bun' },
  // Fonts are self-hosted from @fontsource packages (see css below), so the remote font downloader is off.
  // Generate Nuxt UI styles only for the components the app actually uses (it uses InputMenu),
  // instead of every Nuxt UI component (~130 KB less CSS on every page).
  ui: { fonts: false, experimental: { componentDetection: true } },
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
    '/assistant': { ssr: false },
    // The Add inventory page became Product inventory: keep the old address working.
    '/admin/addInventory': { redirect: '/admin/productInventory' },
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
  css: [
    '@fontsource-variable/plus-jakarta-sans/wght.css',
    '@fontsource/ibm-plex-sans-arabic/arabic-400.css',
    '@fontsource/ibm-plex-sans-arabic/arabic-500.css',
    '@fontsource/ibm-plex-sans-arabic/arabic-600.css',
    '@fontsource/ibm-plex-sans-arabic/arabic-700.css',
    '~/assets/css/main.css',
    '~/assets/css/theme.css',
    '~/assets/css/premium.css',
  ],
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
      title: 'AI Warehouse',
      meta: [
        { name: 'description', content: 'Search your product catalog using photos and barcodes.' },
        { name: 'theme-color', content: '#0b0d12' }
      ],
      // public/: the logo (components/BrandMark.vue) in the default theme's gold.
      link: [
        { rel: 'icon', href: '/favicon.ico', sizes: '32x32' },
        { rel: 'icon', href: '/favicon.svg', type: 'image/svg+xml' },
        { rel: 'apple-touch-icon', href: '/apple-touch-icon.png' }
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