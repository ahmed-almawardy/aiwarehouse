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
    routes = [r for r in products.router.routes if getattr(r, "path", "").endswith("/send-to-website")]
    assert len(routes) == 2  # one product (Add product), and the ticked variants (Reports & tools)
    for route in routes:
        assert route.methods == {"POST"}
        assert any(dep.call is products.require_admin_or_dev for dep in route.dependant.dependencies)


# ---- Reports & tools: the ticked variants ------------------------------------------------------------------------------

class BulkDb(FakeDb):
    """Answers the variants' products (with how many of each were ticked), then the products, then the recipients."""

    def __init__(self, counts, found, recipient_ids):
        super().__init__(recipient_ids)
        self.counts, self.found = counts, found
        self.asked = []

    async def execute(self, statement):
        return _Rows(self.counts)

    async def scalars(self, statement):
        self.asked.append(statement)
        return _Rows(self.found if len(self.asked) == 1 else self.recipient_ids)


def _bulk(db, actor, ids):
    return asyncio.run(products.send_variants_to_website(products.SendToWebsiteIn(variant_ids=ids), db=db, user=actor))


def test_ticked_variants_of_several_products_make_one_notification_each():
    admin, dev = uuid4(), uuid4()
    actor = SimpleNamespace(id=admin, email="sara@example.com")
    phone = SimpleNamespace(id=uuid4(), name="Galaxy S30")
    box = SimpleNamespace(id=uuid4(), name="Box")
    db = BulkDb([(phone.id, 2), (box.id, 1)], [phone, box], [admin, dev])

    result = _bulk(db, actor, [str(uuid4()) for _ in range(3)])

    assert result == {"status": "sent", "products": 2, "variants": 3, "notified": 2} and db.committed
    assert len(db.added) == 2  # one per person, not one per product
    for item in db.added:
        assert item.event_type == "products.sent_to_website"
        assert item.payload["products"] == 2 and item.payload["variants"] == 3 and item.payload["actor_name"] == "sara"
        assert item.payload["product_names"] == ["Box", "Galaxy S30"]
        assert "2 products (3 variants)" in item.message


def test_ticked_variants_of_one_product_are_that_products_notification():
    actor = SimpleNamespace(id=uuid4(), email="sara@example.com")
    phone = SimpleNamespace(id=uuid4(), name="Galaxy S30")
    db = BulkDb([(phone.id, 2)], [phone], [])

    result = _bulk(db, actor, [str(uuid4()), str(uuid4())])

    assert result["products"] == 1 and result["variants"] == 2
    [item] = db.added
    assert item.event_type == "product.sent_to_website" and item.resource_id == phone.id and item.payload["variants"] == 2


def test_ticked_variants_that_are_gone_or_not_ids_are_refused():
    actor = SimpleNamespace(id=uuid4(), email="sara@example.com")
    with pytest.raises(HTTPException) as gone:
        _bulk(BulkDb([], [], [uuid4()]), actor, [str(uuid4())])
    assert gone.value.status_code == 404
    with pytest.raises(HTTPException) as wrong:
        _bulk(BulkDb([], [], [uuid4()]), actor, ["not-an-id"])
    assert wrong.value.status_code == 422
