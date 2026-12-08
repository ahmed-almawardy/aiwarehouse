"""Regression coverage for the global internal-chat room seed UUID binding."""
from __future__ import annotations

import importlib.util
from pathlib import Path
from uuid import UUID

from sqlalchemy.dialects import postgresql


MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "alembic"
    / "versions"
    / "20261122_0008_internal_dashboard_chat.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location("aiwarehouse_chat_migration_0008", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _RecordingConnection:
    def execute(self, statement):
        self.statement = statement


def test_global_chat_room_seed_binds_native_postgresql_uuid():
    migration = _load_migration()
    connection = _RecordingConnection()

    migration._seed_global_room(connection)

    compiled = connection.statement.compile(dialect=postgresql.dialect())
    assert "VALUES (%(id)s::UUID" in str(compiled)
    assert compiled.params["id"] == UUID("00000000-0000-0000-0000-000000000001")
    assert compiled.binds["id"].type.compile(dialect=postgresql.dialect()) == "UUID"
    assert compiled.params["kind"] == "all"
    assert compiled.params["title"] == "Everyone"
