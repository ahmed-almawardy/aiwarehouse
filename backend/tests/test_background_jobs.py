# ruff: noqa: F811  (the imported `world` fixture is used as a parameter)
"""Background jobs: queued after a save, run off the request path (Celery worker, or inline without Redis), with history.

Needs PostgreSQL (``TEST_DATABASE_URL``). The real-worker tests also need Redis (``TEST_REDIS_URL``, e.g.
redis://localhost:6379/15) and run a Celery worker inside the test process.
"""
import asyncio
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from kombu.exceptions import OperationalError
from sqlalchemy import select

from app.core.config import settings
from app.jobs import db as job_db
from app.jobs.celery_app import celery_app
from app.jobs.tasks import delete_product_media, prune_job_history
from app.models.entities import BackgroundJob, Product, ProductBarcode, ProductImage
from app.services import background_jobs as jobs
from tests.test_add_inventory import DB_URL, _payload, _post, _variant, needs_db, world  # noqa: F401  (fixture)

REDIS_URL = os.environ.get("TEST_REDIS_URL")


async def _jobs(world, name=None):
    async with world.factory() as db:
        query = select(BackgroundJob).order_by(BackgroundJob.queued_at)
        if name:
            query = query.where(BackgroundJob.name == name)
        return list((await db.scalars(query)).all())


async def _create(world):
    response = await _post(world, _payload(_variant(world.amazon.id, "S26-BLK"), _variant(world.noon.id, "S26-WHT", color_hex="#FFFFFF")))
    assert response.status_code == 201, response.text
    return response.json()["product"]


def test_celery_app_configuration():
    conf = celery_app.conf
    assert {"products.index_images", "products.delete_media", "jobs.prune_history"} <= set(celery_app.tasks)
    assert conf.task_acks_late and conf.task_reject_on_worker_lost and conf.worker_prefetch_multiplier == 1
    assert conf.accept_content == ["json"] and conf.task_serializer == "json"
    assert conf.beat_schedule["prune-job-history"]["task"] == "jobs.prune_history"
    assert conf.broker_transport_options["visibility_timeout"] > conf.task_time_limit
    assert job_db.sync_url("postgresql+asyncpg://u:p@h:5432/db") == "postgresql+psycopg://u:p@h:5432/db"


@needs_db
async def test_saving_a_product_returns_before_indexing_and_the_job_records_it(world, background_jobs):
    product = await _create(world)
    [job] = await _jobs(world)
    assert (job.name, job.resource_type, job.resource_id) == ("products.index_images", "product", product["id"])
    assert job.payload == {"product_id": product["id"]} and job.runner == "inline"

    assert await jobs.drain(timeout=10)
    [job] = await _jobs(world)
    assert job.status == "succeeded" and job.attempts == 1 and job.error is None
    assert job.result == {"indexed": 1} and job.started_at and job.finished_at >= job.started_at
    async with world.factory() as db:
        image_ids = {str(item) for item in (await db.scalars(select(ProductImage.id))).all()}
    assert {item["image_id"] for item in background_jobs.indexed} == image_ids
    assert {item["product_id"] for item in background_jobs.indexed} == {product["id"]}


@needs_db
async def test_failed_job_is_retried_then_kept_in_history_as_failed(world, monkeypatch):
    from app.services import vector_search

    calls = []

    def down(items):
        calls.append(items)
        raise ConnectionError("qdrant is down")

    monkeypatch.setattr(vector_search, "index_images", down)
    product = await _create(world)  # the save itself still succeeds
    assert await jobs.drain(timeout=15)
    [job] = await _jobs(world)
    assert job.status == "failed" and job.attempts == len(calls) == 3
    assert job.error == "ConnectionError: qdrant is down" and job.finished_at is not None
    async with world.factory() as db:
        assert await db.get(Product, UUID(product["id"])) is not None


@needs_db
async def test_jobs_go_to_celery_and_fall_back_to_inline_when_redis_is_down(world, monkeypatch, background_jobs):
    sent = []
    monkeypatch.setattr(jobs, "_broker_down_until", 0.0)
    monkeypatch.setattr(settings, "background_jobs_mode", "celery")
    monkeypatch.setattr(celery_app, "send_task", lambda name, **kw: sent.append((name, kw)))
    product = await _create(world)
    [job] = await _jobs(world)
    assert sent == [("products.index_images", {"kwargs": {"product_id": product["id"]}, "task_id": str(job.id)})]
    assert (job.runner, job.status) == ("celery", "queued")  # the worker takes it from here
    assert background_jobs.indexed == []

    def unreachable(*_, **__):
        raise OperationalError("Error 111 connecting to redis:6379. Connection refused.")

    monkeypatch.setattr(celery_app, "send_task", unreachable)
    second = await _create_other(world)
    assert await jobs.drain(timeout=10)
    [fallback] = [item for item in await _jobs(world) if item.resource_id == second["id"]]
    assert (fallback.runner, fallback.status) == ("inline", "succeeded")
    assert {item["product_id"] for item in background_jobs.indexed} == {second["id"]}

    # Right after a failure Redis is not retried on every save (no extra wait), until the pause ends.
    monkeypatch.setattr(celery_app, "send_task", lambda name, **kw: sent.append((name, kw)))
    third = await _post(world, _payload(_variant(world.amazon.id, "S28-BLK"), name="Galaxy S28"))
    assert third.status_code == 201 and len(sent) == 1
    monkeypatch.setattr(jobs, "_broker_down_until", 0.0)
    await _post(world, _payload(_variant(world.amazon.id, "S29-BLK"), name="Galaxy S29"))
    assert len(sent) == 2


