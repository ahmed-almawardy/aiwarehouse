from app.core.permissions import (
    VALID_ROLES,
    can_manage_application_roles,
    can_delete_products_via_api,
    can_edit_chat_messages,
    can_access_admin_panel,
    can_view_admin_metrics,
    can_write_products,
    can_manage_stock,
    can_manage_merchants,
    database_agent_capabilities,
    database_write_tool_names,
    normalize_role,
)


def test_roles_are_exactly_the_four_supported_roles():
    assert VALID_ROLES == {"admin", "dev", "moderator", "normal"}


def test_only_devs_and_superadmins_can_manage_users():
    assert can_manage_application_roles("dev")
    assert can_manage_application_roles("admin", True)
    assert not can_manage_application_roles("admin")
    assert not can_manage_application_roles("moderator", True)


def test_admin_and_dev_can_write_products_and_stock():
    for role in ("admin", "dev"):
        assert can_write_products(role)
        assert can_manage_stock(role)
        assert can_manage_merchants(role)
        assert database_write_tool_names(role) == {"create_product", "update_product"}


def test_moderator_can_edit_metadata_but_new_chatbox_products_require_approval():
    # Product editing remains available through the existing moderator policy.
    assert can_write_products("moderator")
    assert not can_manage_stock("moderator")
    assert not can_manage_merchants("moderator")
    assert not can_manage_application_roles("moderator")
    # The database assistant cannot create products, preventing it from
    # bypassing the new superadmin approval flow for chatbox image creation.
    assert database_write_tool_names("moderator") == {"update_product"}
    capabilities = database_agent_capabilities("moderator")
    assert capabilities["create_products"] is False
    assert capabilities["update_products"] is True
    assert capabilities["manage_stock"] is False


def test_normal_is_read_only():
    assert not can_write_products("normal")
    assert not can_manage_application_roles("normal")
    assert database_write_tool_names("normal") == set()


def test_unknown_role_fails_closed_to_normal():
    assert normalize_role("owner") == "normal"
    assert database_write_tool_names("owner") == set()


def test_database_agent_never_exposes_destructive_or_schema_capabilities():
    for role in VALID_ROLES:
        capabilities = database_agent_capabilities(role)
        assert capabilities["read"] is True
        assert capabilities["delete_records"] is False
        assert capabilities["schema_changes"] is False
        assert capabilities["database_user_management"] is False


def test_product_delete_is_reserved_for_admin_and_dev_rest_api():
    assert can_delete_products_via_api("admin")
    assert can_delete_products_via_api("dev")
    assert not can_delete_products_via_api("moderator")
    assert not can_delete_products_via_api("normal")



def test_admin_panel_and_dashboard_are_available_to_all_roles_read_only_for_non_privileged():
    for role in VALID_ROLES:
        assert can_access_admin_panel(role)
    for role in ("admin", "dev", "moderator"):
        assert can_view_admin_metrics(role)
    assert not can_view_admin_metrics("normal")
    assert can_write_products("moderator")
    assert not can_write_products("normal")


def test_chat_message_edit_and_resend_are_admin_dev_only():
    assert can_edit_chat_messages("admin")
    assert can_edit_chat_messages("dev")
    assert not can_edit_chat_messages("moderator")
    assert not can_edit_chat_messages("normal")
    assert not can_edit_chat_messages("unknown")
