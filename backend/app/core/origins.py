"""One origin policy for CORS and WebSocket handshakes.

Production/staging: only FRONTEND_ORIGINS (or the same host the request came to, i.e. the app
served behind nginx) may use the cookie session cross-origin. Development stays permissive so
local ports and LAN devices work, but logs every origin that would be rejected in production.
"""
from __future__ import annotations

import logging
from urllib.parse import urlsplit

from starlette.websockets import WebSocket

from app.core.config import settings

logger = logging.getLogger(__name__)
_STRICT_ENVIRONMENTS = {"production", "staging"}


def strict_origins() -> bool:
    return settings.app_env.strip().lower() in _STRICT_ENVIRONMENTS


def cors_options() -> dict:
    """Keyword arguments for Starlette's CORSMiddleware."""
    if strict_origins():
        return {"allow_origins": [origin.rstrip("/") for origin in settings.origins]}
    # Development: any origin, echoed back so credentialed requests work from any local port.
    return {"allow_origin_regex": r".*"}


def origin_allowed(origin: str | None, host: str | None) -> bool:
    if not origin:  # non-browser clients (scripts, tests) send no Origin header
        return True
    origin = origin.rstrip("/")
    if origin in {item.rstrip("/") for item in settings.origins}:
        return True
    return bool(host) and urlsplit(origin).netloc.lower() == host.lower()


async def reject_cross_site_websocket(websocket: WebSocket) -> bool:
    """Close a WebSocket opened from a foreign origin (cross-site WebSocket hijacking).

    Returns True when the socket was closed and the handler must return.
    """
    origin = websocket.headers.get("origin")
    if origin_allowed(origin, websocket.headers.get("host")):
        return False
    if strict_origins():
        logger.warning("Rejected WebSocket from origin %s (not in FRONTEND_ORIGINS)", origin)
        await websocket.close(code=4403)
        return True
    logger.info("Allowing WebSocket from %s in %s; add it to FRONTEND_ORIGINS before production", origin, settings.app_env)
    return False
