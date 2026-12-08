#!/usr/bin/env python3
"""Create/validate AI Warehouse environment files for development or production.

Existing non-placeholder secrets are preserved. Development always uses the
explicit development runtime profile; production fails closed unless secure
cookies, production mode, and a dedicated SQL-agent read-only URL are set.
"""
from __future__ import annotations

import argparse
import base64
import os
import re
import secrets
from pathlib import Path
from typing import Iterable


PLACEHOLDER_PREFIXES = ("replace-with-", "change-me", "your_", "your-")
SECRET_KEYS = ("JWT_SECRET", "ADMIN_SESSION_SECRET")


def _read_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def _get(lines: Iterable[str], key: str) -> str | None:
    prefix = f"{key}="
    result: str | None = None
    for line in lines:
        if line.startswith(prefix):
            result = line[len(prefix):]
    return result


def _set(lines: list[str], key: str, value: str) -> list[str]:
    prefix = f"{key}="
    output: list[str] = []
    inserted = False
    for line in lines:
        if line.startswith(prefix):
            if not inserted:
                output.append(prefix + value)
                inserted = True
            # Remove duplicate definitions so the generated file is unambiguous.
            continue
        output.append(line)
    if not inserted:
        output.append(prefix + value)
    return output


def _is_placeholder(value: str | None) -> bool:
    normalized = (value or "").strip().lower()
    return not normalized or normalized.startswith(PLACEHOLDER_PREFIXES)


def _is_valid_fernet_key(value: str | None) -> bool:
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}=", value or ""):
        return False
    try:
        decoded = base64.urlsafe_b64decode((value or "").encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        return False
    return len(decoded) == 32


def _initialize_file(path: Path, example: Path) -> list[str]:
    if not path.exists():
        if not example.is_file():
            raise SystemExit(f"Missing environment template: {example}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
    return _read_lines(path)


def _write_private(path: Path, lines: list[str]) -> None:
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    os.chmod(path, 0o600)


def _origins(root_lines: list[str], mode: str) -> str:
    existing = _get(root_lines, "FRONTEND_ORIGINS") or "http://localhost:8080"
    values = [item.strip() for item in existing.split(",") if item.strip()]
    if mode == "development":
        for origin in ("http://localhost:3000", "http://127.0.0.1:3000"):
            if origin not in values:
                values.append(origin)
    return ",".join(dict.fromkeys(values))


def prepare_environment(root: Path, mode: str) -> dict[str, str]:
    if mode not in {"development", "production"}:
        raise ValueError("mode must be 'development' or 'production'")

    root_env = root / ".env"
    backend_env = root / "backend" / ".env"
    root_lines = _initialize_file(root_env, root / ".env.example")
    backend_lines = _initialize_file(backend_env, root / "backend" / ".env.example")

    postgres_password = _get(root_lines, "POSTGRES_PASSWORD")
    if _is_placeholder(postgres_password):
        postgres_password = secrets.token_urlsafe(36)
    root_lines = _set(root_lines, "POSTGRES_PASSWORD", postgres_password)

    for key in SECRET_KEYS:
        current = _get(backend_lines, key)
        if _is_placeholder(current) or len(current or "") < 32:
            backend_lines = _set(backend_lines, key, secrets.token_urlsafe(64))

    encryption_key = _get(backend_lines, "SESSION_ENCRYPTION_KEY")
    if _is_placeholder(encryption_key) or (mode == "development" and not _is_valid_fernet_key(encryption_key)):
        # Development should self-heal a malformed Fernet key instead of letting
        # the API fail during its lifespan. A valid existing key is preserved.
        encryption_key = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
        backend_lines = _set(backend_lines, "SESSION_ENCRYPTION_KEY", encryption_key)

    origins = _origins(root_lines, mode)
    root_lines = _set(root_lines, "FRONTEND_ORIGINS", origins)
    backend_lines = _set(backend_lines, "FRONTEND_ORIGINS", origins)

    if mode == "development":
        # A dev launcher must not inherit production checks or secure-cookie
        # settings from the production template.
        backend_lines = _set(backend_lines, "APP_ENV", "development")
        backend_lines = _set(backend_lines, "COOKIE_SECURE", "false")
    else:
        # Do not silently weaken or rewrite an existing production config.
        app_env = (_get(backend_lines, "APP_ENV") or "").strip().lower()
        cookie_secure = (_get(backend_lines, "COOKIE_SECURE") or "").strip().lower()
        bypass = (_get(backend_lines, "DEV_AUTH_BYPASS") or "false").strip().lower()
        if app_env != "production":
            raise SystemExit("Production deployment requires APP_ENV=production in backend/.env")
        if cookie_secure not in {"1", "true", "yes", "on"}:
            raise SystemExit("Production deployment requires COOKIE_SECURE=true. Configure TLS before exposing the service.")
        if bypass in {"1", "true", "yes", "on"}:
            raise SystemExit("Production deployment requires DEV_AUTH_BYPASS=false")
        sql_agent_url = (_get(backend_lines, "SQL_AGENT_DATABASE_URL") or "").strip()
        if not sql_agent_url or sql_agent_url.startswith(PLACEHOLDER_PREFIXES):
            raise SystemExit(
                "Production deployment requires SQL_AGENT_DATABASE_URL for the dedicated read-only SQL-agent account."
            )
        if len(postgres_password) < 24:
            raise SystemExit("POSTGRES_PASSWORD must contain at least 24 characters")
        jwt_secret = (_get(backend_lines, "JWT_SECRET") or "").strip()
        admin_secret = (_get(backend_lines, "ADMIN_SESSION_SECRET") or "").strip()
        if len(jwt_secret) < 32 or len(admin_secret) < 32:
            raise SystemExit("JWT_SECRET and ADMIN_SESSION_SECRET must each contain at least 32 characters")
        if jwt_secret == admin_secret:
            raise SystemExit("ADMIN_SESSION_SECRET must be different from JWT_SECRET")
        if encryption_key == jwt_secret:
            raise SystemExit("SESSION_ENCRYPTION_KEY must be different from JWT_SECRET")
        if not _is_valid_fernet_key(encryption_key):
            raise SystemExit("SESSION_ENCRYPTION_KEY must be a valid URL-safe base64 Fernet key decoding to 32 bytes")

    _write_private(root_env, root_lines)
    _write_private(backend_env, backend_lines)
    return {
        "mode": mode,
        "origins": origins,
        "app_env": _get(backend_lines, "APP_ENV") or "",
        "cookie_secure": _get(backend_lines, "COOKIE_SECURE") or "",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("development", "production"), required=True)
    args = parser.parse_args()
    result = prepare_environment(Path(__file__).resolve().parents[1], args.mode)
    print(
        f"Environment files ready for {result['mode']} mode "
        f"(APP_ENV={result['app_env']}, COOKIE_SECURE={result['cookie_secure']}); "
        "existing non-placeholder secrets were preserved and file permissions are 0600."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
