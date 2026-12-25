"""User directory mutations, session invalidation and access boundaries."""
import asyncio
import os
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api import admin, auth
from app.core.account_sessions import get_or_create_account_token
from app.core.security import hash_password_async, verify_password_async
from app.db.base import Base
from app.db.session import get_db
from app.models.entities import AccountSession, User
from app.schemas.user import ManagedUserCreate, ManagedUserPatch

USERS = "/api/v1/admin/users"
LOGIN = "/api/v1/auth/login"
ME = "/api/v1/auth/me"
PASSWORD = "sample-test-password"
NEW = {"email": "New@example.com", "password": PASSWORD, "phone": "+20 (100) 123-4567"}


@pytest.mark.parametrize("fields", [
    {}, {"email": "bad"}, {"phone": "123"}, {"phone": "01012345678"}, {"phone": "+966512345678"}, {"password": "short"}, {"role": "unknown"},
    {"is_active": "false"}, {"password_hash": "unsafe"}, {"is_superadmin": None}, {"email": None},
])
def test_reject_invalid_patch(fields):
    with pytest.raises(ValidationError):
        ManagedUserPatch.model_validate(fields)


def test_creation_uses_registration_validation():
    assert ManagedUserCreate(**NEW).phone == "+201001234567"
    with pytest.raises(ValidationError):
        ManagedUserCreate(**NEW, password_hash="unsafe")


@pytest_asyncio.fixture
async def accounts():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Requires PostgreSQL TEST_DATABASE_URL")
    # Use a unique schema. Existing development and test tables are never cleared.
    schema = "accounts_" + uuid4().hex
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    async with engine.begin() as conn:
        await conn.execute(text(f"CREATE SCHEMA {schema}"))
        await conn.run_sync(Base.metadata.create_all)
    try:
        async def sessions():
            async with factory() as db:
                yield db

        app = FastAPI()
        app.include_router(auth.router)
        app.include_router(admin.router)
        app.dependency_overrides[get_db] = sessions
        password_hash = await hash_password_async(PASSWORD)
        async with factory() as db:
            users = {
                name: User(email=f"{name}@example.com", role="admin" if name == "owner" else name,
                           is_active=True, is_superadmin=name == "owner", password_hash=password_hash)
                for name in ("owner", "admin", "moderator", "normal", "dev")
            }
            db.add_all(users.values())
            await db.commit()

        def client():
            return AsyncClient(transport=ASGITransport(app=app), base_url="https://test")

        yield client, users, factory
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        await engine.dispose()


async def sign_in(client, email, password=PASSWORD):
    res = await client.post(LOGIN, json={"email": email, "password": password})
    assert res.status_code == 200


@pytest.mark.parametrize("manager", ["owner", "dev"])
async def test_account_lifecycle(accounts, manager):
    client, users, factory = accounts
    async with client() as api, client() as member:
        await sign_in(api, users[manager].email)
        result = await api.post(USERS, json=NEW)
        assert result.status_code == 201
        view = result.json()
        assert view["email"] == "new@example.com" and view["phone"] == "+201001234567"
        assert view["role"] == "normal" and view["is_active"] and not view["is_superadmin"]
        assert "password" not in result.text
        uid = UUID(view["id"])
        path = f"{USERS}/{uid}"
        async with factory() as db:
            stored = await db.get(User, uid)
            assert stored.password_hash != PASSWORD and await verify_password_async(PASSWORD, stored.password_hash)
        await sign_in(member, view["email"])
        for collision in ({"email": "NEW@example.com", "phone": "+201112345678"}, {"email": "else@example.com"}):
            assert (await api.post(USERS, json={**NEW, **collision})).status_code == 409
        assert (await api.patch(path, json={"email": users["admin"].email, "role": "admin"})).status_code == 409
        assert (await member.get(ME)).json()["role"] == "normal"
        assert (await api.patch(path, json={"phone": "+2 011-5557-7770"})).json()["phone"] == "+201155577770"
        assert (await member.get(ME)).status_code == 200
        async with factory() as db:
            before_reset = await db.get(User, uid)
            assert (await api.patch(path, json={"password": "new-test-password"})).status_code == 200
            with pytest.raises(HTTPException) as error:
                await get_or_create_account_token(db, before_reset)
            assert error.value.status_code == 401
        assert (await member.get(ME)).status_code == 401
        assert (await member.post(LOGIN, json=NEW)).status_code == 401
        await sign_in(member, view["email"], "new-test-password")
        updated = await api.patch(path, json={"email": "updated@example.com", "role": "moderator", "is_active": False})
        assert updated.json()["role"] == "moderator"
        assert (await member.get(ME)).status_code == 401
        assert (await member.post(LOGIN, json={"email": "updated@example.com", "password": "new-test-password"})).status_code == 403
        assert (await api.patch(path, json={"is_active": True})).status_code == 200
        await sign_in(member, "updated@example.com", "new-test-password")
        assert (await api.delete(path)).status_code == 204
        assert (await member.get(ME)).status_code == 401
        assert (await api.delete(path)).status_code == 404
        async with factory() as db:
            assert await db.get(AccountSession, uid) is None
            assert await db.get(User, uid) is None


