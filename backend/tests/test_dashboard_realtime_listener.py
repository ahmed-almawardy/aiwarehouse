import asyncio
import json
import sys
from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.services.dashboard_realtime import (
    DASHBOARD_EVENTS_CHANNEL,
    DashboardEventHub,
)


class FakeAsyncpgConnection:
    def __init__(self):
        self.listeners = {}
        self.closed = False

    async def add_listener(self, channel, callback):
        self.listeners[channel] = callback

    def is_closed(self):
        return self.closed

    async def close(self):
        self.closed = True


@pytest.mark.asyncio
async def test_dashboard_hub_uses_one_asyncpg_listener_and_fans_out_events(monkeypatch):
    connection = FakeAsyncpgConnection()
    calls = {}

    async def fake_connect(*, dsn, timeout):
        calls.update(dsn=dsn, timeout=timeout, count=calls.get("count", 0) + 1)
        return connection

    monkeypatch.setattr(settings, "database_url", "postgresql+asyncpg://catalog:secret@db:5432/aiwarehouse")
    monkeypatch.setitem(sys.modules, "asyncpg", SimpleNamespace(connect=fake_connect))

    hub = DashboardEventHub()
    queue_a = asyncio.Queue(maxsize=5)
    queue_b = asyncio.Queue(maxsize=5)
    subscription_a = await hub.subscribe(queue_a)
    subscription_b = await hub.subscribe(queue_b)

    assert calls["dsn"].startswith("postgresql://catalog:secret@db:5432/aiwarehouse")
    assert calls["timeout"] == 8
    assert calls["count"] == 1

    callback = connection.listeners[DASHBOARD_EVENTS_CHANNEL]
    event = {"entity": "products", "operation": "UPDATE", "audience": "dashboard"}
    callback(connection, 12, DASHBOARD_EVENTS_CHANNEL, json.dumps(event))
    assert await queue_a.get() == event
    assert await queue_b.get() == event

    await subscription_a.close()
    await subscription_b.close()
    await hub.shutdown()
    assert connection.closed


@pytest.mark.asyncio
async def test_dashboard_hub_discards_invalid_and_unauthorized_payloads(monkeypatch):
    connection = FakeAsyncpgConnection()

    async def fake_connect(*, dsn, timeout):
        return connection

    monkeypatch.setattr(settings, "database_url", "postgresql+asyncpg://catalog:secret@db:5432/aiwarehouse")
    monkeypatch.setitem(sys.modules, "asyncpg", SimpleNamespace(connect=fake_connect))
    hub = DashboardEventHub()
    queue = asyncio.Queue(maxsize=5)
    subscription = await hub.subscribe(queue)
    callback = connection.listeners[DASHBOARD_EVENTS_CHANNEL]

    callback(connection, 12, DASHBOARD_EVENTS_CHANNEL, "not-json")
    callback(connection, 12, DASHBOARD_EVENTS_CHANNEL, json.dumps({"audience": "everyone", "entity": "users"}))
    assert queue.empty()

    await subscription.close()
    await hub.shutdown()


@pytest.mark.asyncio
async def test_dashboard_hub_coalesces_queue_overflow_without_growing_memory(monkeypatch):
    connection = FakeAsyncpgConnection()

    async def fake_connect(*, dsn, timeout):
        return connection

    monkeypatch.setattr(settings, "database_url", "postgresql+asyncpg://catalog:secret@db:5432/aiwarehouse")
    monkeypatch.setitem(sys.modules, "asyncpg", SimpleNamespace(connect=fake_connect))
    hub = DashboardEventHub()
    queue = asyncio.Queue(maxsize=1)
    subscription = await hub.subscribe(queue)
    callback = connection.listeners[DASHBOARD_EVENTS_CHANNEL]

    first = {"entity": "products", "operation": "INSERT", "audience": "dashboard"}
    second = {"entity": "users", "operation": "UPDATE", "audience": "admins"}
    callback(connection, 12, DASHBOARD_EVENTS_CHANNEL, json.dumps(first))
    callback(connection, 12, DASHBOARD_EVENTS_CHANNEL, json.dumps(second))

    assert queue.qsize() == 1
    assert await queue.get() == second

    await subscription.close()
    await hub.shutdown()
