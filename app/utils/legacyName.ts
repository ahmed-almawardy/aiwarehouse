/**
 * Before the rename to AI Warehouse, browsers stored the language/theme cookies, the notification sound setting and
 * unsent form drafts under the old product prefix below. They are carried over once, on each browser's first visit
 * after the rename (plugins/preferences.ts, composables/useAdminNotifications.ts, utils/draftStore.ts).
 * This file can be deleted, with those three fallbacks, once every user has signed in since the rename.
 */
export const LEGACY_PREFIX = 'catalogai'
