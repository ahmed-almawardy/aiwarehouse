# ruff: noqa: F811  (the imported `world` fixture is used as a parameter)
"""Stock rows: each stock-in keeps what is left of it; withdrawn rows leave the Stock In / Stock Out lists.

Needs PostgreSQL (``TEST_DATABASE_URL``).
"""
import importlib.util
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import select, text, update

from app.models.entities import MerchantStockMovement, StockReceipt
from tests.test_add_inventory import _payload, _post, _variant, needs_db, world  # noqa: F401  (fixture)


async def _create(world, quantity=4):
    tag = uuid4().hex[:6]
    response = await _post(world, _payload(_variant(world.noon.id, f"ROW-{tag}", quantity=quantity), name=f"Phone {tag}"))
    assert response.status_code == 201, response.text
    product = response.json()["product"]
    return product["id"], product["product_props"][0]["id"]


async def _stock_in(world, product_id, prop_id, quantity, price="1400.00"):
    response = await world.client.post(f"/api/v1/products/{product_id}/props/{prop_id}/stock-in",
                                       json={"merchant_id": str(world.noon.id), "quantity": quantity, "unit_price": price})
    assert response.status_code == 201, response.text
    return response.json()["receipt"]


async def _withdraw(world, product_id, prop_id, quantity, receipt_id=None):
    body = {"merchant_id": str(world.amazon.id), "quantity": quantity, **({"receipt_id": receipt_id} if receipt_id else {})}
    return await world.client.post(f"/api/v1/products/{product_id}/props/{prop_id}/withdraw", json=body)


async def _rows(world, prop_id, *, open_only=True, limit=25, offset=0):
    response = await world.client.get("/api/v1/admin/receipts", params={
        "product_prop_id": prop_id, "open_only": str(open_only).lower(), "limit": limit, "offset": offset})
    assert response.status_code == 200, response.text
    return response.json()


@needs_db
async def test_a_withdrawn_row_leaves_the_stock_lists_but_stays_in_the_ledger(world):
    product_id, prop_id = await _create(world, quantity=4)
    opening = (await _rows(world, prop_id))["items"]
    assert [(row["receipt_type"], row["quantity"], row["remaining_quantity"]) for row in opening] == [("initial", 4, 4)]
    added = await _stock_in(world, product_id, prop_id, 6)
    assert added["remaining_quantity"] == 6
    assert [row["remaining_quantity"] for row in (await _rows(world, prop_id))["items"]] == [6, 4]  # newest first

    part = await _withdraw(world, product_id, prop_id, 2, added["id"])
    assert part.status_code == 201, part.text
    assert part.json()["withdrawal"]["stock_receipt_id"] == added["id"]
    assert [row["remaining_quantity"] for row in (await _rows(world, prop_id))["items"]] == [4, 4]

    rest = await _withdraw(world, product_id, prop_id, 4, added["id"])
    assert rest.status_code == 201, rest.text
    open_rows = await _rows(world, prop_id)
    assert [row["id"] for row in open_rows["items"]] == [opening[0]["id"]] and open_rows["total"] == 1
    assert open_rows["totals"][0]["remaining"] == 4
    ledger = await _rows(world, prop_id, open_only=False)
    assert {row["id"]: row["remaining_quantity"] for row in ledger["items"]} == {added["id"]: 0, opening[0]["id"]: 4}
    variant = rest.json()["product"]["product_props"][0]
    assert variant["quantity"] == 4


@needs_db
async def test_a_row_cannot_give_more_than_it_holds_or_belong_to_another_variant(world):
    product_id, prop_id = await _create(world, quantity=3)
    other_product, other_prop = await _create(world, quantity=2)
    added = await _stock_in(world, product_id, prop_id, 2)  # the variant holds 5, this row 2
    over = await _withdraw(world, product_id, prop_id, 3, added["id"])
    assert over.status_code == 422 and "Only 2 unit(s) are left in this stock row" in over.json()["detail"]
    foreign = await _withdraw(world, product_id, prop_id, 1, (await _rows(world, other_prop))["items"][0]["id"])
    assert foreign.status_code == 404
    assert [row["remaining_quantity"] for row in (await _rows(world, prop_id))["items"]] == [2, 3]  # nothing was taken
    whole = await world.client.post(f"/api/v1/products/{product_id}/props/{prop_id}/withdraw",
                                    json={"merchant_id": str(world.amazon.id), "receipt_id": added["id"]})
    assert whole.status_code == 201 and whole.json()["withdrawal"]["quantity"] == 2  # no quantity: the whole row


