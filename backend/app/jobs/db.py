"""Synchronous database access for background jobs (Celery tasks are plain functions in worker processes).

The URL is the API's async URL with the psycopg driver. A job run inline by the API (tests, or no Redis) uses the
database of the request that queued it (use_database), so tests and the API always write to the same database.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.config import settings

_engines: dict[str, Engine] = {}
_lock = threading.Lock()
_local = threading.local()


def sync_url(url: str) -> str:
    """postgresql+asyncpg://… -> postgresql+psycopg://…"""
    for prefix in ("postgresql+asyncpg://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def use_database(url: str | None) -> None:
    """Point this thread's job database at ``url`` (None: the configured DATABASE_URL)."""
    _local.url = sync_url(url) if url else None


def engine() -> Engine:
    url = getattr(_local, "url", None) or sync_url(settings.database_url)
    with _lock:
        if url not in _engines:
            # Created lazily, so each prefork worker process opens its own connections after the fork.
            _engines[url] = create_engine(url, pool_pre_ping=True, pool_size=2, max_overflow=2)
        return _engines[url]


@contextmanager
def session() -> Iterator[Session]:
    with Session(engine(), expire_on_commit=False) as db:
        yield db


def async_url() -> str:
    """This thread's job database as an asyncpg URL (the async services of a job: store imports)."""
    url = getattr(_local, "url", None) or sync_url(settings.database_url)
    return "postgresql+asyncpg://" + url.split("://", 1)[1]
