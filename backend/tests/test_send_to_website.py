"""POST /api/v1/products/{id}/send-to-website: an `product.sent_to_website` notification for every Admin and Dev.

Runs the endpoint function with a fake session (no PostgreSQL needed).
"""
import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api import products
from app.models.entities import AdminNotification


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


class FakeDb:
    def __init__(self, recipient_ids):
        self.recipient_ids = recipient_ids
        self.added = []
        self.committed = False

    async def scalars(self, statement):
        return _Rows(self.recipient_ids)

    def add(self, item):
        self.added.append(item)

    async def commit(self):
        self.committed = True


def _product(variants):
    return SimpleNamespace(id=uuid4(), name="Galaxy S30", product_props=[object()] * variants)


def _send(monkeypatch, product, db, actor):
    async def load(_db, _product_id, **_kwargs):
        return product

    monkeypatch.setattr(products, "_load_product", load)
    return asyncio.run(products.send_product_to_website(str(product.id) if product else "x", db=db, user=actor))


def test_every_admin_and_dev_is_notified_once(monkeypatch):
    admin, dev = uuid4(), uuid4()
    actor = SimpleNamespace(id=admin, email="sara@example.com")
    product = _product(variants=2)
    db = FakeDb([admin, dev])

    result = _send(monkeypatch, product, db, actor)

    notifications = [item for item in db.added if isinstance(item, AdminNotification)]
    assert db.committed is True
    assert result == {"status": "sent", "product_id": str(product.id), "notified": 2}
    assert {item.recipient_user_id for item in notifications} == {admin, dev}
    for item in notifications:
        assert item.event_type == "product.sent_to_website"
        assert item.resource_type == "product" and item.resource_id == product.id
        assert item.payload["product_name"] == "Galaxy S30"
        assert item.payload["actor_name"] == "sara"
        assert item.payload["variants"] == 2
        assert "sara" in item.message and "Galaxy S30" in item.message


def test_the_sender_is_always_notified(monkeypatch):
    sender = uuid4()
    actor = SimpleNamespace(id=sender, email="dev@example.com")
    db = FakeDb([])  # e.g. the sender's role was changed meanwhile

    result = _send(monkeypatch, _product(variants=1), db, actor)

    assert result["notified"] == 1
    assert [item.recipient_user_id for item in db.added] == [sender]


def test_a_product_without_a_variant_is_refused(monkeypatch):
    db = FakeDb([uuid4()])
    actor = SimpleNamespace(id=uuid4(), email="sara@example.com")

    with pytest.raises(HTTPException) as refused:
        _send(monkeypatch, _product(variants=0), db, actor)

    assert refused.value.status_code == 422
    assert db.added == [] and db.committed is False


def test_an_unknown_product_is_a_404(monkeypatch):
    async def load(_db, _product_id, **_kwargs):
        return None

    monkeypatch.setattr(products, "_load_product", load)
    db = FakeDb([uuid4()])
    actor = SimpleNamespace(id=uuid4(), email="sara@example.com")

    with pytest.raises(HTTPException) as missing:
        asyncio.run(products.send_product_to_website(str(uuid4()), db=db, user=actor))

    assert missing.value.status_code == 404
    assert db.added == []


def test_only_admin_and_dev_can_call_it():
    route = next(r for r in products.router.routes if getattr(r, "path", "").endswith("/send-to-website"))
    assert route.methods == {"POST"}
    assert any(dep.call is products.require_admin_or_dev for dep in route.dependant.dependencies)
