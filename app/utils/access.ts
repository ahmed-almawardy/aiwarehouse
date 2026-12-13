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
