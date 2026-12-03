"""Role policy for the Starlette-Admin control panel.

Only explicitly registered ORM views can be reached from Starlette-Admin. This module
keeps the authorization policy independent from the Starlette-Admin package so it can
be unit-tested without starting the web application.
"""

from app.core.permissions import normalize_role

READ_ACTIONS = frozenset({"list", "details"})
ADMIN_PRODUCT_ACTIONS = frozenset({
    "list", "details", "create", "edit", "delete", "export"
})
MODERATOR_PRODUCT_ACTIONS = frozenset({"list", "details", "create", "edit"})
CATALOG_VIEWS = frozenset({"product", "product-barcode", "product-image"})


def is_admin_action_allowed(role: str | None, identity: str, action: str) -> bool:
    """Return whether a user may perform one Starlette-Admin action on one view.

    Product images and barcodes are deliberately read-only in the panel. They
    are maintained by the product services so image indexing, barcode files,
    and Qdrant remain synchronized. Product creation generates its barcode.
    Admin, Developer and Moderator may create/edit product records. Only Admin
    and Developer may delete products. Moderator and Normal accounts cannot
    manage merchant directories, stock balances or user records.
    User records are visible only to Admin/Dev and are changed through the
    existing guarded role-management API (which preserves the last-admin rule).
    """

    normalized_role = normalize_role(role)
    action_value = getattr(action, "value", action)
    action_name = str(action_value).lower()

    if identity in CATALOG_VIEWS:
        if identity != "product":
            return action_name in READ_ACTIONS

        if normalized_role in {"admin", "dev"}:
            return action_name in ADMIN_PRODUCT_ACTIONS
        if normalized_role == "moderator":
            return action_name in MODERATOR_PRODUCT_ACTIONS
        if normalized_role == "normal":
            return action_name in READ_ACTIONS

        return False

    if identity == "user":
        return normalized_role in {"admin", "dev"} and action_name in READ_ACTIONS

    # No database tables, chat internals, memory tables, or arbitrary views are
    # registered or granted by this policy.
    return False
