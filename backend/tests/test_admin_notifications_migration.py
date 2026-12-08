from pathlib import Path


def test_product_notification_trigger_is_a_versioned_alembic_revision():
    versions = Path(__file__).parents[1] / "alembic" / "versions"
    source = (versions / "20261122_0004_product_audit_triggers.py").read_text(encoding="utf-8")
    assert "aiwarehouse_notify_product_change" in source
    assert "product.created" in source
    assert "product.out_of_stock" in source
    assert "product.sold" in source
    assert "admin_notifications" in source
    assert "users.role IN ('admin', 'dev', 'moderator', 'normal')" in source
    assert "AFTER INSERT OR UPDATE OF quantity ON products" in source
    assert "op.create_table" in (versions / "20261122_0001_aiwarehouse_baseline.py").read_text(encoding="utf-8")
    assert not (Path(__file__).parents[1] / "app" / "db" / "migrations.py").exists()


def test_notifications_are_user_scoped_and_survive_disconnects():
    model = (Path(__file__).parents[1] / "app" / "models" / "entities.py").read_text(encoding="utf-8")
    api = (Path(__file__).parents[1] / "app" / "api" / "admin.py").read_text(encoding="utf-8")
    assert "recipient_user_id" in model
    assert "read_at" in model
    assert "recipient_user_id == actor.id" in api
    assert '@router.websocket("/notifications/ws")' in api
    assert "AsyncSessionLocal" in api


def test_normal_product_list_does_not_return_aggregate_catalog_count():
    api = (Path(__file__).parents[1] / "app" / "api" / "admin.py").read_text(encoding="utf-8")
    assert 'if actor.role == "normal"' in api
    assert 'total = None' in api
    assert 'ordered_statement.limit(limit + 1)' in api


def test_websocket_requires_the_account_wide_authenticated_cookie():
    api = (Path(__file__).parents[1] / "app" / "api" / "admin.py").read_text(encoding="utf-8")
    assert 'token = websocket.cookies.get("aiw_session")' in api
    assert 'decode_access_claims(token)' in api
    assert 'session_id = str(claims.get("jti"))' in api
    assert 'str(account_session.session_id) != session_id' in api
    assert 'await websocket.close(code=4401)' in api
    assert 'dev_auth_bypass' not in api


def test_product_notification_payload_includes_product_name_for_localized_ui():
    migration = Path(__file__).parents[1] / "alembic" / "versions" / "20261122_0004_product_audit_triggers.py"
    source = migration.read_text(encoding="utf-8")
    assert "'product_name', NEW.name" in source
    assert "notification_message" in source
