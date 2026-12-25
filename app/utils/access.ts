/**
 * Single source of truth for role-based navigation in the frontend.
 * The backend still enforces every permission; these helpers only decide
 * which links to show and where to send a user, so they must mirror the API rules.
 */
export const ASSISTANT_PATH = '/assistant'
export const DASHBOARD_PATH = '/admin/dashboard'
export const PRODUCTS_PATH = '/admin/products'
/** Product inventory (the old /admin/addInventory address redirects here). */
export const PRODUCT_INVENTORY_PATH = '/admin/productInventory'
export const ACCOUNTING_PATH = '/admin/accounting'

const STAFF_ROLES = ['admin', 'dev', 'moderator']
const ADMIN_ROLES = ['admin', 'dev']
const SIGNED_IN_ROLES = ['admin', 'dev', 'moderator', 'normal']

/** Product assistant (chatbot): Admin, Dev and Moderator. */
export const canUseAssistant = (role?: string | null) => STAFF_ROLES.includes(role || '')
/** Dashboard metrics: Admin, Dev and Moderator. */
export const canViewDashboard = (role?: string | null) => STAFF_ROLES.includes(role || '')
/** Add inventory (create, edit, restock, stock and delete products): Admin and Dev. */
export const canManageInventory = (role?: string | null) => ['admin', 'dev'].includes(role || '')
/** Accounting (templates, uploaded transactions, profit or loss per product): Admin and Dev. */
export const canUseAccounting = (role?: string | null) => ['admin', 'dev'].includes(role || '')
/** Default landing page: the dashboard, or the read-only catalog for roles without it. */
export const landingPathFor = (role?: string | null) => (canViewDashboard(role) ? DASHBOARD_PATH : PRODUCTS_PATH)
/** Read-only accounts have one page, Products: signing in, an old link or a typed address all lead straight to it. */
export const onlySeesProducts = (role?: string | null) => role === 'normal'
/** Account writes are narrower than directory access. */
export const canManageAccounts = (actor?: { role: string; is_superadmin: boolean } | null) =>
  actor?.role === 'dev' || (actor?.role === 'admin' && actor.is_superadmin)

/** Merchants, users, Stock in and Stock out: Admin and Dev. */
export const canManageMerchants = (role?: string | null) => ADMIN_ROLES.includes(role || '')

/**
 * Who may open each admin page: the side menu shows exactly these pages, and AdminShell shows anyone else an
 * "access restricted" card instead of the page. A page that loads data itself checks first (no request it would be refused).
 */
export const PAGE_ACCESS = [
  { key: 'dashboard', path: DASHBOARD_PATH, allowed: canViewDashboard },
  { key: 'products', path: PRODUCTS_PATH, allowed: (role?: string | null) => SIGNED_IN_ROLES.includes(role || '') },
  { key: 'product-inventory', path: PRODUCT_INVENTORY_PATH, allowed: canManageInventory },
  { key: 'stock-in', path: '/admin/stock-in', allowed: canManageMerchants },
  { key: 'received', path: '/admin/receivedFromMerchants', allowed: canViewDashboard },
  { key: 'stock-out', path: '/admin/stock-out', allowed: canManageMerchants },
  { key: 'withdrawals', path: '/admin/withdrawals', allowed: canViewDashboard },
  { key: 'accounting', path: ACCOUNTING_PATH, allowed: canUseAccounting },
  { key: 'merchants', path: '/admin/merchants', allowed: canManageMerchants },
  { key: 'dealers', path: '/admin/merchants/dealers', allowed: canManageMerchants },
  { key: 'users', path: '/admin/users', allowed: canManageMerchants },
] as const
export type PageKey = typeof PAGE_ACCESS[number]['key']

/** Whether a role may open a page (by its menu key). */
export const canOpenPage = (key: string, role?: string | null) =>
  (PAGE_ACCESS.find(page => page.key === key)?.allowed ?? PAGE_ACCESS[1].allowed)(role)

