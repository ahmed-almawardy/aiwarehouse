from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.core import security
from app.core.config import settings


def test_account_token_has_exact_seven_day_expiry_and_session_id(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret", "test-secret-with-more-than-32-characters")
    user_id, session_id = uuid4(), uuid4()
    before = datetime.now(timezone.utc)
    token = security.create_access_token(user_id, session_id)
    claims = security.decode_access_claims(token)
    after = datetime.now(timezone.utc)

    assert claims["sub"] == str(user_id)
    assert claims["jti"] == str(session_id)
    expiry = datetime.fromtimestamp(claims["exp"], timezone.utc)
    issued = datetime.fromtimestamp(claims["iat"], timezone.utc)
    assert timedelta(days=7) - timedelta(seconds=1) <= expiry - issued <= timedelta(days=7) + timedelta(seconds=1)
    assert before - timedelta(seconds=1) <= issued <= after
    assert claims["iss"] == "aiwarehouse"
    assert claims["aud"] == "aiwarehouse-api"


def test_session_token_is_encrypted_and_round_trips(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "session_encryption_key", "")
    monkeypatch.setattr(settings, "jwt_secret", "local-test-secret-that-is-long-enough")
    token = security.create_access_token(uuid4(), uuid4())
    encrypted = security.encrypt_session_token(token)
    assert token not in encrypted
    assert security.decrypt_session_token(encrypted) == token


def test_production_requires_separate_encryption_key(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "session_encryption_key", "")
    try:
        security.encrypt_session_token("not-a-real-token")
    except RuntimeError as exc:
        assert "SESSION_ENCRYPTION_KEY" in str(exc)
    else:
        raise AssertionError("Production must reject missing session encryption key")


def test_login_reuses_existing_active_account_token(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from app.core.account_sessions import get_or_create_account_token

    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "session_encryption_key", "")
    monkeypatch.setattr(settings, "jwt_secret", "local-test-secret-that-is-long-enough")
    user = SimpleNamespace(id=uuid4(), email="user@example.com", password_hash="verified")

    class FakeDb:
        def __init__(self):
            self.session = None
            self.commits = 0
        async def scalar(self, statement):
            return user  # represents SELECT user ... FOR UPDATE
        async def get(self, model, key):
            return self.session
        def add(self, value):
            self.session = value
        async def commit(self):
            self.commits += 1

    async def scenario():
        db = FakeDb()
        first = await get_or_create_account_token(db, user)
        commit_count = db.commits
        second = await get_or_create_account_token(db, user)
        assert first == second
        assert db.commits == commit_count
        assert db.session.user_id == user.id
        assert db.session.revoked_at is None
    asyncio.run(scenario())


def test_expired_account_session_is_replaced(monkeypatch):
    import asyncio
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace
    from app.core.account_sessions import get_or_create_account_token

    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "session_encryption_key", "")
    monkeypatch.setattr(settings, "jwt_secret", "local-test-secret-that-is-long-enough")
    user = SimpleNamespace(id=uuid4(), email="user@example.com", password_hash="verified")

    class FakeDb:
        def __init__(self):
            self.session = SimpleNamespace(
                user_id=user.id, session_id=uuid4(),
                token_ciphertext=security.encrypt_session_token(security.create_access_token(user.id)),
                expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
                created_at=datetime.now(timezone.utc) - timedelta(days=8), revoked_at=None,
            )
        async def scalar(self, statement): return user
        async def get(self, model, key): return self.session
        def add(self, value): self.session = value
        async def commit(self): pass

    async def scenario():
        db = FakeDb()
        old_id = db.session.session_id
        token = await get_or_create_account_token(db, user)
        claims = security.decode_access_claims(token)
        assert claims["jti"] != str(old_id)
        assert db.session.session_id != old_id
        assert db.session.expires_at > datetime.now(timezone.utc)
    asyncio.run(scenario())
