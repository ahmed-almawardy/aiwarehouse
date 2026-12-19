"""Queue background jobs from the API (Celery on Redis), with a history row per job.

    await enqueue_job(db, "products.index_images", {"product_id": str(product.id)}, resource=("product", product.id))

Call it after the request's own commit: the worker must see the committed data. If Redis cannot be reached (or
BACKGROUND_JOBS_MODE=inline), the job runs in the API process in a thread instead, so the work is never lost.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, wait
from uuid import UUID, uuid4

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.entities import BackgroundJob

logger = logging.getLogger(__name__)
_pending: set[Future] = set()
_executor: ThreadPoolExecutor | None = None
_executor_lock = threading.Lock()
_BROKER_PAUSE = 30.0
_broker_down_until = 0.0  # after a failed publish, skip Redis for a while so saves stay instant


def _inline_executor() -> ThreadPoolExecutor:
    """At most two jobs at a time in the API process, off the request path."""
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="background-job")
        return _executor


def _uuid(value) -> UUID | None:
    try:
        return UUID(str(value)) if value else None
    except (TypeError, ValueError):
        return None


async def enqueue_job(
    db: AsyncSession, name: str, kwargs: dict, *, resource: tuple[str, object] | None = None, actor_user_id=None,
    inline: bool = False,
) -> str:
    """``inline``: run it in the API process even with a worker (one the worker never picked up)."""
    job_id = uuid4()
    runner = "celery" if not inline and (settings.background_jobs_mode or "celery").lower() == "celery" else "inline"
    resource_type, resource_id = resource if resource else (None, None)
    db.add(BackgroundJob(
        id=job_id, name=name, status="queued", runner=runner, payload=kwargs, attempts=0,
        resource_type=resource_type, resource_id=str(resource_id) if resource_id is not None else None,
        actor_user_id=_uuid(actor_user_id),
    ))
    await db.commit()

    if runner == "celery":
        global _broker_down_until
        paused = time.monotonic() < _broker_down_until
        try:
            if paused:
                raise ConnectionError("job queue was unreachable a moment ago")
            from app.jobs.celery_app import celery_app
            await asyncio.to_thread(celery_app.send_task, name, kwargs=kwargs, task_id=str(job_id))
            return str(job_id)
        except Exception as exc:
            if not paused:
                _broker_down_until = time.monotonic() + _BROKER_PAUSE
                logger.warning("Job queue unavailable (%s); running jobs in the API for %ss.", exc, int(_BROKER_PAUSE))
            await db.execute(update(BackgroundJob).where(BackgroundJob.id == job_id).values(runner="inline"))
            await db.commit()

    url = db.bind.url.render_as_string(hide_password=False)
    future = _inline_executor().submit(_run_inline, str(job_id), name, kwargs, url)
    _pending.add(future)
    future.add_done_callback(_pending.discard)
    return str(job_id)


def _run_inline(job_id: str, name: str, kwargs: dict, database_url: str) -> None:
    """Run one job in this thread with a few quick retries, recording each attempt like the worker does."""
    from app.jobs import db as job_db, history
    from app.jobs.celery_app import celery_app

    job_db.use_database(database_url)
    try:
        task = celery_app.tasks[name]
        attempts = 1 + min(max(settings.background_job_max_retries, 0), 2)
        for attempt in range(1, attempts + 1):
            history.mark_running(job_id, name, kwargs, runner="inline")
            try:
                result = task.run(**kwargs)
            except Exception as exc:
                if attempt < attempts:
                    history.mark_retrying(job_id, exc)
                    time.sleep(0.5 * attempt)
                    continue
                history.mark_failed(job_id, exc)
                logger.exception("Background job %s (%s) failed", name, job_id)
                return
            history.mark_succeeded(job_id, result)
            return
    except Exception:  # pragma: no cover - history/database unavailable
        logger.exception("Background job %s (%s) could not run", name, job_id)
    finally:
        job_db.use_database(None)


def wait_for_inline_jobs(timeout: float | None = None) -> bool:
    """Block until the jobs running in the API process finished; False if some are still running."""
    if not _pending:
        return True
    return not wait(list(_pending), timeout=timeout).not_done


async def drain(timeout: float | None = None) -> bool:
    """Async form of wait_for_inline_jobs (API shutdown; tests)."""
    return await asyncio.to_thread(wait_for_inline_jobs, timeout)
