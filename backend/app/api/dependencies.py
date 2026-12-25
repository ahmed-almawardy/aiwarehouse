from uuid import UUID
from datetime import datetime, timezone

import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_access_claims
from app.db.session import get_db
from app.models.entities import User, AccountSession
from app.core.permissions import can_manage_application_roles, normalize_role


async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> User:
    token = request.cookies.get("aiw_session")
    if token:
        try:
            claims = decode_access_claims(token)
            user_id = UUID(claims["sub"])
            session = await db.get(AccountSession, user_id)
            if (session is None or session.revoked_at is not None or
                str(session.session_id) != str(claims.get("jti")) or
                session.expires_at <= datetime.now(timezone.utc)):
                raise HTTPException(status_code=401, detail="Account session is no longer active")
        except (jwt.InvalidTokenError, ValueError, KeyError):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session")
        user = await db.scalar(select(User).where(User.id == user_id))
        if user:
            if not bool(user.is_active):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Your account is awaiting administrator approval or has been deactivated.",
                )
            return user
        raise HTTPException(status_code=401, detail="User session not found")


    raise HTTPException(status_code=401, detail="Sign in required")


def require_roles(*allowed_roles: str):
    """Create a server-side RBAC dependency. Roles are loaded from PostgreSQL, not JWT claims."""
    allowed = frozenset(role.lower() for role in allowed_roles)

    async def dependency(user: User = Depends(get_current_user)) -> User:
        role = normalize_role(user.role)
        if role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your account role does not allow this operation.",
            )
        return user

    return dependency


require_product_editor = require_roles("admin", "dev", "moderator")
require_admin_or_dev = require_roles("admin", "dev")
require_chatbot_access = require_roles("dev", "admin", "moderator")


async def require_superadmin(user: User = Depends(get_current_user)) -> User:
    """Only explicitly flagged Admin accounts may review moderator product requests."""
    if normalize_role(user.role) != "admin" or not bool(user.is_superadmin):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superadmin accounts can review product creation requests.",
        )
    return user


async def require_user_manager(user: User = Depends(get_current_user)) -> User:
    if not user.is_active or not can_manage_application_roles(user.role, user.is_superadmin):
        raise HTTPException(403, "User management requires a superadmin or Dev account.")
    return user