@needs_db
async def test_withdrawals_without_a_row_and_negative_corrections_take_the_oldest_rows_first(world):
    product_id, prop_id = await _create(world, quantity=3)
    await _stock_in(world, product_id, prop_id, 5)
    assert (await _withdraw(world, product_id, prop_id, 4)).status_code == 201  # 3 from the opening row, 1 from the newer
    assert [row["remaining_quantity"] for row in (await _rows(world, prop_id))["items"]] == [4]
    corrected = await world.client.patch(f"/api/v1/products/{product_id}/props/{prop_id}", json={"quantity": 1})
    assert corrected.status_code == 200, corrected.text
    rows = (await _rows(world, prop_id))["items"]
    assert [row["remaining_quantity"] for row in rows] == [1]  # the correction row itself is not a stock row
    async with world.factory() as db:
        withdrawal = await db.scalar(select(MerchantStockMovement))
        assert withdrawal.stock_receipt_id is None


@needs_db
async def test_open_rows_are_paged_per_variant(world):
    product_id, prop_id = await _create(world, quantity=1)
    for quantity in range(1, 7):
        await _stock_in(world, product_id, prop_id, quantity)
    first = await _rows(world, prop_id, limit=5)
    second = await _rows(world, prop_id, limit=5, offset=5)
    assert first["total"] == 7 and first["has_more"] and len(first["items"]) == 5
    assert len(second["items"]) == 2 and not second["has_more"]
    assert [row["quantity"] for row in first["items"] + second["items"]] == [6, 5, 4, 3, 2, 1, 1]


@needs_db
async def test_migration_backfill_credits_the_newest_rows(world):
    product_id, prop_id = await _create(world, quantity=4)
    await _stock_in(world, product_id, prop_id, 3)
    await _stock_in(world, product_id, prop_id, 2)
    await _withdraw(world, product_id, prop_id, 5)  # the variant holds 4 of 9
    spec = importlib.util.spec_from_file_location(
        "m0019", Path(__file__).resolve().parents[1] / "alembic/versions/20261208_0019_stock_row_remaining.py")
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    async with world.factory() as db:
        await db.execute(update(StockReceipt).values(remaining_quantity=0))
        await db.execute(text(migration.BACKFILL))
        await db.commit()
        rows = (await db.scalars(select(StockReceipt).where(StockReceipt.product_prop_id == UUID(prop_id))
                                 .order_by(StockReceipt.created_at))).all()
    assert [(row.quantity, row.remaining_quantity) for row in rows] == [(4, 0), (3, 2), (2, 2)]


@needs_db
async def test_only_the_stock_in_price_may_be_negative(world):
    """A stock-in may carry a negative unit price (a credit from the merchant); the variant's own price may not."""
    from tests.test_add_inventory import _payload, _post, _variant
    product = (await _post(world, _payload(_variant(world.noon.id, "NEG-1"), name="Credit test"))).json()["product"]
    prop = product["product_props"][0]["id"]
    credit = await _stock_in(world, product["id"], prop, 2, price="-50.00")
    assert credit["unit_price"] == "-50.00", credit
    rows = (await _rows(world, prop))["items"]
    assert any(row["unit_price"] == "-50.00" for row in rows)
    refused = await world.client.patch(f"/api/v1/products/{product['id']}/props/{prop}", json={"price": "-1.00"})
    assert refused.status_code == 422  # the variant's price stays 0 or more
    too_big = await world.client.post(f"/api/v1/products/{product['id']}/props/{prop}/stock-in",
                                      json={"merchant_id": str(world.noon.id), "quantity": 1, "unit_price": "-99999999999.00"})
    assert too_big.status_code == 422
