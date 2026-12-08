import asyncio
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import UUID, uuid4
import base64

import jwt
from cryptography.fernet import Fernet, InvalidToken as FernetInvalidToken
from pwdlib import PasswordHash

from app.core.config import settings

password_hash = PasswordHash.recommended()
SESSION_TTL = timedelta(days=7)

def hash_password(password: str) -> str:
    return password_hash.hash(password)

def verify_password(password: str, hashed: str) -> bool:
    return password_hash.verify(password, hashed)


# Argon2 costs ~150 ms of CPU. In async handlers run it in a worker thread (argon2 releases the GIL), so one
# sign-in never freezes every other request on the event loop.
_DUMMY_HASH = password_hash.hash("aiwarehouse-timing-equaliser")


async def hash_password_async(password: str) -> str:
    return await asyncio.to_thread(hash_password, password)


async def verify_password_async(password: str, hashed: str | None) -> bool:
    """Verify off the event loop. Unknown accounts are checked against a dummy hash so the response time
    does not reveal which emails are registered."""
    ok = await asyncio.to_thread(verify_password, password, hashed or _DUMMY_HASH)
    return ok and hashed is not None

def _fernet() -> Fernet:
    configured = settings.session_encryption_key.strip()
    if configured:
        try:
            return Fernet(configured.encode())
        except Exception as exc:
            raise RuntimeError("SESSION_ENCRYPTION_KEY must be a valid Fernet key") from exc
    if settings.app_env == "production":
        raise RuntimeError("SESSION_ENCRYPTION_KEY is required in production")
    # Local development convenience only; production must use a separately managed key.
    derived = base64.urlsafe_b64encode(sha256(settings.jwt_secret.encode()).digest())
    return Fernet(derived)

def validate_session_encryption_key() -> None:
    """Fail at startup if production session encryption is not configured correctly."""
    _fernet()

def encrypt_session_token(token: str) -> str:
    return _fernet().encrypt(token.encode()).decode()

def decrypt_session_token(ciphertext: str) -> str:
    try:
        return _fernet().decrypt(ciphertext.encode()).decode()
    except FernetInvalidToken as exc:
        raise ValueError("Stored account session cannot be decrypted; rotate the session") from exc

def create_access_token(user_id: UUID, session_id: UUID | None = None) -> str:
    now = datetime.now(timezone.utc)
    sid = session_id or uuid4()
    payload = {
        "sub": str(user_id),
        "jti": str(sid),
        "iat": now,
        "exp": now + SESSION_TTL,
        "iss": "aiwarehouse",
        "aud": "aiwarehouse-api",
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)

def decode_access_claims(token: str) -> dict:
    return jwt.decode(
        token, settings.jwt_secret, algorithms=[settings.jwt_algorithm],
        issuer="aiwarehouse", audience="aiwarehouse-api",
    )

def decode_access_token(token: str) -> UUID:
    return UUID(decode_access_claims(token)["sub"])
