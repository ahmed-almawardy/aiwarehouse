from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import SESSION_TTL, create_access_token, decrypt_session_token, encrypt_session_token, decode_access_claims
from app.models.entities import AccountSession, User

async def get_or_create_account_token(db: AsyncSession, user: User) -> str:
    # Locking the user row serializes simultaneous logins across all API workers.
    # The password was verified before this lock. Reject a concurrent reset,
    # identity change, deactivation or deletion before issuing a new token.
    locked = await db.scalar(select(User).where(
        User.id == user.id, User.is_active.is_(True),
        User.password_hash == user.password_hash, User.email == user.email,
    ).with_for_update().execution_options(populate_existing=True))
    if locked is None:
        raise HTTPException(401, "Incorrect email or password")
    now = datetime.now(timezone.utc)
    session = await db.get(AccountSession, user.id)
    if session and session.revoked_at is None and session.expires_at > now:
        try:
            token = decrypt_session_token(session.token_ciphertext)
            claims = decode_access_claims(token)
            if claims.get("sub") == str(user.id) and claims.get("jti") == str(session.session_id):
                return token
        except Exception:
            # Corrupt/undecryptable state fails closed and is replaced atomically.
            pass

    session_id = uuid4()
    token = create_access_token(user.id, session_id)
    expires_at = now + SESSION_TTL
    if session is None:
        session = AccountSession(
            user_id=user.id, session_id=session_id, token_ciphertext=encrypt_session_token(token),
            expires_at=expires_at, created_at=now, revoked_at=None,
        )
        db.add(session)
    else:
        session.session_id = session_id
        session.token_ciphertext = encrypt_session_token(token)
        session.expires_at = expires_at
        session.created_at = now
        session.revoked_at = None
    await db.commit()
    return token

