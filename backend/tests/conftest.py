"""Shared test setup: background jobs run in the test process and never load the vision model or call Qdrant."""
from types import SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def background_jobs(monkeypatch):
    """Jobs queued by the API run inline (no Redis/worker); search indexing calls are recorded instead of run.

    Yields the record: ``indexed`` (items given to vector_search.index_images) and ``deleted`` (product ids).
    """
    from app.core.config import settings
    from app.services import background_jobs as jobs, vector_search

    calls = SimpleNamespace(indexed=[], deleted=[])

    def index_images(items):
        calls.indexed.extend(items)
        return len(items)

    monkeypatch.setattr(settings, "background_jobs_mode", "inline")
    monkeypatch.setattr(vector_search, "index_images", index_images)
    monkeypatch.setattr(vector_search, "delete_product_images", calls.deleted.append)
    yield calls
    jobs.wait_for_inline_jobs(timeout=15)  # nothing keeps writing to the database once the test is over
