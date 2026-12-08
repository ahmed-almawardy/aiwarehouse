import asyncio
from uuid import uuid4
from pathlib import Path

import pytest
from fastapi import HTTPException, Response
from pydantic import ValidationError

from app.api import auth
from app.api.dependencies import require_admin_or_dev
from app.models.entities import User
from app.schemas import RegistrationRequest


def _async(function):
    """Password hashing runs in a worker thread (async helpers); stub them with a coroutine."""
    async def wrapper(*args):
        return function(*args)
    return wrapper


def test_registration_requires_phone_email_and_password_and_normalizes_phone():
    request = RegistrationRequest(
        phone=" +20 (100) 123-4567 ",
        email="New.User@example.com",
        password="secure-password-123",
    )
    assert request.phone == "+201001234567"
    assert str(request.email) == "New.User@example.com"


def test_registration_rejects_missing_or_invalid_phone_and_short_password():
    with pytest.raises(ValidationError):
        RegistrationRequest(email="user@example.com", password="secure-password-123")
    with pytest.raises(ValidationError):
        RegistrationRequest(phone="not-a-phone", email="user@example.com", password="secure-password-123")
    with pytest.raises(ValidationError):
        RegistrationRequest(phone="+201001234567", email="user@example.com", password="short")
    with pytest.raises(ValidationError):
        RegistrationRequest(phone="+201001234567", email="user@example.com", password="secure-password-123", role="admin")


def test_user_phone_is_nullable_for_old_accounts_and_has_unique_index():
    assert User.__table__.c.phone.nullable is True
    index = next(item for item in User.__table__.indexes if item.name == "uq_users_phone")
    assert index.unique is True


def test_registration_creates_inactive_normal_account_and_notifies_active_superadmins(monkeypatch):
    from app.models.entities import AdminNotification

    class ScalarsResult:
        def __init__(self, values):
            self.values = values
        def all(self):
            return self.values

    superadmins = [
        User(id=uuid4(), email="owner@example.com", role="admin", is_superadmin=True, is_active=True),
        User(id=uuid4(), email="owner-two@example.com", role="admin", is_superadmin=True, is_active=True),
    ]

    class FakeDb:
        def __init__(self):
            self.added = []
            self.committed = False
        async def scalar(self, statement):
            return None
        async def scalars(self, statement):
            return ScalarsResult(superadmins)
        def add(self, value):
            self.added.append(value)
        async def flush(self):
            next(item for item in self.added if isinstance(item, User)).id = uuid4()
        async def commit(self):
            self.committed = True
        async def refresh(self, value):
            return None
        async def rollback(self):
            return None

    monkeypatch.setattr(auth, "hash_password_async", _async(lambda value: f"hashed:{value}"))
    db = FakeDb()
    response = Response()
    payload = RegistrationRequest(
        phone="+20 100 123 4567", email="new@example.com", password="secure-password-123"
    )
    result = asyncio.run(auth.register(payload, db))

    created = next(item for item in db.added if isinstance(item, User))
    notifications = [item for item in db.added if isinstance(item, AdminNotification)]
    assert created.role == "normal"
    assert created.is_active is False
    assert created.is_superadmin is False
    assert created.email == "new@example.com"
    assert created.phone == "+201001234567"
    assert created.password_hash == "hashed:secure-password-123"
    assert result.phone == "+201001234567"
    assert result.role == "normal"
    assert result.is_active is False
    assert response.headers.get("set-cookie") is None
    assert db.committed is True
    assert len(notifications) == len(superadmins)
    assert {item.recipient_user_id for item in notifications} == {item.id for item in superadmins}
    for notification in notifications:
        assert notification.event_type == "user.registration_pending"
        assert notification.resource_type == "user_registration"
        assert notification.resource_id == created.id
        assert notification.payload["email"] == created.email
        assert notification.payload["phone"] == created.phone


