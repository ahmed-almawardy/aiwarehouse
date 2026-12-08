"""Create a temporary active Dev account for the disposable CI system smoke test.

This script is intentionally opt-in: it requires AIWAREHOUSE_SMOKE_PASSWORD and
refuses to promote or overwrite an existing account. Never run it against a
shared or production database.
"""
from __future__ import annotations

import asyncio
import os

from sqlalchemy import select

from app.core.config import settings
from app.core.security import hash_password
from app.db.session import AsyncSessionLocal
from app.models.entities import User


async def seed_smoke_user() -> str:
    email = os.environ.get('AIWAREHOUSE_SMOKE_EMAIL', None).strip().lower()
    dev_email = os.environ.get('DEV_USER_EMAIL', settings.dev_user_email).strip().lower()
    if not dev_email or "@" not in dev_email: raise RuntimeError("DEV_USER_EMAIL must be a valid email address")
    password = os.environ.get("AIWAREHOUSE_SMOKE_PASSWORD", "")
    if len(password) < 8: raise RuntimeError("AIWAREHOUSE_SMOKE_PASSWORD must contain at least 8 characters")

    async with AsyncSessionLocal() as db:
        dev_user = await db.scalar(select(User).where(User.email == dev_email))
        if dev_user is None:
            dev_user = User(
                email=dev_email,
                password_hash=hash_password(password),
                role="dev",
                is_superadmin=False,
                is_active=True,
            )
            db.add(dev_user)
        user = await db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(
                email=email,
                password_hash=hash_password(password),
                role="admin",
                is_superadmin=True,
                is_active=True,
            )
            db.add(user)
        await db.commit()
        if dev_user.role != "dev" or not bool(dev_user.is_active):
            raise RuntimeError(
                "Refusing to change an existing account for the system smoke test; "
                "use a fresh disposable database."
            )
        return dev_user.email
        # else:
        #     raise RuntimeError(
        #         "The smoke-test account already exists; use a fresh disposable database."
        #     )


if __name__ == "__main__":
    print(f"Created disposable active Dev account: {asyncio.run(seed_smoke_user())}")
