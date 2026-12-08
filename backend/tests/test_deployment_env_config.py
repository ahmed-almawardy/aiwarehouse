from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("aiwarehouse_env_config", ROOT / "scripts" / "configure_env.py")
assert SPEC and SPEC.loader
configure_env = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(configure_env)


def _read_env(path: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in path.read_text().splitlines():
        if line and not line.lstrip().startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            result[key] = value
    return result


def _project(tmp_path: Path) -> Path:
    (tmp_path / "backend").mkdir()
    (tmp_path / ".env.example").write_text(
        "POSTGRES_PASSWORD=replace-with-a-long-random-password\n"
        "HTTP_PORT=8080\nFRONTEND_ORIGINS=http://localhost:8080\n"
    )
    (tmp_path / "backend" / ".env.example").write_text(
        "APP_ENV=production\nDEV_AUTH_BYPASS=false\n"
        "JWT_SECRET=replace-with-a-long-random-jwt-secret\n"
        "ADMIN_SESSION_SECRET=replace-with-a-long-admin-session-secret\n"
        "SESSION_ENCRYPTION_KEY=replace-with-a-valid-fernet-key\n"
        "COOKIE_SECURE=true\nSQL_AGENT_DATABASE_URL=\n"
    )
    return tmp_path


def test_development_environment_uses_dev_profile_and_keeps_unique_secrets(tmp_path: Path):
    root = _project(tmp_path)
    result = configure_env.prepare_environment(root, "development")
    root_env = _read_env(root / ".env")
    backend_env = _read_env(root / "backend" / ".env")

    assert result["app_env"] == "development"
    assert backend_env["APP_ENV"] == "development"
    assert backend_env["COOKIE_SECURE"] == "false"
    assert "http://localhost:3000" in root_env["FRONTEND_ORIGINS"]
    assert "http://127.0.0.1:3000" in backend_env["FRONTEND_ORIGINS"]
    assert len(root_env["POSTGRES_PASSWORD"]) >= 24
    assert len(backend_env["JWT_SECRET"]) >= 32
    assert len(backend_env["ADMIN_SESSION_SECRET"]) >= 32
    assert backend_env["JWT_SECRET"] != backend_env["ADMIN_SESSION_SECRET"]
    assert (root / ".env").stat().st_mode & 0o777 == 0o600
    assert (root / "backend" / ".env").stat().st_mode & 0o777 == 0o600


def test_development_environment_preserves_existing_credentials(tmp_path: Path):
    root = _project(tmp_path)
    (root / ".env").write_text("POSTGRES_PASSWORD=an-existing-long-password-that-is-kept\n")
    (root / "backend" / ".env").write_text(
        "APP_ENV=production\nCOOKIE_SECURE=true\n"
        "JWT_SECRET=" + "j" * 48 + "\n"
        "ADMIN_SESSION_SECRET=" + "a" * 48 + "\n"
        "SESSION_ENCRYPTION_KEY=" + "e" * 44 + "\n"
        "DEV_AUTH_BYPASS=false\n"
    )
    configure_env.prepare_environment(root, "development")
    root_env = _read_env(root / ".env")
    backend_env = _read_env(root / "backend" / ".env")
    assert root_env["POSTGRES_PASSWORD"] == "an-existing-long-password-that-is-kept"
    assert backend_env["JWT_SECRET"] == "j" * 48
    assert backend_env["ADMIN_SESSION_SECRET"] == "a" * 48
    assert backend_env["APP_ENV"] == "development"
    assert backend_env["COOKIE_SECURE"] == "false"


def test_production_environment_requires_read_only_sql_agent_url(tmp_path: Path):
    root = _project(tmp_path)
    with pytest.raises(SystemExit, match="SQL_AGENT_DATABASE_URL"):
        configure_env.prepare_environment(root, "production")


def test_production_environment_rejects_insecure_cookie_setting(tmp_path: Path):
    root = _project(tmp_path)
    backend = root / "backend" / ".env"
    backend.write_text(
        "APP_ENV=production\nCOOKIE_SECURE=false\nDEV_AUTH_BYPASS=false\n"
        "JWT_SECRET=" + "j" * 48 + "\n"
        "ADMIN_SESSION_SECRET=" + "a" * 48 + "\n"
        "SESSION_ENCRYPTION_KEY=" + "e" * 44 + "\n"
        "SQL_AGENT_DATABASE_URL=postgresql+psycopg://reader:password@postgres/ai_warehouse\n"
    )
    with pytest.raises(SystemExit, match="COOKIE_SECURE=true"):
        configure_env.prepare_environment(root, "production")


def test_production_environment_rejects_development_auth_bypass(tmp_path: Path):
    root = _project(tmp_path)
    backend = root / "backend" / ".env"
    backend.write_text(
        "APP_ENV=production\nCOOKIE_SECURE=true\nDEV_AUTH_BYPASS=true\n"
        "JWT_SECRET=" + "j" * 48 + "\n"
        "ADMIN_SESSION_SECRET=" + "a" * 48 + "\n"
        "SESSION_ENCRYPTION_KEY=" + "e" * 44 + "\n"
        "SQL_AGENT_DATABASE_URL=postgresql+psycopg://reader:password@postgres/ai_warehouse\n"
    )
    with pytest.raises(SystemExit, match="DEV_AUTH_BYPASS=false"):
        configure_env.prepare_environment(root, "production")


def test_production_environment_accepts_a_complete_secure_configuration(tmp_path: Path):
    import base64

    root = _project(tmp_path)
    backend = root / "backend" / ".env"
    backend.write_text(
        "APP_ENV=production\nCOOKIE_SECURE=true\nDEV_AUTH_BYPASS=false\n"
        "JWT_SECRET=" + "j" * 48 + "\n"
        "ADMIN_SESSION_SECRET=" + "a" * 48 + "\n"
        "SESSION_ENCRYPTION_KEY=" + base64.urlsafe_b64encode(b"k" * 32).decode("ascii") + "\n"
        "SQL_AGENT_DATABASE_URL=postgresql+psycopg://reader:long-test-only-password@postgres/ai_warehouse\n"
    )
    result = configure_env.prepare_environment(root, "production")
    assert result["app_env"] == "production"
    assert result["cookie_secure"] == "true"


def test_production_environment_rejects_invalid_fernet_key(tmp_path: Path):
    root = _project(tmp_path)
    backend = root / "backend" / ".env"
    backend.write_text(
        "APP_ENV=production\nCOOKIE_SECURE=true\nDEV_AUTH_BYPASS=false\n"
        "JWT_SECRET=" + "j" * 48 + "\n"
        "ADMIN_SESSION_SECRET=" + "a" * 48 + "\n"
        "SESSION_ENCRYPTION_KEY=" + "x" * 44 + "\n"
        "SQL_AGENT_DATABASE_URL=postgresql+psycopg://reader:long-test-only-password@postgres/ai_warehouse\n"
    )
    with pytest.raises(SystemExit, match="valid URL-safe base64 Fernet key"):
        configure_env.prepare_environment(root, "production")


def test_development_environment_repairs_malformed_fernet_key_but_preserves_other_secrets(tmp_path: Path):
    import base64

    root = _project(tmp_path)
    backend = root / "backend" / ".env"
    backend.write_text(
        "APP_ENV=production\nCOOKIE_SECURE=true\n"
        "JWT_SECRET=" + "j" * 48 + "\n"
        "ADMIN_SESSION_SECRET=" + "a" * 48 + "\n"
        "SESSION_ENCRYPTION_KEY=not-a-valid-fernet-key\n"
    )

    configure_env.prepare_environment(root, "development")
    backend_env = _read_env(backend)
    generated_key = backend_env["SESSION_ENCRYPTION_KEY"]
    decoded = base64.urlsafe_b64decode(generated_key.encode("ascii"))
    assert len(decoded) == 32
    assert backend_env["JWT_SECRET"] == "j" * 48
    assert backend_env["ADMIN_SESSION_SECRET"] == "a" * 48
