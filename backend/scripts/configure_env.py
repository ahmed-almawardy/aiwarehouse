#!/usr/bin/env python3
"""Create safe local AI Warehouse development env files without overwriting user values."""
from __future__ import annotations
import base64
import os
from pathlib import Path
import secrets


def read_env(path: Path) -> list[str]:
    return path.read_text().splitlines() if path.exists() else []


def get_value(lines: list[str], key: str) -> str | None:
    prefix = key + "="
    for line in lines:
        if line.startswith(prefix):
            return line[len(prefix):]
    return None


def set_value(lines: list[str], key: str, value: str) -> list[str]:
    prefix = key + "="
    for i, line in enumerate(lines):
        if line.startswith(prefix):
            lines[i] = prefix + value
            return lines
    lines.append(prefix + value)
    return lines


def configure(root: Path) -> None:
    root_env, backend_env = root / ".env", root / "backend" / ".env"
    root_lines = read_env(root_env)
    if not get_value(root_lines, "POSTGRES_PASSWORD"):
        root_lines = set_value(root_lines, "POSTGRES_PASSWORD", secrets.token_urlsafe(36))
    origins = get_value(root_lines, "FRONTEND_ORIGINS") or ""
    origin_list = [o.strip() for o in origins.split(",") if o.strip()]
    for origin in ("http://localhost:3000", "http://127.0.0.1:3000", "http://localhost:8080", "http://127.0.0.1:8080"):
        if origin not in origin_list:
            origin_list.append(origin)
    root_lines = set_value(root_lines, "FRONTEND_ORIGINS", ",".join(origin_list))
    root_env.write_text("\n".join(root_lines).rstrip() + "\n")
    os.chmod(root_env, 0o600)

    if not backend_env.exists():
        example = root / "backend" / ".env.example"
        if not example.exists():
            raise SystemExit("backend/.env.example missing")
        backend_env.write_text(example.read_text())
    backend_lines = read_env(backend_env)
    backend_lines = set_value(backend_lines, "APP_ENV", "development")
    backend_lines = set_value(backend_lines, "COOKIE_SECURE", "false")
    backend_lines = set_value(backend_lines, "DEV_AUTH_BYPASS", "false")
    for key in ("JWT_SECRET", "ADMIN_SESSION_SECRET"):
        current = get_value(backend_lines, key)
        if not current or current.startswith("replace-with-") or current in {"change-me-before-production", ""}:
            backend_lines = set_value(backend_lines, key, secrets.token_urlsafe(48))
    key = get_value(backend_lines, "SESSION_ENCRYPTION_KEY")
    try:
        decoded = base64.urlsafe_b64decode((key or "").encode())
        valid = len(decoded) == 32
    except Exception:
        valid = False
    if not valid:
        backend_lines = set_value(backend_lines, "SESSION_ENCRYPTION_KEY", base64.urlsafe_b64encode(os.urandom(32)).decode())
    backend_lines = set_value(backend_lines, "FRONTEND_ORIGINS", ",".join(origin_list))
    backend_env.write_text("\n".join(backend_lines).rstrip() + "\n")
    os.chmod(backend_env, 0o600)


if __name__ == "__main__":
    configure(Path.cwd())
