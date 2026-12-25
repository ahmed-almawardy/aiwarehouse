"""Central role policy shared by API routes and the LangChain database agent."""

VALID_ROLES = frozenset({"admin", "dev", "moderator", "normal"})
# Moderator may create/edit product metadata, but stock allocation and merchant
# administration remain restricted to Admin/Dev.
PRODUCT_EDITOR_ROLES = frozenset({"admin", "dev", "moderator"})
PRIVILEGED_ROLES = frozenset({"admin", "dev"})


def normalize_role(role: str | None) -> str:
    value = (role or "normal").strip().lower()
    return value if value in VALID_ROLES else "normal"


def can_read_catalog(role: str | None) -> bool:
    return normalize_role(role) in VALID_ROLES


def can_access_admin_panel(role: str | None) -> bool:
    """All authenticated application roles may open the admin workspace."""
    return normalize_role(role) in VALID_ROLES


def can_view_admin_metrics(role: str | None) -> bool:
    """Admin, Dev and Moderator may view metrics; Normal may not."""
    return normalize_role(role) in {"admin", "dev", "moderator"}


def can_write_products(role: str | None) -> bool:
    """Admin/Dev/Moderator may create or edit product records."""
    return normalize_role(role) in PRODUCT_EDITOR_ROLES


def can_manage_stock(role: str | None) -> bool:
    """Only Admin/Dev may receive, transfer or adjust merchant stock."""
    return normalize_role(role) in PRIVILEGED_ROLES


def can_manage_merchants(role: str | None) -> bool:
    return can_manage_stock(role)


def can_manage_application_roles(role: str | None, is_superadmin: bool = False) -> bool:
    role = normalize_role(role)
    return role == "dev" or (role == "admin" and is_superadmin is True)


def can_edit_chat_messages(role: str | None) -> bool:
    """Only Admin and Dev may edit or resend an existing chat turn."""
    return normalize_role(role) in PRIVILEGED_ROLES


def can_delete_products_via_api(role: str | None) -> bool:
    """Direct product REST deletion is reserved for Admin/Dev."""
    return normalize_role(role) in PRIVILEGED_ROLES


def database_agent_capabilities(role: str | None) -> dict[str, bool]:
    """The database assistant allows safe product create/update for editors.

    The update tool separately rejects quantity/stock arguments unless the role
    is Admin/Dev. No role receives delete, DDL or database-user tools.
    """
    normalized = normalize_role(role)
    can_write = normalized in PRODUCT_EDITOR_ROLES
    return {
        "read": True,
        # Moderator's new product submissions must go through the image-based
        # superadmin approval workflow, never the direct SQL-assistant tool.
        "create_products": normalized in {"admin", "dev"},
        "update_products": can_write,
        "manage_stock": normalized in PRIVILEGED_ROLES,
        "delete_records": False,
        "schema_changes": False,
        "database_user_management": False,
    }


def database_write_tool_names(role: str | None) -> frozenset[str]:
    normalized = normalize_role(role)
    tools: set[str] = set()
    if normalized in {"admin", "dev"}:
        tools.add("create_product")
    if normalized in PRODUCT_EDITOR_ROLES:
        tools.add("update_product")
    return frozenset(tools)