def test_registration_rejects_duplicate_email_or_phone():
    class FakeDb:
        def __init__(self, duplicate_lookup):
            self.duplicate_lookup = duplicate_lookup
            self.lookups = 0
        async def scalar(self, statement):
            self.lookups += 1
            return object() if self.lookups == self.duplicate_lookup else None

    payload = RegistrationRequest(phone="+201001234567", email="taken@example.com", password="secure-password-123")
    for duplicate_lookup, expected_message in (
        (1, "email already exists"),
        (2, "phone number already exists"),
    ):
        with pytest.raises(HTTPException) as error:
            asyncio.run(auth.register(payload, FakeDb(duplicate_lookup)))
        assert error.value.status_code == 409
        assert expected_message in error.value.detail


def test_users_dashboard_api_dependency_allows_only_admin_and_dev():
    dependency = require_admin_or_dev

    async def check():
        for role in ("admin", "dev"):
            user = type("User", (), {"role": role})()
            assert await dependency(user) is user
        for role in ("moderator", "normal"):
            user = type("User", (), {"role": role})()
            with pytest.raises(HTTPException) as error:
                await dependency(user)
            assert error.value.status_code == 403

    asyncio.run(check())


def test_phone_registration_migration_is_next_alembic_revision():
    from pathlib import Path
    migration = Path(__file__).parents[1] / "alembic" / "versions" / "20261122_0005_user_phone_registration.py"
    source = migration.read_text(encoding="utf-8")
    assert 'revision = "20261122_0005"' in source
    assert 'down_revision = "20261122_0004"' in source
    assert 'op.add_column("users", sa.Column("phone", sa.String(length=32), nullable=True))' in source
    assert 'op.create_index("uq_users_phone", "users", ["phone"], unique=True)' in source


def test_dashboard_user_metrics_service_returns_counts_only_for_admin_and_dev():
    from app.services.dashboard_metrics import get_user_role_counts

    class Result:
        def __init__(self, rows):
            self.rows = rows
        def all(self):
            return self.rows

    class FakeDb:
        def __init__(self):
            self.execute_count = 0
        async def scalar(self, statement):
            return 5
        async def execute(self, statement):
            self.execute_count += 1
            return Result([("admin", 1), ("dev", 2), ("moderator", 3), ("normal", 4)])

    async def run():
        moderator_db = FakeDb()
        moderator_data = await get_user_role_counts(moderator_db, "moderator")
        assert moderator_data is None
        assert moderator_db.execute_count == 0  # no user-table aggregate query

        for role in ("admin", "dev"):
            privileged_db = FakeDb()
            privileged_data = await get_user_role_counts(privileged_db, role)
            assert privileged_data == {
                "total": 10, "admins": 1, "developers": 2, "moderators": 3, "normal": 4
            }
            assert privileged_db.execute_count == 1

    asyncio.run(run())


def test_registration_page_is_public_in_global_auth_middleware():
    from pathlib import Path
    middleware = Path(__file__).parents[2] / "app" / "middleware" / "auth.global.ts"
    source = middleware.read_text(encoding="utf-8")
    assert "to.path === '/register'" in source


def test_users_section_is_frontend_gated_by_admin_or_dev():
    from pathlib import Path
    dashboard = Path(__file__).parents[2] / "app" / "pages" / "admin" / "dashboard.vue"
    source = dashboard.read_text(encoding="utf-8")
    assert "canViewUsers.value = canManageMerchants.value" in source
    assert 'v-if="canViewUsers && metrics.users"' in source


def test_user_model_has_inactive_by_default_and_registration_migration_preserves_existing_accounts():
    assert User.__table__.c.is_active.nullable is False
    assert str(User.__table__.c.is_active.server_default.arg).lower() == "false"
    migration = Path(__file__).parents[1] / "alembic" / "versions" / "20261122_0006_user_activation_and_review.py"
    source = migration.read_text(encoding="utf-8")
    assert 'revision = "20261122_0006"' in source
    assert 'down_revision = "20261122_0005"' in source
    assert 'server_default=sa.true()' in source
    assert 'server_default=sa.false()' in source


def test_inactive_user_login_is_rejected_before_session_creation(monkeypatch):
    from app.schemas import Credentials

    inactive = User(
        id=uuid4(), email="pending@example.com", password_hash="hashed",
        role="normal", is_active=False,
    )

    class FakeDb:
        async def scalar(self, statement):
            return inactive

    monkeypatch.setattr(auth, "verify_password_async", _async(lambda password, stored: True))
    with pytest.raises(HTTPException) as error:
        asyncio.run(auth.login(Credentials(email="pending@example.com", password="secure-password-123"), Response(), FakeDb()))
    assert error.value.status_code == 403
    assert "awaiting administrator approval" in error.value.detail


