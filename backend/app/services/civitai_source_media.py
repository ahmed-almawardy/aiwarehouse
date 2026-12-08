"""Short-lived, HMAC-signed URLs for private source images sent to Civitai workers.

Only one explicitly signed image path can be fetched. The endpoint never exposes
an uploads directory listing or accepts arbitrary filesystem paths.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from app.core.config import settings

TOKEN_VERSION = 1
ALLOWED_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


class CivitaiSourceUrlError(RuntimeError):
    """Source image cannot be shared with the external generation worker safely."""


def _signing_key() -> bytes:
    secret = settings.admin_session_secret.strip()
    if len(secret) < 32 or secret.lower().startswith(("replace-with-", "your-", "placeholder")):
        raise CivitaiSourceUrlError(
            "Set ADMIN_SESSION_SECRET to a real random secret of at least 32 characters before enabling Civitai source URLs"
        )
    return secret.encode("utf-8")


def _encoded_payload(payload: dict[str, object]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_payload(encoded: str) -> dict[str, object]:
    try:
        padded = encoded + ("=" * (-len(encoded) % 4))
        value = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except Exception as exc:
        raise CivitaiSourceUrlError("Invalid signed source URL") from exc
    if not isinstance(value, dict):
        raise CivitaiSourceUrlError("Invalid signed source URL payload")
    return value


def create_civitai_source_url(source: Path) -> str:
    """Create an expiring public URL for one private/media source image."""
    base_url = settings.civitai_source_image_base_url.strip().rstrip("/")
    if not base_url:
        raise CivitaiSourceUrlError(
            "Set CIVITAI_SOURCE_IMAGE_BASE_URL to the public AI Warehouse API origin "
            "(for example https://catalog.example.com); Civitai workers cannot fetch localhost/private URLs"
        )
    parsed = urlsplit(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password:
        raise CivitaiSourceUrlError("CIVITAI_SOURCE_IMAGE_BASE_URL must be an absolute HTTP(S) origin")
    if settings.app_env.lower() == "production" and parsed.scheme != "https":
        raise CivitaiSourceUrlError("CIVITAI_SOURCE_IMAGE_BASE_URL must use HTTPS in production")

    resolved = source.resolve(strict=True)
    roots = (("uploads", settings.uploads_dir.resolve()), ("media", settings.media_dir.resolve()))
    scope: str | None = None
    relative_path: Path | None = None
    for candidate_scope, root in roots:
        try:
            relative_path = resolved.relative_to(root)
            scope = candidate_scope
            break
        except ValueError:
            continue
    if scope is None or relative_path is None:
        raise CivitaiSourceUrlError("Civitai source image must be inside DATA_DIR/private_uploads or DATA_DIR/media")
    if not resolved.is_file() or resolved.suffix.lower() not in ALLOWED_SUFFIXES:
        raise CivitaiSourceUrlError("Civitai source must be an existing JPG, PNG or WebP image")

    ttl = int(settings.civitai_source_url_ttl_seconds)
    payload = {
        "v": TOKEN_VERSION,
        "scope": scope,
        "path": PurePosixPath(*relative_path.parts).as_posix(),
        "exp": int(time.time()) + ttl,
    }
    encoded = _encoded_payload(payload)
    digest = hmac.new(_signing_key(), encoded.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{base_url}/api/internal/civitai-source/{encoded}.{digest}"


def resolve_civitai_source_token(token: str) -> tuple[Path, str]:
    """Validate a signed URL token and return its path and MIME type."""
    try:
        encoded, supplied_digest = token.rsplit(".", 1)
    except ValueError as exc:
        raise CivitaiSourceUrlError("Invalid signed source URL") from exc

    expected = hmac.new(_signing_key(), encoded.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, supplied_digest):
        raise CivitaiSourceUrlError("Invalid signed source URL")

    payload = _decode_payload(encoded)
    if payload.get("v") != TOKEN_VERSION:
        raise CivitaiSourceUrlError("Unsupported signed source URL version")
    expires_at = payload.get("exp")
    if not isinstance(expires_at, int):
        raise CivitaiSourceUrlError("Invalid signed source URL expiry")
    now = int(time.time())
    if expires_at < now:
        raise TimeoutError("Signed source image URL has expired")
    if expires_at - now > int(settings.civitai_source_url_ttl_seconds) + 30:
        raise CivitaiSourceUrlError("Signed source image URL lifetime is invalid")

    scope = payload.get("scope")
    if scope == "uploads":
        root = settings.uploads_dir.resolve()
    elif scope == "media":
        root = settings.media_dir.resolve()
    else:
        raise CivitaiSourceUrlError("Invalid signed source image scope")

    relative = payload.get("path")
    if not isinstance(relative, str) or not relative:
        raise CivitaiSourceUrlError("Invalid signed source image path")
    posix_path = PurePosixPath(relative)
    if posix_path.is_absolute() or any(part in {"", ".", ".."} for part in posix_path.parts):
        raise CivitaiSourceUrlError("Invalid signed source image path")

    candidate = (root / Path(*posix_path.parts)).resolve(strict=True)
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise CivitaiSourceUrlError("Signed source image path escaped its storage directory") from exc
    if not candidate.is_file() or candidate.suffix.lower() not in ALLOWED_SUFFIXES:
        raise CivitaiSourceUrlError("Signed source image is not an allowed image file")

    mime_type = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
    }[candidate.suffix.lower()]
    return candidate, mime_type
