"""Celery application: Redis broker, reliable delivery, a daily schedule, and job history from task signals.

Worker (docker-compose `worker` service):  celery -A app.jobs.celery_app worker -B --loglevel=INFO
"""
from __future__ import annotations

import logging

from celery import Celery
from celery.schedules import crontab
from celery.signals import task_failure, task_prerun, task_retry, task_success

from app.core.config import settings
from app.jobs import history

logger = logging.getLogger(__name__)

celery_app = Celery("aiwarehouse", broker=settings.celery_broker_url)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    task_ignore_result=True,            # outcomes live in the background_jobs table, not in a result backend
    task_default_queue="aiwarehouse",
    task_acks_late=True,                # a job is removed from Redis only once it finished ...
    task_reject_on_worker_lost=True,    # ... and goes back to the queue if the worker dies mid-job
    worker_prefetch_multiplier=1,       # long image jobs: each worker process takes one job at a time
    task_soft_time_limit=14 * 60,
    task_time_limit=15 * 60,
    broker_transport_options={"visibility_timeout": 60 * 60},  # longer than the time limit (acks_late)
    broker_connection_retry_on_startup=True,
    broker_connection_timeout=3,
    task_publish_retry_policy={"max_retries": 2, "interval_start": 0, "interval_step": 0.5, "interval_max": 1},
    timezone=settings.report_timezone,
    enable_utc=True,
    beat_schedule={
        "prune-job-history": {"task": "jobs.prune_history", "schedule": crontab(hour=3, minute=30)},
    },
)

_OWN_PREFIXES = ("products.", "jobs.")


def _own(name: str | None) -> bool:
    return bool(name) and name.startswith(_OWN_PREFIXES)


def _safely(action, *args) -> None:
    """History is bookkeeping: a database hiccup must never fail or retry the job itself."""
    try:
        action(*args)
    except Exception:  # pragma: no cover - logged, not raised
        logger.exception("Could not write background job history")


@task_prerun.connect
def _on_start(task_id=None, task=None, kwargs=None, **_):
    if _own(getattr(task, "name", None)):
        _safely(history.mark_running, task_id, task.name, kwargs or {})


@task_success.connect
def _on_success(sender=None, result=None, **_):
    if _own(getattr(sender, "name", None)):
        _safely(history.mark_succeeded, sender.request.id, result)


@task_retry.connect
def _on_retry(sender=None, request=None, reason=None, **_):
    if _own(getattr(sender, "name", None)) and request is not None:
        _safely(history.mark_retrying, request.id, reason)


@task_failure.connect
def _on_failure(sender=None, task_id=None, exception=None, **_):
    if _own(getattr(sender, "name", None)):
        _safely(history.mark_failed, task_id, exception)


# Register the tasks (they import celery_app from this module).
from app.jobs import tasks  # noqa: E402,F401