def test_user_review_update_schema_only_allows_normal_moderator_admin_roles():
    from app.schemas import UserAccessUpdate

    valid = UserAccessUpdate(role="admin", is_active=True, is_superadmin=True)
    assert valid.role == "admin" and valid.is_active and valid.is_superadmin
    with pytest.raises(ValidationError):
        UserAccessUpdate(role="dev", is_active=True, is_superadmin=False)
    with pytest.raises(ValidationError):
        UserAccessUpdate(role="moderator", is_active=True, is_superadmin=True)


def test_inactive_accounts_are_rejected_by_auth_dependency_and_notification_websocket():
    from pathlib import Path
    from app.api import dependencies

    source = Path(__file__).parents[1] / "app" / "api" / "dependencies.py"
    assert "if not bool(user.is_active)" in source.read_text(encoding="utf-8")
    admin_source = (Path(__file__).parents[1] / "app" / "api" / "admin.py").read_text(encoding="utf-8")
    assert "not bool(user.is_active)" in admin_source
    assert '"user.registration_pending"' in (Path(__file__).parents[1] / "app" / "api" / "auth.py").read_text(encoding="utf-8")


def test_registration_review_modal_and_notification_open_handler_are_wired():
    root = Path(__file__).parents[2]
    shell = (root / "app" / "components" / "AdminShell.vue").read_text(encoding="utf-8")
    modal = (root / "app" / "components" / "UserRegistrationReviewModal.vue").read_text(encoding="utf-8")
    assert "user_registration" in shell
    assert "UserRegistrationReviewModal" in shell
    assert "updateUserAccess" in modal
    assert "Superadmin" in modal
    assert "A superadmin can delegate all actions" in modal


def test_registration_fails_closed_when_no_active_superadmin_can_review(monkeypatch):
    class ScalarsResult:
        def all(self):
            return []

    class FakeDb:
        def __init__(self):
            self.added = []
            self.rolled_back = False
        async def scalar(self, statement):
            return None
        async def scalars(self, statement):
            return ScalarsResult()
        def add(self, item):
            self.added.append(item)
        async def flush(self):
            self.added[0].id = uuid4()
        async def rollback(self):
            self.rolled_back = True

    monkeypatch.setattr(auth, "hash_password_async", _async(lambda value: "hashed"))
    db = FakeDb()
    request = RegistrationRequest(phone="+201001234567", email="pending@example.com", password="secure-password-123")
    with pytest.raises(HTTPException) as error:
        asyncio.run(auth.register(request, db))
    assert error.value.status_code == 503
    assert db.rolled_back is True



def test_current_user_dependency_rejects_inactive_account_even_with_valid_session(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app.api import dependencies
    from app.models.entities import AccountSession

    user_id = uuid4()
    session_id = uuid4()
    inactive = User(id=user_id, email="pending@example.com", role="normal", is_active=False)
    account_session = AccountSession(
        user_id=user_id, session_id=session_id, token_ciphertext="encrypted",
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1), revoked_at=None,
    )

    class FakeDb:
        async def get(self, model, identity):
            return account_session if model is AccountSession else None
        async def scalar(self, statement):
            return inactive

    monkeypatch.setattr(dependencies, "decode_access_claims", lambda token: {"sub": str(user_id), "jti": str(session_id)})
    from starlette.requests import Request
    request = Request({
        "type": "http", "http_version": "1.1", "method": "GET", "scheme": "http",
        "path": "/api/v1/chat/conversations", "raw_path": b"/api/v1/chat/conversations",
        "query_string": b"", "headers": [(b"cookie", b"aiw_session=valid-token")],
        "server": ("test", 80), "client": ("test", 1000),
    })
    with pytest.raises(HTTPException) as error:
        asyncio.run(dependencies.get_current_user(request, FakeDb()))
    assert error.value.status_code == 403
    assert "awaiting administrator approval" in error.value.detail