async def _create_other(world):
    response = await _post(world, _payload(_variant(world.amazon.id, "S27-BLK"), name="Galaxy S27"))
    assert response.status_code == 201, response.text
    return response.json()["product"]


@needs_db
async def test_deleting_a_product_cleans_its_files_and_vectors_in_the_background(world, background_jobs):
    product = await _create(world)
    product_dir = world.media / "products" / product["id"]
    async with world.factory() as db:
        barcodes = [Path(item) for item in (await db.scalars(select(ProductBarcode.file_path))).all() if item]
    assert product_dir.is_dir() and barcodes and all(path.exists() for path in barcodes)
    response = await world.client.delete(f"/api/v1/products/{product['id']}")
    assert response.status_code == 204
    assert await jobs.drain(timeout=10)
    assert not product_dir.exists() and not any(path.exists() for path in barcodes)
    assert background_jobs.deleted == [product["id"]]
    [job] = await _jobs(world, "products.delete_media")
    assert (job.status, job.resource_id, job.result) == ("succeeded", product["id"], {"removed_paths": 1 + len(barcodes)})


def test_media_cleanup_never_deletes_outside_the_data_folder(tmp_path, monkeypatch, background_jobs):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    (tmp_path / "data" / "media" / "products" / "p1").mkdir(parents=True)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "keep.txt").write_text("x")
    result = delete_product_media.run("p1", str(outside), [str(outside / "keep.txt"), str(tmp_path / "data")])
    assert result == {"removed_paths": 0} and (outside / "keep.txt").exists() and (tmp_path / "data").exists()
    assert delete_product_media.run("p1", str(tmp_path / "data" / "media" / "products" / "p1")) == {"removed_paths": 1}
    assert background_jobs.deleted == ["p1", "p1"]


@needs_db
async def test_history_prune_keeps_recent_and_unfinished_jobs(world, monkeypatch):
    now = datetime.now(timezone.utc)
    old, recent = now - timedelta(days=settings.background_job_history_days + 1), now - timedelta(days=1)
    rows = {
        "old-ok": ("succeeded", old), "old-failed": ("failed", old), "recent": ("succeeded", recent),
        "old-queued": ("queued", None), "old-retrying": ("retrying", None),
    }
    async with world.factory() as db:
        db.add_all([
            BackgroundJob(id=uuid4(), name=name, status=status, runner="celery", payload={}, attempts=1,
                          queued_at=old, finished_at=finished)
            for name, (status, finished) in rows.items()
        ])
        await db.commit()
    job_db.use_database(DB_URL)
    try:
        assert prune_job_history.run() == {"deleted": 2}
    finally:
        job_db.use_database(None)
    assert sorted(job.name for job in await _jobs(world)) == ["old-queued", "old-retrying", "recent"]


# ---- a real Celery worker on Redis -------------------------------------------------------------------------------

needs_redis = pytest.mark.skipif(not (DB_URL and REDIS_URL), reason="TEST_DATABASE_URL and TEST_REDIS_URL are needed")


@pytest.fixture
def celery_worker(monkeypatch):
    from celery.contrib.testing.worker import start_worker

    monkeypatch.setattr(settings, "background_jobs_mode", "celery")
    monkeypatch.setattr(settings, "database_url", DB_URL)  # the worker writes history with the configured database
    _use_broker(REDIS_URL)
    with celery_app.connection_for_write() as connection:  # no jobs left over from earlier runs
        connection.default_channel.queue_purge(celery_app.conf.task_default_queue)
    try:
        with start_worker(celery_app, pool="solo", perform_ping_check=False, shutdown_timeout=20, loglevel="WARNING"):
            yield
    finally:
        _use_broker(settings.celery_broker_url)


def _use_broker(url):
    celery_app.conf.broker_url = url
    if celery_app._pool is not None:
        celery_app._pool.force_close_all()
    celery_app._pool = None
    celery_app.amqp._producer_pool = None


async def _wait_for(world, predicate, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = await _jobs(world)
        if found and predicate(found):
            return found
        await asyncio.sleep(0.2)
    raise AssertionError(f"jobs did not finish: {[(j.name, j.status, j.attempts, j.error) for j in await _jobs(world)]}")


@needs_redis
async def test_real_worker_runs_the_job_and_retries_after_a_failure(world, celery_worker, monkeypatch):
    from app.services import vector_search

    attempts = []

    def flaky(items):
        attempts.append(len(items))
        if len(attempts) == 1:
            raise ConnectionError("qdrant restarting")
        return len(items)

    monkeypatch.setattr(vector_search, "index_images", flaky)
    started = time.monotonic()
    product = await _create(world)
    assert time.monotonic() - started < 5  # the request did not wait for the job
    [job] = await _wait_for(world, lambda found: found[0].status == "succeeded")
    assert (job.runner, job.resource_id, job.attempts, job.result) == ("celery", product["id"], 2, {"indexed": 1})
    assert attempts == [1, 1]
