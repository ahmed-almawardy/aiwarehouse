from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import User


async def get_user_role_counts(db: AsyncSession, actor_role: str) -> dict[str, int] | None:
    """Return account totals only to Admin/Dev users.

    A None result means the caller must omit all user metrics from its response.
    The role check lives in the service as defense in depth, in addition to the
    API route's authentication dependency and frontend conditional rendering.
    """
    if actor_role not in {"admin", "dev"}:
        return None

    rows = (await db.execute(
        select(User.role, func.count(User.id)).group_by(User.role)
    )).all()
    counts = {str(role): int(count) for role, count in rows}
    return {
        "total": sum(counts.values()),
        "admins": counts.get("admin", 0),
        "developers": counts.get("dev", 0),
        "moderators": counts.get("moderator", 0),
        "normal": counts.get("normal", 0),
    }
