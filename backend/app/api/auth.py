from datetime import datetime, timezone
from uuid import UUID
import jwt

from fastapi import APIRouter, Depends, HTTPException, Response, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.core.config import settings
from app.core.security import SESSION_TTL, decode_access_claims, hash_password_async, verify_password_async
from app.core.account_sessions import get_or_create_account_token
from app.db.session import get_db
from app.models.entities import AccountSession, AdminNotification, User
from app.schemas import (Credentials, SignUpRequest, UserView)

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])

def set_session_cookie(response: Response, token: str):
    response.set_cookie(
        key="aiw_session", value=token, httponly=True, secure=settings.cookie_secure,
        samesite=settings.cookie_samesite, max_age=int(SESSION_TTL.total_seconds()), path="/",
    )

def _user_view(user: User) -> UserView:
    return UserView(id=str(user.id), email=user.email, phone=user.phone, role=user.role, is_superadmin=bool(user.is_superadmin), is_active=bool(user.is_active), created_at=user.created_at)


@router.post("/register", response_model=UserView, status_code=201)
async def register(data: SignUpRequest, db: AsyncSession = Depends(get_db)):
    email = str(data.email).strip().lower()
    phone = data.phone
    existing_email = await db.scalar(select(User).where(User.email == email))
    if existing_email:
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    # Accounts from before the fixed +2 may have the same number as 010…, 2010… or 002010….
    existing_phone = await db.scalar(select(User).where(User.phone.in_([phone, phone[1:], phone[2:], f"00{phone[1:]}"])).limit(1))
    if existing_phone:
        raise HTTPException(status_code=409, detail="An account with this phone number already exists")

    # Public registration never creates a session. A superadmin must review and
    # activate the account before it can authenticate or call protected APIs.
    user = User(
        email=email, phone=phone, password_hash=await hash_password_async(data.password),
        role="normal", is_superadmin=False, is_active=False,
    )
    db.add(user)
    try:
        await db.flush()
        superadmins = (await db.scalars(
            select(User).where(
                User.role == "admin", User.is_superadmin.is_(True), User.is_active.is_(True)
            ).order_by(User.id)
        )).all()
        if not superadmins:
            raise HTTPException(
                status_code=503,
                detail="Registration is temporarily unavailable because no active Admin superadmin is configured.",
            )
        for admin in superadmins:
            db.add(AdminNotification(
                recipient_user_id=admin.id,
                event_type="user.registration_pending",
                title="New user registration awaiting approval",
                message=f"{email} registered and is waiting for account activation.",
                resource_type="user_registration",
                resource_id=user.id,
                payload={
                    "user_id": str(user.id), "email": user.email, "phone": user.phone,
                    "role": user.role, "is_active": user.is_active,
                },
            ))
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        conflict_email = await db.scalar(select(User.id).where(User.email == email))
        conflict_phone = await db.scalar(select(User.id).where(User.phone == phone))
        if conflict_email:
            raise HTTPException(status_code=409, detail="An account with this email already exists") from exc
        if conflict_phone:
            raise HTTPException(status_code=409, detail="An account with this phone number already exists") from exc
        raise
    except Exception:
        await db.rollback()
        raise
    await db.refresh(user)
    return _user_view(user)

@router.post("/login", response_model=UserView)
async def login(data: Credentials, response: Response, db: AsyncSession = Depends(get_db)):
    user = await db.scalar(select(User).where(User.email == str(data.email).lower()))
    if not await verify_password_async(data.password, user.password_hash if user else None) or user is None:
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    if not bool(user.is_active):
        raise HTTPException(
            status_code=403,
            detail="Your account is awaiting administrator approval or has been deactivated.",
        )
    token = await get_or_create_account_token(db, user)
    set_session_cookie(response, token)
    return _user_view(user)

@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    token = request.cookies.get("aiw_session")
    if token:
        try:
            claims = decode_access_claims(token)
            user_id = claims.get("sub")
            session_id = claims.get("jti")
            if user_id and session_id:
                session = await db.get(AccountSession, UUID(user_id))
                if session and str(session.session_id) == str(session_id):
                    session.revoked_at = datetime.now(timezone.utc)
                    await db.commit()
        except (jwt.InvalidTokenError, ValueError, KeyError):
            # An invalid cookie cannot identify a session to revoke; clear it locally.
            pass
    response.delete_cookie("aiw_session", path="/", secure=settings.cookie_secure, samesite=settings.cookie_samesite)
    response.status_code = 204
    return response

@router.get("/me", response_model=UserView)
async def me(user: User = Depends(get_current_user)):
    return _user_view(user)
