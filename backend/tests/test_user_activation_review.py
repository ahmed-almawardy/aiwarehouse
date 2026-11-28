import asyncio
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.models.entities import AccountSession, User
from app.schemas.auth import UserAccessUpdate


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


class _FakeDb:
    def __init__(self, active_superadmins, target, account_session=None):
        self.active_superadmins = active_superadmins
        self.target = target
        self.account_session = account_session
        self.committed = False
        self.refreshed = False

    async def scalars(self, statement):
        return _Rows(self.active_superadmins)

    async def scalar(self, statement):
        return self.target

    async def get(self, model, identity, with_for_update=False):
        if model is AccountSession:
            return self.account_session
        return None

    async def commit(self):
        self.committed = True

    async def refresh(self, value):
        self.refreshed = True



def test_superadmin_review_can_activate_user_and_assign_allowed_role():
    from app.api.admin import update_user_access

    actor = User(id=uuid4(), email="owner@example.com", role="admin", is_superadmin=True, is_active=True)
    target = User(
        id=uuid4(), email="new@example.com", phone="+201001234567",
        role="normal", is_superadmin=False, is_active=False,
    )
    db = _FakeDb([actor], target)
    payload = UserAccessUpdate(role="moderator", is_active=True, is_superadmin=False)

    result = asyncio.run(update_user_access(target.id, payload, db, actor))

    assert target.role == "moderator"
    assert target.is_active is True
    assert target.is_superadmin is False
    assert result.is_active is True
    assert result.role == "moderator"
    assert db.committed and db.refreshed


def test_superadmin_review_can_grant_superadmin_only_with_admin_role():
    from app.api.admin import update_user_access

    actor = User(id=uuid4(), email="owner@example.com", role="admin", is_superadmin=True, is_active=True)
    target = User(id=uuid4(), email="new-admin@example.com", role="normal", is_active=False)
    db = _FakeDb([actor], target)
    payload = UserAccessUpdate(role="admin", is_active=True, is_superadmin=True)

    result = asyncio.run(update_user_access(target.id, payload, db, actor))

    assert target.role == "admin"
    assert target.is_active is True
    assert target.is_superadmin is True
    assert result.is_superadmin is True


def test_deactivating_existing_user_revokes_account_wide_session():
    from app.api.admin import update_user_access

    actor = User(id=uuid4(), email="owner@example.com", role="admin", is_superadmin=True, is_active=True)
    target = User(id=uuid4(), email="staff@example.com", role="moderator", is_active=True)
    session = AccountSession(
        user_id=target.id, session_id=uuid4(), token_ciphertext="encrypted",
        expires_at=datetime.now(timezone.utc), created_at=datetime.now(timezone.utc),
    )
    db = _FakeDb([actor], target, account_session=session)
    payload = UserAccessUpdate(role="moderator", is_active=False, is_superadmin=False)

    asyncio.run(update_user_access(target.id, payload, db, actor))

    assert target.is_active is False
    assert session.revoked_at is not None
    assert db.committed


def test_superadmin_cannot_deactivate_or_demote_their_own_account():
    from app.api.admin import update_user_access

    actor = User(id=uuid4(), email="owner@example.com", role="admin", is_superadmin=True, is_active=True)
    db = _FakeDb([actor], actor)
    payload = UserAccessUpdate(role="admin", is_active=False, is_superadmin=True)

    with pytest.raises(HTTPException) as error:
        asyncio.run(update_user_access(actor.id, payload, db, actor))

    assert error.value.status_code == 409
    assert db.committed is False
