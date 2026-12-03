"""SameSite-cookie CSRF defense for browser-originated state changes.

Native clients that do not send an Origin header remain supported. Browser
requests must use an explicitly configured frontend origin; cross-site Fetch
Metadata is rejected even when the Origin header is absent.
"""
from __future__ import annotations

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})


def should_reject_unsafe_request(
    method: str,
    origin: str | None,
    fetch_site: str | None,
    allowed_origins: list[str] | tuple[str, ...] | set[str],
) -> bool:
    normalized_method = (method or "").strip().upper()
    if normalized_method in SAFE_METHODS:
        return False

    normalized_fetch_site = (fetch_site or "").strip().lower()
    if normalized_fetch_site == "cross-site":
        return True

    # Mobile/native HTTP clients do not normally send browser Origin headers.
    # They are still protected by authentication and account/role permissions.
    if origin is None:
        return False

    normalized_origin = origin.strip().rstrip("/").lower()
    trusted = {
        item.strip().rstrip("/").lower()
        for item in allowed_origins
        if item and item.strip()
    }
    return not normalized_origin or normalized_origin == "null" or normalized_origin not in trusted
