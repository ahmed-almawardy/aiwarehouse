# ruff: noqa: F811  (the imported `world` fixture is used as a parameter)
"""A variant's optional "Set of" (pieces in one unit): empty, or a positive whole number; on Add and on Edit.

Needs PostgreSQL (``TEST_DATABASE_URL``).
"""
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from tests.test_add_inventory import _payload, _post, _variant, needs_db, world  # noqa: F401  (fixture)


def _with_set(variant: dict, value) -> dict:
    return {**variant, "set_of": value}


@needs_db
async def test_add_product_keeps_each_variants_set_of_or_none(world):
    tag = uuid4().hex[:6]
    created = await _post(world, _payload(
        _with_set(_variant(world.noon.id, f"SET-A-{tag}"), 6),
        _variant(world.noon.id, f"SET-B-{tag}", color_name="أبيض", color_hex="#ffffff"),
        name=f"Glasses {tag}"))
    assert created.status_code == 201, created.text
    assert [prop["set_of"] for prop in created.json()["product"]["product_props"]] == [6, None]
    for wrong in (0, -2, 1.5, "six"):
        refused = await _post(world, _payload(_with_set(_variant(world.noon.id, f"SET-X-{tag}"), wrong), name=f"Bad {tag}"))
        assert refused.status_code == 422, wrong


@needs_db
async def test_edit_sets_changes_and_clears_set_of(world):
    tag = uuid4().hex[:6]
    product = (await _post(world, _payload(_variant(world.noon.id, f"SET-E-{tag}"), name=f"Cups {tag}"))).json()["product"]
    prop = product["product_props"][0]["id"]
    url = f"/api/v1/products/{product['id']}/props/{prop}"

    async def set_of(body):
        answer = await world.client.patch(url, json=body)
        assert answer.status_code == 200, answer.text
        return answer.json()["product_prop"]["set_of"]

    assert await set_of({"set_of": 12}) == 12
    assert await set_of({"price": "10.00"}) == 12  # left out: unchanged
    assert await set_of({"set_of": None}) is None  # cleared
    assert (await world.client.patch(url, json={"set_of": 0})).status_code == 422

    added = await world.client.post(f"/api/v1/products/{product['id']}/props", json={
        "price": "5.00", "quantity": 1, "color_name": "Red", "color_hex": "#ff0000", "set_of": 4,
        "merchant_skus": [{"merchant_id": str(world.noon.id), "sku": f"SET-N-{tag}"}]})
    assert added.status_code == 201, added.text
    assert added.json()["product_prop"]["set_of"] == 4

    async with world.factory() as db:  # the database refuses zero too
        try:
            await db.execute(text("UPDATE product_props SET set_of = 0 WHERE id = :id"), {"id": prop})
            raise AssertionError("set_of 0 was stored")
        except IntegrityError:
            await db.rollback()
