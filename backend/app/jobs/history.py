"""Job history rows (background_jobs): written when a job is queued, starts, retries, succeeds or fails."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import text

from app.jobs import db

_MAX_ERROR = 4000


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _json(value) -> str | None:
    if value is None:
        return None
    try:
        return json.dumps(value, default=str)
    except (TypeError, ValueError):
        return json.dumps({"value": str(value)})


def mark_running(job_id: str, name: str, payload: dict | None = None, runner: str = "celery") -> None:
    """Start of an attempt. Jobs not queued through enqueue_job (e.g. scheduled ones) get their row here."""
    with db.session() as s:
        s.execute(text("""
            INSERT INTO background_jobs (id, name, status, runner, payload, attempts, queued_at, started_at)
            VALUES (:id, :name, 'running', :runner, CAST(:payload AS jsonb), 1, :now, :now)
            ON CONFLICT (id) DO UPDATE SET status = 'running', attempts = background_jobs.attempts + 1,
                started_at = COALESCE(background_jobs.started_at, EXCLUDED.started_at)
        """), {"id": UUID(job_id), "name": name, "runner": runner, "payload": _json(payload or {}), "now": _now()})
        s.commit()


def mark_retrying(job_id: str, reason: object) -> None:
    _finish(job_id, "retrying", error=str(reason), final=False)


def mark_succeeded(job_id: str, result: object) -> None:
    _finish(job_id, "succeeded", result=result)


def mark_failed(job_id: str, error: object) -> None:
    _finish(job_id, "failed", error=f"{type(error).__name__}: {error}" if isinstance(error, BaseException) else str(error))


def _finish(job_id: str, status: str, *, result: object = None, error: str | None = None, final: bool = True) -> None:
    with db.session() as s:
        s.execute(text("""
            UPDATE background_jobs SET status = :status, result = CAST(:result AS jsonb), error = :error,
                finished_at = CASE WHEN :final THEN :now ELSE finished_at END
            WHERE id = :id
        """), {"id": UUID(job_id), "status": status, "result": _json(result), "final": final,
               "error": (error or "")[:_MAX_ERROR] or None, "now": _now()})
        s.commit()
