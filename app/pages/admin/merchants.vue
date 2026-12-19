<!--
  Merchants and its pages: the merchants list (merchants/index.vue), Dealers (merchants/dealers/index.vue), a dealer's
  page (merchants/dealers/[id].vue) and an import's preview (merchants/dealers/import-products-preview/[id].vue).
  Nuxt makes this file the parent of every page in merchants/, so it only shows the one that is open. (It also replaces
  the Merchants page that lived here before v44, which would otherwise hide all the others.)
-->
<template>
  <NuxtPage />
</template>
