/**
 * The toast shown after every save, edit, delete, stock-in, withdrawal and "send to website": a title that says what
 * happened and a short audit line (who did it, when) under it. Toasts last 5 seconds, show a progress bar and wait
 * while the pointer or focus is on them (the single <AppToaster> lives in app.vue, see composables/useAppToast.ts).
 *
 * The audit line mirrors what the server records for the action (the PostgreSQL audit triggers store the signed-in
 * user with each product, variant and stock change). It is built here from the signed-in user and the current time.
 */
import { useAppPreferences } from './useAppPreferences'
import { useAppToast } from './useAppToast'
import { useCurrentUser } from './useCurrentUser'

export type ActionKind = 'accountCreated' | 'accountUpdated' | 'accountDeleted' | 'created' | 'updated' | 'deleted' | 'deletedMany' | 'stockIn' | 'withdrawn' | 'sentToWebsite' | 'sentManyToWebsite'

/** Title key and audit-action key of each action. */
const ACTIONS: Record<ActionKind, { title: string; audit: string }> = {
  accountCreated: { title: 'accountCreated', audit: 'auditAccountCreated' },
  accountUpdated: { title: 'accountUpdated', audit: 'auditAccountUpdated' },
  accountDeleted: { title: 'accountDeleted', audit: 'auditAccountDeleted' },
  created: { title: 'invCreated', audit: 'auditCreated' },
  updated: { title: 'invUpdated', audit: 'auditUpdated' },
  deleted: { title: 'toastDeleted', audit: 'auditDeleted' },
  deletedMany: { title: 'toastDeletedMany', audit: 'auditDeleted' },
  stockIn: { title: 'toastStockIn', audit: 'auditStockIn' },
  withdrawn: { title: 'toastWithdrawn', audit: 'auditWithdrawn' },
  sentToWebsite: { title: 'invSentToWebsite', audit: 'auditSentToWebsite' },
  sentManyToWebsite: { title: 'toolsSentToWebsite', audit: 'auditSentToWebsite' },
}

export interface ActionToastValues {
  /** The product's name (fills {name}). */
  name?: string
  /** Units moved (fills {count}). */
  count?: string
  /** The merchant the stock came from or went to (fills {merchant}). */
  merchant?: string
  /** Extra audit detail, already translated, e.g. "2 variants". */
  detail?: string
}

export function useActionToast() {
  const toast = useAppToast()
  const { t, intlLocale } = useAppPreferences()
  const { user } = useCurrentUser()

  const fill = (text: string, values: ActionToastValues) => text
    .replaceAll('{name}', values.name ?? '')
    .replaceAll('{count}', values.count ?? '')
    .replaceAll('{merchant}', values.merchant ?? '')

  /** "Audit log: product edited by sara · 13 Dec, 10:33" (+ " · detail"). */
  function auditLine(kind: ActionKind, values: ActionToastValues = {}) {
    const when = new Intl.DateTimeFormat(intlLocale.value, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }).format(new Date())
    const who = user.value?.email.split('@', 1)[0] || t('auditSomeone')
    const line = t('auditLine').replace('{action}', t(ACTIONS[kind].audit)).replace('{user}', who).replace('{time}', when)
    return values.detail ? `${line} · ${values.detail}` : line
  }

  /** The action went through. */
  function done(kind: ActionKind, values: ActionToastValues = {}) {
    toast.add({ title: fill(t(ACTIONS[kind].title), values), description: auditLine(kind, values), tone: 'success', duration: 5000 })
  }

  /** The action failed after part of it went through (a plain failure stays in its form). */
  function failed(title: string, description?: string) {
    toast.add({ title, description, tone: 'error', duration: 5000 })
  }

  return { done, failed, auditLine }
}
