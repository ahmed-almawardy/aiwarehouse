from app.core.admin_access import is_admin_action_allowed


def test_normal_is_read_only_for_catalog():
    assert is_admin_action_allowed("normal", "product", "list")
    assert is_admin_action_allowed("normal", "product", "details")
    assert not is_admin_action_allowed("normal", "product", "create")
    assert not is_admin_action_allowed("normal", "product", "edit")
    assert not is_admin_action_allowed("normal", "product", "delete")
    assert not is_admin_action_allowed("normal", "product", "export")


def test_moderator_can_create_edit_product_but_cannot_delete_or_manage_users():
    for action in ("list", "details", "create", "edit"):
        assert is_admin_action_allowed("moderator", "product", action)
    for action in ("delete", "export", "import"):
        assert not is_admin_action_allowed("moderator", "product", action)
    assert not is_admin_action_allowed("moderator", "user", "list")


def test_admin_and_dev_can_manage_products():
    for role in ("admin", "dev"):
        for action in ("list", "details", "create", "edit", "delete", "export"):
            assert is_admin_action_allowed(role, "product", action)
        assert is_admin_action_allowed(role, "user", "list")
        assert not is_admin_action_allowed(role, "user", "edit")


def test_barcode_and_image_rows_are_read_only_in_panel():
    for role in ("admin", "dev", "moderator", "normal"):
        for identity in ("product-barcode", "product-image"):
            assert is_admin_action_allowed(role, identity, "list")
            assert is_admin_action_allowed(role, identity, "details")
            assert not is_admin_action_allowed(role, identity, "create")
            assert not is_admin_action_allowed(role, identity, "edit")
            assert not is_admin_action_allowed(role, identity, "delete")


def test_unregistered_views_are_denied():
    for role in ("admin", "dev", "moderator", "normal"):
        assert not is_admin_action_allowed(role, "conversation", "list")
        assert not is_admin_action_allowed(role, "chat-message", "list")
        assert not is_admin_action_allowed(role, "user-memory-setting", "list")


def test_no_role_can_access_unregistered_database_or_schema_views():
    forbidden_identities = {
        "conversation",
        "chat-message",
        "user-memory-setting",
        "sql-query",
        "database",
        "table",
    }
    for role in ("admin", "dev", "moderator", "normal"):
        for identity in forbidden_identities:
            for action in ("list", "details", "create", "edit", "delete", "export", "import"):
                assert not is_admin_action_allowed(role, identity, action)


def test_user_records_cannot_be_created_edited_or_deleted_in_starlette_admin():
    for role in ("admin", "dev", "moderator", "normal"):
        assert not is_admin_action_allowed(role, "user", "create")
        assert not is_admin_action_allowed(role, "user", "edit")
        assert not is_admin_action_allowed(role, "user", "delete")
        assert not is_admin_action_allowed(role, "user", "export")



def test_normal_has_read_only_access_to_product_panel():
    assert is_admin_action_allowed("normal", "product", "list")
    assert is_admin_action_allowed("normal", "product", "details")
    assert not is_admin_action_allowed("normal", "product", "create")
    assert not is_admin_action_allowed("normal", "product", "edit")
    assert not is_admin_action_allowed("normal", "product", "delete")
    assert not is_admin_action_allowed("normal", "product", "export")
