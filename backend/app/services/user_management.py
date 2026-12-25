"""Account mutations shared by the admin REST and realtime routes."""
from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import can_manage_application_roles
from app.core.security import hash_password_async
from app.models.entities import AccountSession, AdminNotification, ProductCreationRequest, User
from app.schemas.user import ManagedUserCreate, ManagedUserPatch, UserView


def user_view(user: User) -> UserView:
    return UserView(
        id=str(user.id), email=user.email, phone=user.phone, role=user.role,
        is_superadmin=bool(user.is_superadmin), is_active=bool(user.is_active),
        created_at=user.created_at,
    )


def check_manager(actor: User, role: str | None) -> None:
    if not actor.is_active or not can_manage_application_roles(actor.role, actor.is_superadmin):
        raise HTTPException(403, "User management requires a superadmin or Dev account.")
    if role == "dev" and actor.role != "dev":
        raise HTTPException(403, "Dev accounts can only be managed by another Dev.")


async def lock_managers(db: AsyncSession, actor: User) -> list[User]:
    # Lock in one order for all mutations. Refresh the actor in case another
    # operator changed their privileges while this transaction was waiting.
    managers = (await db.scalars(select(User).where(
        User.is_active.is_(True),
        or_(User.role == "dev", and_(User.role == "admin", User.is_superadmin.is_(True))),
    ).order_by(User.id).with_for_update().execution_options(populate_existing=True))).all()
    if not any(row.id == actor.id for row in managers):
        raise HTTPException(403, "User management access is no longer active.")
    return managers


async def check_phone(db: AsyncSession, phone: str | None, user_id: UUID | None = None) -> None:
    """409 when another account has this mobile (+2010…), also as it was saved before the fixed +2: 010…, 2010… or 002010…."""
    if phone and await db.scalar(select(User.id).where(
        User.id != user_id if user_id else True, User.phone.in_([phone, phone[1:], phone[2:], f"00{phone[1:]}"]),
    ).limit(1)):
        raise HTTPException(409, "An account with this phone number already exists")


async def commit_change(db: AsyncSession, user: User, *, deleting: bool = False) -> None:
    email, phone, user_id = user.email, user.phone, user.id
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if not deleting:
            if await db.scalar(select(User.id).where(User.id != user_id, func.lower(User.email) == email)):
                raise HTTPException(409, "An account with this email already exists") from exc
            if phone and await db.scalar(select(User.id).where(User.id != user_id, User.phone == phone)):
                raise HTTPException(409, "An account with this phone number already exists") from exc
        raise HTTPException(409, "This account conflicts with existing records.") from exc


def check_superadmin(role: str, flag: bool) -> None:
    if flag and role != "admin":
        raise HTTPException(422, "Only users with the Admin role can be superadmins.")


async def create_account(db: AsyncSession, actor: User, data: ManagedUserCreate) -> UserView:
    check_manager(actor, data.role)
    check_superadmin(data.role, data.is_superadmin)
    password_hash = await hash_password_async(data.password)
    await lock_managers(db, actor)
    check_manager(actor, data.role)
    await check_phone(db, data.phone)
    user = User(
        email=str(data.email).lower(), phone=data.phone, password_hash=password_hash,
        role=data.role, is_active=data.is_active, is_superadmin=data.is_superadmin,
    )
    db.add(user)
    await commit_change(db, user)
    return user_view(user)


async def change_account(
    db: AsyncSession, actor: User, user_id: UUID, patch: ManagedUserPatch | None,
) -> UserView:
    """A missing patch means delete. All other callers supply validated, explicit fields."""
    check_manager(actor, patch.role if patch else None)
    if user_id == actor.id:
        raise HTTPException(409, "You cannot change or delete your own account here.")
    new_hash = await hash_password_async(patch.password) if patch and patch.password else None
    managers = await lock_managers(db, actor)
    target = await db.scalar(select(User).where(User.id == user_id).with_for_update()
                             .execution_options(populate_existing=True))
    if target is None:
        raise HTTPException(404, "User not found")
    check_manager(actor, target.role)
    changes = patch.model_dump(exclude_unset=True, exclude={"password"}) if patch else {}
    if "email" in changes:
        changes["email"] = changes["email"].lower()
    role = changes.get("role", target.role)
    active = changes.get("is_active", target.is_active)
    superadmin = changes.get("is_superadmin", target.is_superadmin)
    check_manager(actor, role)
    check_superadmin(role, superadmin)
    if (target.is_active and target.role == "admin" and target.is_superadmin
            and (patch is None or not (active and superadmin))
            and not any(row.role == "admin" and row.id != user_id for row in managers)):
        raise HTTPException(409, "At least one active superadmin account must remain configured.")

    if patch is None:
        previous = user_view(target)
        # Notifications refer to these resources by UUID without foreign keys.
        requests = select(ProductCreationRequest.id).where(ProductCreationRequest.moderator_user_id == user_id)
        await db.execute(delete(AdminNotification).where(or_(
            and_(AdminNotification.resource_type == "user_registration", AdminNotification.resource_id == user_id),
            and_(AdminNotification.resource_type == "product_approval", AdminNotification.resource_id.in_(requests)),
        )).execution_options(synchronize_session=False))
        await db.delete(target)
        await commit_change(db, target, deleting=True)
        return previous

    await check_phone(db, changes.get("phone"), target.id)
    revoke = new_hash is not None or not active or any(
        field in changes and changes[field] != getattr(target, field)
        for field in ("email", "role", "is_superadmin")
    )
    if new_hash is not None:
        target.password_hash = new_hash
    for field, value in changes.items():
        setattr(target, field, value)
    if revoke:
        session = await db.get(AccountSession, target.id, with_for_update=True)
        if session and session.revoked_at is None:
            session.revoked_at = datetime.now(timezone.utc)
    await commit_change(db, target)
    await db.refresh(target)
    return user_view(target)