async def test_access_boundaries_including_legacy_routes(accounts):
    client, users, _ = accounts
    owner = f"{USERS}/{users['owner'].id}"
    developer = f"{USERS}/{users['dev'].id}"
    async with client() as api:
        assert (await api.post(USERS, json=NEW)).status_code == 401
        for name in ("admin", "normal", "moderator"):
            await sign_in(api, users[name].email)
            assert (await api.get(USERS)).status_code == (200 if name == "admin" else 403)
            assert (await api.post(USERS, json=NEW)).status_code == 403
            assert (await api.patch(owner, json={"password": PASSWORD})).status_code == 403
            assert (await api.patch(owner + "/role", json={"role": "dev"})).status_code == 403
            assert (await api.delete(owner)).status_code == 403
        await sign_in(api, users["owner"].email)
        assert (await api.delete(owner)).status_code == 409
        assert (await api.post(USERS, json={**NEW, "role": "dev"})).status_code == 403
        assert (await api.patch(developer + "/access", json={"role": "normal", "is_active": True})).status_code == 403
        assert (await api.delete(developer)).status_code == 403
        await sign_in(api, users["dev"].email)
        assert (await api.delete(developer)).status_code == 409
        assert (await api.delete(owner)).status_code == 409
        assert (await api.patch(owner, json={"is_active": False})).status_code == 409
        assert (await api.patch(owner + "/superadmin", json={"is_superadmin": False})).status_code == 409
        assert (await api.post(USERS, json={**NEW, "is_superadmin": True})).status_code == 422
        assert (await api.post(USERS, json={**NEW, "role": "dev"})).status_code == 201


async def test_concurrent_deletions_keep_one_superadmin(accounts):
    client, users, factory = accounts
    async with client() as api:
        await sign_in(api, users["dev"].email)
        second = await api.post(USERS, json={**NEW, "role": "admin", "is_superadmin": True})
        ids = [users["owner"].id, second.json()["id"]]
        results = await asyncio.gather(*(api.delete(f"{USERS}/{uid}") for uid in ids))
        assert sorted(r.status_code for r in results) == [204, 409]
        async with factory() as db:
            assert len((await db.scalars(select(User).where(User.is_superadmin, User.is_active))).all()) == 1


@pytest.mark.parametrize("saved", ["+201001234567", "201001234567", "01001234567", "00201001234567"])
async def test_sign_up_knows_the_same_mobile_saved_without_the_fixed_plus_two(accounts, saved):
    client, _users, factory = accounts
    async with factory() as db:
        db.add(User(email="earlier@example.com", phone=saved, password_hash="x", role="normal", is_active=True))
        await db.commit()
    body = {"email": "again@example.com", "password": PASSWORD, "phone": "+201001234567"}
    async with client() as api:
        refused = await api.post("/api/v1/auth/register", json=body)
        assert refused.status_code == 409 and "phone number already exists" in refused.json()["detail"]
        assert (await api.post("/api/v1/auth/register", json={**body, "phone": "01001234568"})).status_code == 422  # never without it
        created = await api.post("/api/v1/auth/register", json={**body, "phone": "+201001234568"})
        assert created.status_code == 201 and created.json()["phone"] == "+201001234568"


@pytest.mark.parametrize("saved", ["+201001234567", "201001234567", "01001234567", "00201001234567"])
async def test_the_users_page_knows_the_same_mobile_saved_without_the_fixed_plus_two(accounts, saved):
    client, _users, factory = accounts
    async with factory() as db:
        earlier = User(email="earlier@example.com", phone=saved, password_hash="x", role="normal", is_active=True)
        db.add(earlier)
        await db.commit()
    async with client() as api:
        assert (await api.post(LOGIN, json={"email": "owner@example.com", "password": PASSWORD})).status_code == 200
        assert (await api.post(USERS, json=NEW)).status_code == 409
        other = await api.post(USERS, json={**NEW, "phone": "+201001234568"})
        assert other.status_code == 201
        assert (await api.patch(f"{USERS}/{other.json()['id']}", json={"phone": "+201001234567"})).status_code == 409
        # Changing something else keeps an older number as it is; the account itself may get its own number with +2.
        kept = await api.patch(f"{USERS}/{earlier.id}", json={"role": "moderator"})
        assert kept.status_code == 200 and kept.json()["phone"] == saved
        assert (await api.patch(f"{USERS}/{earlier.id}", json={"phone": "+201001234567"})).json()["phone"] == "+201001234567"
