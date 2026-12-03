"""Promote/demote an already registered account. Run from the backend container."""

import argparse
import asyncio

from sqlalchemy import select

from app.db.session import AsyncSessionLocal
from app.models.entities import User


async def main(email: str, role: str) -> None:
    async with AsyncSessionLocal() as session:
        # Match the API's stable lock order to protect the last privileged account
        # when multiple administrators perform role changes concurrently.
        privileged_users = (await session.scalars(
            select(User)
            # .where(User.role.in_(["admin", "dev"]))
            .order_by(User.id)
            .with_for_update()
        )).all()
        user = await session.scalar(
            select(User).where(User.email == email.lower()).with_for_update()
        )
        if user is None:
            raise SystemExit(f"No registered user found for {email!r}. Register first, then rerun.")
        if user.role in {"admin", "dev"} and role not in {"admin", "dev"}:
            if len(privileged_users) <= 1:
                raise SystemExit("At least one Admin or Dev account must remain in the system.")
        user.role = role
        await session.commit()
        print(f"Updated {user.email}: role={user.role}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("email")
    parser.add_argument("role", choices=["admin", "dev", "moderator", "normal"])
    args = parser.parse_args()
    asyncio.run(main(args.email, args.role))
