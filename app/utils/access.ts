/**
 * Single source of truth for role-based navigation in the frontend.
 * The backend still enforces every permission; these helpers only decide
 * which links to show and where to send a user, so they must mirror the API rules.
 */
export const ASSISTANT_PATH = '/assistant'
export const DASHBOARD_PATH = '/admin/dashboard'
export const PRODUCTS_PATH = '/admin/products'

const STAFF_ROLES = ['admin', 'dev', 'moderator']

/** Product assistant (chatbot): Admin, Dev and Moderator. */
export const canUseAssistant = (role?: string | null) => STAFF_ROLES.includes(role || '')
/** Dashboard metrics: Admin, Dev and Moderator. */
export const canViewDashboard = (role?: string | null) => STAFF_ROLES.includes(role || '')
/** Default landing page: the dashboard, or the read-only catalog for roles without it. */
export const landingPathFor = (role?: string | null) => (canViewDashboard(role) ? DASHBOARD_PATH : PRODUCTS_PATH)
