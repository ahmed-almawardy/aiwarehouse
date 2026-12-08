"""Process-wide PostgreSQL LISTEN/NOTIFY fan-out for dashboard WebSockets.

Each API worker owns one asyncpg listener connection, independent of the number
of connected browser sessions. PostgreSQL sends notifications only after the
originating transaction commits. Per-socket queues are bounded so slow clients
cannot consume unbounded memory.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from sqlalchemy.engine import make_url

from app.core.config import settings

logger = logging.getLogger(__name__)
DASHBOARD_EVENTS_CHANNEL = "aiwarehouse_dashboard_events"
_ALLOWED_AUDIENCES = {"dashboard", "admins", "recipient", "owner"}


class DashboardEventSubscription:
    def __init__(self, hub: "DashboardEventHub", queue: asyncio.Queue[dict[str, Any]]):
        self._hub = hub
        self._queue = queue
        self._closed = False

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        await self._hub.unsubscribe(self._queue)


class DashboardEventHub:
    """Fan out committed database change hints to local WebSocket sessions."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._wake = asyncio.Event()
        self._connected = asyncio.Event()
        self._lock = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None
        self._connection: Any | None = None

    async def subscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> DashboardEventSubscription:
        async with self._lock:
            self._subscribers.add(queue)
            self._wake.set()
            if self._task is None or self._task.done():
                self._task = asyncio.create_task(self._run(), name="aiwarehouse-dashboard-listener")
        try:
            await asyncio.wait_for(self._connected.wait(), timeout=8)
        except Exception as exc:
            await self.unsubscribe(queue)
            raise RuntimeError("Dashboard PostgreSQL event listener is unavailable") from exc
        return DashboardEventSubscription(self, queue)

    async def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        async with self._lock:
            self._subscribers.discard(queue)
            self._wake.set()

    async def shutdown(self) -> None:
        async with self._lock:
            self._subscribers.clear()
            self._wake.set()
            task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._connected.clear()

    def _on_event(self, _connection: Any, _pid: int, _channel: str, payload: str) -> None:
        try:
            event = json.loads(payload)
        except (TypeError, ValueError):
            logger.warning("Ignoring malformed dashboard event from PostgreSQL")
            return
        if not isinstance(event, dict) or event.get("audience") not in _ALLOWED_AUDIENCES:
            return

        for queue in tuple(self._subscribers):
            if queue.full():
                # A later committed notification prompts a fresh authorized
                # snapshot. Keep only the newest hint for slow consumers.
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass

    async def _run(self) -> None:
        backoff = 0.5
        while True:
            if not self._subscribers:
                self._wake.clear()
                if not self._subscribers:
                    await self._wake.wait()
                continue

            connection = None
            try:
                import asyncpg

                url = make_url(settings.database_url).set(drivername="postgresql")
                connection = await asyncpg.connect(
                    dsn=url.render_as_string(hide_password=False), timeout=8
                )
                await connection.add_listener(DASHBOARD_EVENTS_CHANNEL, self._on_event)
                self._connection = connection
                self._connected.set()
                backoff = 0.5
                while self._subscribers and not connection.is_closed():
                    await asyncio.sleep(0.5)
            except asyncio.CancelledError:
                raise
            except Exception:
                self._connected.clear()
                logger.exception("Dashboard PostgreSQL listener failed; reconnecting")
            finally:
                self._connected.clear()
                if self._connection is connection:
                    self._connection = None
                if connection is not None:
                    try:
                        if not connection.is_closed():
                            await connection.close()
                    except Exception:
                        logger.debug("Could not close dashboard listener connection", exc_info=True)

            if self._subscribers:
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 15)


_hub = DashboardEventHub()


async def subscribe_dashboard_events(
    queue: asyncio.Queue[dict[str, Any]],
) -> DashboardEventSubscription:
    return await _hub.subscribe(queue)


async def shutdown_dashboard_event_hub() -> None:
    await _hub.shutdown()
