#!/usr/bin/env python3
"""Synchronize the aiw PostgreSQL role password without assuming a postgres DB role.

The Compose cluster is initialized with POSTGRES_USER=aiw. Consequently the
PostgreSQL superuser role is `aiw`; the standard `postgres` database role may
not exist. The official image permits local socket connections from its
postgres OS account, so connect explicitly as database role `aiw`.
"""
from pathlib import Path
import subprocess
import sys
import time

COMPOSE = [
    "docker", "compose", "-f", "docker-compose.yml", "-f", "docker-compose.dev.yml"
]


def env_value(path: Path, key: str) -> str:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(key + "="):
            value = line.split("=", 1)[1]
            if value:
                return value
    raise ValueError(f"{key} is missing or empty in {path}")


def sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def wait_for_postgres(timeout: int = 90) -> bool:
    command = COMPOSE + [
        "exec", "-T", "-u", "postgres", "postgres",
        "pg_isready", "-U", "aiw", "-d", "ai_warehouse",
    ]
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if result.returncode == 0:
            return True
        time.sleep(2)
    return False


def main() -> int:
    try:
        password = env_value(Path(".env"), "POSTGRES_PASSWORD")
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if not wait_for_postgres():
        print("ERROR: PostgreSQL did not become ready. No database data was changed.", file=sys.stderr)
        return 3

    sql = f"ALTER ROLE aiw WITH PASSWORD {sql_literal(password)};"
    # IMPORTANT: explicitly set the database role. The cluster was initialized
    # with POSTGRES_USER=aiw, so a database role named 'postgres' is not assumed.
    command = COMPOSE + [
        "exec", "-T", "-u", "postgres", "postgres",
        "psql", "-X", "-v", "ON_ERROR_STOP=1", "-U", "aiw",
        "-d", "ai_warehouse", "-c", sql,
    ]
    result = subprocess.run(command, check=False)
    if result.returncode != 0:
        print(
            "ERROR: Could not synchronize the aiw password. The existing database volume was not deleted.",
            file=sys.stderr,
        )
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
