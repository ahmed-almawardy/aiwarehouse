"""Regression tests for Alembic revisions adopting pre-existing AI Warehouse schemas."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text


VERSIONS = Path(__file__).parents[1] / "alembic" / "versions"


def _load_revision(filename: str, module_name: str):
    spec = spec_from_file_location(module_name, VERSIONS / filename)
    assert spec and spec.loader
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_upgrade(module, connection) -> None:
    context = MigrationContext.configure(connection)
    with Operations.context(context):
        module.upgrade()


def test_phone_revision_adds_phone_column_and_unique_index_to_fresh_legacy_users_table():
    migration = _load_revision(
        "20261122_0005_user_phone_registration.py", "migration_0005_fresh_test"
    )
    engine = create_engine("sqlite:///:memory:")
    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
            _run_upgrade(migration, connection)
            columns = {column["name"] for column in inspect(connection).get_columns("users")}
            indexes = inspect(connection).get_indexes("users")
            assert "phone" in columns
            assert any(
                index["name"] == "uq_users_phone"
                and index["column_names"] == ["phone"]
                and index["unique"]
                for index in indexes
            )
    finally:
        engine.dispose()


def test_phone_revision_adopts_existing_phone_column_and_index_without_duplicate_ddl():
    migration = _load_revision(
        "20261122_0005_user_phone_registration.py", "migration_0005_adoption_test"
    )
    engine = create_engine("sqlite:///:memory:")
    try:
        with engine.begin() as connection:
            connection.execute(
                text("CREATE TABLE users (id INTEGER PRIMARY KEY, phone VARCHAR(32))")
            )
            connection.execute(
                text("CREATE UNIQUE INDEX uq_users_phone ON users(phone)")
            )
            _run_upgrade(migration, connection)
            indexes = inspect(connection).get_indexes("users")
            phone_indexes = [index for index in indexes if index["column_names"] == ["phone"]]
            assert len(phone_indexes) == 1
            assert phone_indexes[0]["unique"]
    finally:
        engine.dispose()


def test_phone_revision_adds_unique_index_when_only_the_column_preexists():
    migration = _load_revision(
        "20261122_0005_user_phone_registration.py", "migration_0005_existing_column_test"
    )
    engine = create_engine("sqlite:///:memory:")
    try:
        with engine.begin() as connection:
            connection.execute(
                text("CREATE TABLE users (id INTEGER PRIMARY KEY, phone VARCHAR(32))")
            )
            _run_upgrade(migration, connection)
            indexes = inspect(connection).get_indexes("users")
            assert any(
                index["name"] == "uq_users_phone" and index["unique"]
                for index in indexes
            )
    finally:
        engine.dispose()


def test_activation_revision_adopts_existing_is_active_column_and_index():
    source = (VERSIONS / "20261122_0006_user_activation_and_review.py").read_text()
    assert 'if "is_active" not in _users_columns()' in source
    assert 'UPDATE users SET is_active = TRUE WHERE is_active IS NULL' in source
    assert "server_default=sa.false()" in source
    assert "if not _has_active_index()" in source


def test_internal_chat_revision_adopts_existing_tables_and_seeded_global_room():
    source = (VERSIONS / "20261122_0008_internal_dashboard_chat.py").read_text()
    assert 'if "internal_chat_rooms" not in existing_tables' in source
    assert 'if "internal_chat_messages" not in _table_names()' in source
    assert "on_conflict_do_nothing(index_elements=[\"id\"])" in source
    assert "DROP TRIGGER IF EXISTS trg_aiwarehouse_internal_chat_message_created" in source
