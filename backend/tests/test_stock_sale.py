"""Chat sale commands: parsing, merchant/color resolution and the batch-aware sale itself.

The database tests need a real PostgreSQL (``TEST_DATABASE_URL=postgresql+asyncpg://...``)
because they verify row locking order, ledger rows and aggregates; they are skipped otherwise.
"""
import os
import sys
import types
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.core.config import settings
from app.models.entities import (
    Merchant, Product, ProductBarcode, ProductImage, ProductMerchantStock, ProductProp, StockMovement, User,
)
from app.services import stock_sale
from app.services.stock_sale import color_matches, resolve_merchant, run_sale, sell_product_stock
from app.services.unstock_command import is_sell_command_text

# ---------------------------------------------------------------- parsing ----

_TEST_FILLER = {
    "sell", "sold", "sale", "unstock", "stock", "out", "to", "for", "at", "from",
    "quantity", "qty", "unit", "units", "piece", "pieces", "item", "items", "price",
    "cost", "currency", "بيع", "بع", "الى", "الي", "ل", "عند", "كمية", "الكمية",
    "عدد", "وحدة", "وحدات", "قطعة", "قطع", "سعر", "السعر", "بسعر",
}


def _test_sale_words(text):
    import re
    return [word for word in re.split(r"[\s,،;:()\-_/]+", (text or "").casefold()) if word and word not in _TEST_FILLER]


def _test_sale_command(message):
    """Build an inventory-service payload for DB tests; production parsing is tested against a fake LLM."""
    import re

    raw = message or ""
    normalized = raw.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789"))
    lower = normalized.casefold()
    merchant_match = re.search(r"\bto\s+(noon|noone|jumia|walmart|amazon(?:\s+egypt)?)\b", lower)
    if merchant_match:
        merchant = merchant_match.group(1).title() if merchant_match.group(1) != "amazon egypt" else "Amazon Egypt"
    elif "لنون" in lower or "نون" in lower:
        merchant = "Noon"
    elif "لجوميا" in lower or "جوميا" in lower:
        merchant = "Jumia"
    else:
        merchant = None

    # "5 units" or "quantity 5": the amount may come before or after its label.
    quantity_match = re.search(r"(\d[\d,]*)\s*(?:quantity|qty|units?|pieces?|وحدة|وحدات|قطعة|قطع)|(?:quantity|qty)\s*(\d[\d,]*)", lower)
    quantity_group = (1 if quantity_match.group(1) else 2) if quantity_match else None
    quantity = int(quantity_match.group(quantity_group).replace(",", "")) if quantity_match else None
    price_match = re.search(r"(?:price|cost|السعر|سعر|بسعر)\s*(?:is|هو|=|:)?\s*(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*(?:السعر|سعر)", lower)
    currency_match = re.search(r"\b(usd|eur|egp|gbp|sar|aed)\b|جنيه|دولار|يورو", lower)  # ``lower`` is lower-cased
    currency = (currency_match.group(1).upper() if currency_match and currency_match.group(1) else
                "USD" if "دولار" in lower else "EUR" if "يورو" in lower else "EGP")
    price_text = next((value for value in price_match.groups() if value), None) if price_match else None
    if price_text is None and currency_match:
        nums = [m.group(0) for m in re.finditer(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?![\w.])", lower)]
        if len(nums) == 1 and not quantity_match:
            price_text = nums[0]
    price = f"{Decimal(price_text.replace(',', '')).quantize(Decimal('0.01')):.2f}" if price_text else None

    color = next((name for name in ("white", "black", "red", "blue", "green", "ابيض", "أبيض", "اسود", "أسود", "احمر", "أحمر") if name in lower), None)
    number_spans = [(m.start(), m.end()) for m in re.finditer(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?![\w.])", lower)]
    recognized = []
    for span in number_spans:
        if quantity_match and span[0] == quantity_match.start(quantity_group):
            recognized.append(span)
        if price_match and any(span[0] == price_match.start(i) for i in (1, 2) if price_match.group(i)):
            recognized.append(span)
    unclear = len(number_spans) > 1 and not price_match and not (quantity_match and len(number_spans) == 1)
    if len(number_spans) > 1 and len(recognized) < len(number_spans):
        unclear = True
    return {
        "action": "sell", "sale_quantity": quantity, "sale_unit_price": price,
        "merchant_identifier": merchant, "color_name": color, "color_hex": None,
        "currency": currency, "currency_explicit": bool(currency_match),
        "lang": "ar" if re.search(r"[\u0600-\u06ff]", raw) else "en",
        "needs_clarification": unclear, "clarification_message": (
            "لم أتمكن من تحديد الكمية أو السعر بدقة. لم يتم البيع." if unclear else None
        ),
    }


@pytest.mark.parametrize("message", [
    "sell to noon", "sell to noon white", "sell to noon 21 quantity", "unstock 5 units from noon",
    "remove from stock 3 noon", "بيع 5 وحدات لنون", "بع لنون ابيض",
])
def test_sale_intent_guard_recognises_possible_sale_messages(message):
    assert is_sell_command_text(message)


@pytest.mark.parametrize("message", [
    "how does selling work?", "what is the sell price?", "restock noon by 20",
    "increase quantity by 500", "set price to 500", "Create a product with price 20 and quantity 5", "",
])
def test_sale_intent_guard_ignores_non_sale_messages(message):
    assert not is_sell_command_text(message)


# ------------------------------------------------- merchant / color matching ----


def _merchants():
    return [
        Merchant(id=uuid4(), name="Amazon Egypt", slug="amazon-egypt", is_active=True),
        Merchant(id=uuid4(), name="Noon", slug="noon", is_active=True),
        Merchant(id=uuid4(), name="Jumia", slug="jumia", is_active=True),
    ]


@pytest.mark.parametrize(("text", "expected", "left"), [
    ("sell to noon white", "Noon", ["white"]),
    ("sell to NOON", "Noon", []),
    ("sell to amazon black", "Amazon Egypt", ["black"]),
    ("sell to amazon egypt", "Amazon Egypt", []),
    ("sell to noone", "Noon", []),            # typo from the request examples
    ("بيع لنون", "Noon", []),                 # attached Arabic "to" prefix
    ("بيع لامازون", "Amazon Egypt", []),
    ("بيع الى نون ابيض", "Noon", ["ابيض"]),
])
def test_merchant_resolution(text, expected, left):
    merchant, ambiguous, rest = resolve_merchant(text, _merchants())
    assert (merchant.name if merchant else None) == expected and not ambiguous
    if left is not None:
        assert _test_sale_words(" ".join(rest)) == left


def test_unknown_or_ambiguous_merchant_is_not_guessed():
    assert resolve_merchant("sell to walmart", _merchants())[0] is None
    twins = _merchants() + [Merchant(id=uuid4(), name="Amazon UAE", slug="amazon-uae", is_active=True)]
    merchant, ambiguous, _ = resolve_merchant("sell to amazon", twins)
    assert merchant is None and {m.name for m in ambiguous} == {"Amazon Egypt", "Amazon UAE"}


@pytest.mark.parametrize(("phrase", "name", "hex_", "expected"), [
    ("white", "White", "#FFFFFF", True),
    ("white", "Pearl White", "#F5F5F0", True),
    ("black", "Blackberry", "#4F0F3A", False),
    ("ابيض", "White", "#FFFFFF", True),
    ("أسود", "Phantom Black", "#1C1C1E", True),
    ("black", "White", "#FFFFFF", False),
    ("grey", "Space Gray", "#535150", True),
    ("black", "Midnight", "#000000", True),
])
def test_color_matching(phrase, name, hex_, expected):
    prop = ProductProp(color_name=name, color_hex=hex_)
    assert color_matches(prop, phrase, None) is expected


# --------------------------------------------------------- database tests ----

DB_URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL (PostgreSQL) is not set")


@pytest_asyncio.fixture
async def world():
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    async with factory() as db:
        merchants = {n: Merchant(id=uuid4(), name=n, slug=n.lower().replace(" ", "-"), merchant_type="marketplace")
                     for n in ("Amazon Egypt", "Noon", "Jumia")}
        product = Product(id=uuid4(), name="Galaxy S26", status="in_stock")
        batches = [  # (color, hex, price, quantity) oldest first
            ("White", "#FFFFFF", "100", 10), ("Black", "#000000", "110", 5),
            ("White", "#FFFFFF", "120", 8), ("Blue", "#0000FF", "130", 0),
        ]
        props = [ProductProp(id=uuid4(), product_id=product.id, price=Decimal(p), quantity=q, color_name=c,
                             color_hex=h, currency="EGP", created_at=t0 + timedelta(days=i))
                 for i, (c, h, p, q) in enumerate(batches)]
        db.add_all([*merchants.values(), product])
        await db.flush()
        db.add_all(props)
        await db.commit()
    monkey = stock_sale.AsyncSessionLocal
    stock_sale.AsyncSessionLocal = factory
    yield {"factory": factory, "product": product, "props": props, "merchants": merchants}
    stock_sale.AsyncSessionLocal = monkey
    await engine.dispose()


async def _sell(world, message, role="admin"):
    command = _test_sale_command(message)
    assert command and not command["needs_clarification"], message
    return await run_sale(str(world["product"].id), command, role=role, actor_user_id=None)


async def _state(world):
    async with world["factory"]() as db:
        product = await db.get(Product, world["product"].id)
        props = (await db.scalars(select(ProductProp).where(ProductProp.product_id == product.id)
                                  .order_by(ProductProp.created_at))).all()
        stocks = (await db.scalars(select(ProductMerchantStock))).all()
        moves = (await db.scalars(select(StockMovement).order_by(StockMovement.created_at))).all()
        return sum(p.quantity for p in props), [p.quantity for p in props], stocks, moves


@needs_db
@pytest.mark.asyncio
async def test_rule1_no_quantity_sells_the_whole_first_batch(world):
    outcome = await _sell(world, "sell to noon")
    assert outcome["status"] == "sold" and outcome["quantity_sold"] == 10
    total, batches, stocks, moves = await _state(world)
    assert (total, batches) == (13, [0, 5, 8, 0])
    assert stocks == []  # allocated to Noon, then sold: no empty "0 units" merchant row is left behind
    assert [m.movement_type for m in moves] == ["stock_allocation", "sale"]
    assert [m.quantity_delta for m in moves] == [10, -10]


@needs_db
@pytest.mark.asyncio
async def test_rule1_skips_sold_out_first_batch(world):
    await _sell(world, "sell to noon")
    outcome = await _sell(world, "sell to jumia")
    assert outcome["stock_movements"][0]["color_name"] == "Black" and outcome["quantity_sold"] == 5


@needs_db
@pytest.mark.asyncio
async def test_rule2_color_without_quantity_sells_every_batch_of_that_color(world):
    outcome = await _sell(world, "sell to noon white")
    assert outcome["quantity_sold"] == 18 and len(outcome["stock_movements"]) == 2
    total, batches, *_ = await _state(world)
    assert (total, batches) == (5, [0, 5, 0, 0])


@needs_db
@pytest.mark.asyncio
async def test_rule3_quantity_takes_oldest_batch_then_spills_to_next(world):
    outcome = await _sell(world, "sell to noon 21 quantity")
    assert [m["quantity_delta"] for m in outcome["stock_movements"]] == [-10, -5, -6]
    total, batches, *_ = await _state(world)
    assert (total, batches) == (2, [0, 0, 2, 0])


@needs_db
@pytest.mark.asyncio
async def test_rule3_small_quantity_stays_in_first_batch(world):
    outcome = await _sell(world, "sell to noon 4 quantity")
    assert len(outcome["stock_movements"]) == 1
    total, batches, *_ = await _state(world)
    assert (total, batches) == (19, [6, 5, 8, 0])


@needs_db
@pytest.mark.asyncio
async def test_rule4_quantity_and_color_only_use_that_color(world):
    outcome = await _sell(world, "sell to noon 12 quantity white")
    assert [m["color_name"] for m in outcome["stock_movements"]] == ["White", "White"]
    total, batches, *_ = await _state(world)
    assert (total, batches) == (11, [0, 5, 6, 0])


@needs_db
@pytest.mark.asyncio
async def test_rule4_missing_color_sells_nothing_and_lists_available_colors(world):
    outcome = await _sell(world, "sell to noon 3 quantity red")
    assert outcome["status"] == "rejected"
    assert "red" in outcome["message"] and "White" in outcome["message"] and "Black" in outcome["message"]
    assert "Blue" not in outcome["message"]  # no stock in blue, so it is not offered
    total, batches, _, moves = await _state(world)
    assert (total, batches, moves) == (23, [10, 5, 8, 0], [])


@needs_db
@pytest.mark.asyncio
async def test_rule4_arabic_reply_for_arabic_request(world):
    outcome = await _sell(world, "بيع 3 وحدات لنون احمر")
    assert outcome["status"] == "rejected" and "الألوان المتاحة" in outcome["message"]


async def _make_tv(world, quantity, price):
    """A product with one batch, like creating it from the chat: ``quantity`` units at ``price``."""
    async with world["factory"]() as db:
        product = Product(id=uuid4(), name="Television", status="in_stock")
        db.add(product)
        await db.flush()
        db.add(ProductProp(product_id=product.id, price=Decimal(price), quantity=quantity, color_name="Black",
                           color_hex="#1A1A1A", currency="EGP"))
        await db.commit()
    return product.id


async def _tv_state(world, product_id):
    from app.services.inventory import list_product_inventory
    async with world["factory"]() as db:
        props = (await db.scalars(select(ProductProp).where(ProductProp.product_id == product_id))).all()
        moves = (await db.scalars(select(StockMovement).where(StockMovement.product_id == product_id)
                                  .order_by(StockMovement.created_at))).all()
        return sum(p.quantity for p in props), [(p.price, p.quantity) for p in props], await list_product_inventory(db, product_id), moves


@needs_db
@pytest.mark.asyncio
@pytest.mark.parametrize(("stock", "price", "sell", "sale_price", "left", "total"), [
    (15, "5000", 5, 2000, 10, "10000.00"),    # first report: sold at a loss
    (5, "1000", 2, 6000, 3, "12000.00"),      # second report: sold above the batch price
])
async def test_a_new_sale_price_never_creates_or_reprices_a_batch(world, stock, price, sell, sale_price, left, total):
    product_id = await _make_tv(world, stock, price)
    command = _test_sale_command(f"sell to noon quantity {sell} price {sale_price}")
    outcome = await run_sale(str(product_id), command, role="admin", actor_user_id=None)
    assert outcome["status"] == "sold" and outcome["sale_total"] == total
    assert f"total {total} EGP" in outcome["message"] and f"Total stock left: {left}" in outcome["message"]
    quantity, batches, inventory, moves = await _tv_state(world, product_id)
    assert quantity == left
    assert batches == [(Decimal(price + ".00"), left)]  # still ONE batch: same price, units deducted
    assert inventory == []  # nothing is left held by Noon, so no "0 units" row
    assert outcome["product"]["quantity"] == left and len(outcome["product"]["product_props"]) == 1
    sale = [m for m in moves if m.movement_type == "sale"]
    assert [(m.quantity_delta, m.merchant_id is not None) for m in sale] == [(-sell, True)]
    assert f"{sale_price}.00 EGP per unit, total {total} EGP" in sale[0].note and f"batch price {price}.00 EGP" in sale[0].note


@needs_db
@pytest.mark.asyncio
async def test_repeated_sales_at_different_prices_keep_one_batch(world):
    product_id = await _make_tv(world, 5, "1000")
    for message in ("sell to noon quantity 1 price 6000", "sell to noon quantity 1 price 700", "sell to noon quantity 1"):
        outcome = await run_sale(str(product_id), _test_sale_command(message), role="admin", actor_user_id=None)
        assert outcome["status"] == "sold"
    quantity, batches, inventory, moves = await _tv_state(world, product_id)
    assert (quantity, batches, inventory) == (2, [(Decimal("1000.00"), 2)], [])
    totals = [m.note.split("total ")[1] for m in moves if m.movement_type == "sale"]
    assert totals == ["6000.00 EGP (batch price 1000.00 EGP)", "700.00 EGP (batch price 1000.00 EGP)", "1000.00 EGP"]


@needs_db
@pytest.mark.asyncio
async def test_units_noon_already_holds_are_sold_and_the_row_is_removed(world):
    from app.services.inventory import allocate_unassigned_stock
    product_id = await _make_tv(world, 5, "1000")
    async with world["factory"]() as db:
        product = await db.get(Product, product_id)
        await allocate_unassigned_stock(db, product, merchant_identifier=world["merchants"]["Noon"].id,
                                        quantity=3, actor_user_id=None)
        await db.commit()
    await run_sale(str(product_id), _test_sale_command("sell to noon quantity 2 price 6000"), role="admin", actor_user_id=None)
    quantity, batches, inventory, _ = await _tv_state(world, product_id)
    assert (quantity, batches) == (3, [(Decimal("1000.00"), 3)])
    assert [(r["merchant_name"], r["quantity"]) for r in inventory] == [("Noon", 1)]  # 3 held - 2 sold, row kept


@needs_db
@pytest.mark.asyncio
async def test_rule5_price_is_recorded_on_the_movement_only(world):
    outcome = await _sell(world, "sell to noon 21 quantity price 50000")
    assert outcome["sale_unit_price"] == "50000.00" and outcome["sale_currency"] == "EGP"
    *_, moves = await _state(world)
    sales = [m for m in moves if m.movement_type == "sale"]
    assert sales and all("50000.00 EGP per unit" in m.note for m in sales)
    async with world["factory"]() as db:
        prices = [p.price for p in (await db.scalars(select(ProductProp).order_by(ProductProp.created_at))).all()]
    assert prices == [Decimal("100.00"), Decimal("110.00"), Decimal("120.00"), Decimal("130.00")]


@needs_db
@pytest.mark.asyncio
@pytest.mark.parametrize(("message", "currency"), [
    ("sell to noon price 50000", "EGP"),            # default
    ("sell to noon price 50000 USD", "USD"),        # explicit
    ("sell to noon 50000 EUR", "EUR"),
    ("sell to noon price 900 جنيه", "EGP"),
])
async def test_rule6_currency_defaults_to_egp_unless_given(world, message, currency):
    outcome = await _sell(world, message)
    assert outcome["status"] == "sold" and outcome["sale_currency"] == currency
    *_, moves = await _state(world)
    assert any(currency in (m.note or "") for m in moves if m.movement_type == "sale")


@needs_db
@pytest.mark.asyncio
async def test_not_enough_stock_changes_nothing(world):
    outcome = await _sell(world, "sell to noon 24 quantity")
    assert outcome["status"] == "rejected" and "23" in outcome["message"]
    total, batches, stocks, moves = await _state(world)
    assert (total, batches, stocks, moves) == (23, [10, 5, 8, 0], [], [])


@needs_db
@pytest.mark.asyncio
async def test_units_held_by_other_merchants_are_never_sold(world):
    async with world["factory"]() as db:
        product = await db.get(Product, world["product"].id)
        from app.services.inventory import allocate_unassigned_stock
        await allocate_unassigned_stock(db, product, merchant_identifier=world["merchants"]["Jumia"].id,
                                        quantity=7, actor_user_id=None, product_prop_id=world["props"][0].id)
        await db.commit()
    refused = await _sell(world, "sell to noon 17 quantity")  # only 3 + 5 + 8 = 16 are Noon's to sell
    assert refused["status"] == "rejected" and "16" in refused["message"]
    outcome = await _sell(world, "sell to noon 16 quantity")
    assert [m["quantity_delta"] for m in outcome["stock_movements"]] == [-3, -5, -8]
    total, batches, stocks, _ = await _state(world)
    assert (total, batches) == (7, [7, 0, 0, 0])
    assert {(s.merchant_id, s.quantity) for s in stocks if s.quantity} == {(world["merchants"]["Jumia"].id, 7)}


@needs_db
@pytest.mark.asyncio
async def test_units_already_held_by_the_merchant_are_sold_first(world):
    async with world["factory"]() as db:
        product = await db.get(Product, world["product"].id)
        from app.services.inventory import allocate_unassigned_stock
        await allocate_unassigned_stock(db, product, merchant_identifier=world["merchants"]["Noon"].id,
                                        quantity=4, actor_user_id=None, product_prop_id=world["props"][0].id)
        await db.commit()
    await _sell(world, "sell to noon 4 quantity")
    *_, moves = await _state(world)
    assert [m.movement_type for m in moves] == ["stock_allocation", "sale"]  # no extra allocation for the sale
    assert moves[-1].quantity_before == 4 and moves[-1].quantity_after == 0


@needs_db
@pytest.mark.asyncio
async def test_missing_unknown_merchant_asks_and_changes_nothing(world):
    for message in ("sell 5 quantity", "sell to walmart 5 quantity"):
        outcome = await _sell(world, message)
        assert outcome["status"] == "needs_clarification" and "Noon" in outcome["message"]
    total, batches, *_ = await _state(world)
    assert (total, batches) == (23, [10, 5, 8, 0])


@needs_db
@pytest.mark.asyncio
async def test_misspelled_merchant_from_the_request_examples_is_resolved(world):
    outcome = await _sell(world, "sell to noone")
    assert outcome["status"] == "sold" and outcome["stock_movements"][0]["merchant_name"] == "Noon"


@needs_db
@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["moderator", "normal"])
async def test_only_stock_managers_can_sell(world, role):
    outcome = await _sell(world, "sell to noon", role=role)
    assert outcome["status"] == "permission_denied"
    total, batches, *_ = await _state(world)
    assert (total, batches) == (23, [10, 5, 8, 0])


@needs_db
@pytest.mark.asyncio
async def test_sold_result_carries_the_refreshed_product(world):
    outcome = await _sell(world, "sell to noon white")
    assert outcome["product"]["quantity"] == 5 and outcome["quantity_after"] == 5


@needs_db
@pytest.mark.asyncio
async def test_sell_product_stock_leaves_commit_to_the_caller(world):
    command = _test_sale_command("sell to noon")
    async with world["factory"]() as db:
        outcome = await sell_product_stock(db, str(world["product"].id), command=command, actor_user_id=None)
        assert outcome["status"] == "sold"
        await db.rollback()
    total, batches, *_ = await _state(world)
    assert (total, batches) == (23, [10, 5, 8, 0])


# ------------------------------------------- the real chat graph, end to end ----


@pytest_asyncio.fixture
async def chat(world, tmp_path, monkeypatch):
    """The compiled LangGraph wired to the test database (no LLM, no vision model, no torch)."""
    try:
        import torch  # noqa: F401
    except ImportError:  # image search is the only torch consumer; the test feeds candidates itself
        monkeypatch.setitem(sys.modules, "app.services.vector_search", types.SimpleNamespace(search_image=lambda *a, **k: []))
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.store.memory import InMemoryStore
    from app.agents import product_graph as g
    from app.agents.state import AgentContext

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    photo = tmp_path / "media" / "original.jpg"
    photo.parent.mkdir(parents=True)
    photo.write_bytes(b"jpeg")
    user = User(id=uuid4(), email=f"{uuid4().hex}@example.com", role="admin", is_active=True)
    async with world["factory"]() as db:
        db.add(user)
        await db.flush()
        db.add_all([
            ProductBarcode(product_id=world["product"].id, value="6221234567890", is_primary=True),
            ProductImage(product_id=world["product"].id, image_path=str(photo), image_type="original"),
        ])
        await db.commit()

    async def no_vision(*args, **kwargs):
        raise RuntimeError("vision model unavailable in tests")

    candidate = {"product_id": str(world["product"].id), "image_path": str(photo), "score": 0.95}
    monkeypatch.setattr(g, "AsyncSessionLocal", world["factory"])
    monkeypatch.setattr(g, "search_image", lambda path, limit: [candidate])
    monkeypatch.setattr(g, "verify_product_candidates_async", no_vision)

    async def fake_ai_product_command(message):
        if is_sell_command_text(message):
            return _test_sale_command(message)
        return {"action": "none"}

    monkeypatch.setattr(g, "parse_product_command", fake_ai_product_command)
    graph = g.build_product_graph(InMemorySaver(), InMemoryStore())

    async def ask(message, *, mode="image", role="admin", barcode=None):
        state = {
            "request_id": str(uuid4()), "mode": mode, "message": message, "barcode": barcode,
            "image_path": str(photo) if mode == "image" else None, "pending_product": None, "chat_context": [],
            "candidates": [], "memory_context": [], "decoded_barcode": None, "matched_product_id": None,
            "product_update_result": None, "verification": None, "description": None, "generated_images": [],
            "result": {}, "approval_draft": None, "assistant_text": "", "error": None,
        }
        return await graph.ainvoke(
            state, config={"configurable": {"thread_id": str(uuid4())}},
            context=AgentContext(user_id=str(user.id), memory_enabled=False, user_role=role),
        )

    return ask


@needs_db
@pytest.mark.asyncio
async def test_photo_chat_sell_to_noon_runs_the_sale_instead_of_a_photo_search(world, chat):
    """The exact screenshot scenario: a product photo plus 'sell to noon'."""
    state = await chat("sell to noon")
    assert state["result"]["catalog_update"]["status"] == "sold"
    assert state["assistant_text"].startswith("Sold 10 unit(s) of Galaxy S26 to Noon")
    assert state["result"]["products"][0]["quantity"] == 13
    total, batches, *_ = await _state(world)
    assert (total, batches) == (13, [0, 5, 8, 0])


@needs_db
@pytest.mark.asyncio
@pytest.mark.parametrize(("message", "total_left", "batches_left"), [
    ("sell to noon white", 5, [0, 5, 0, 0]),
    ("sell to noon 21 quantity", 2, [0, 0, 2, 0]),
    ("sell to noon 3 quantity black price 50000 USD", 20, [10, 2, 8, 0]),
])
async def test_photo_chat_scenarios_update_the_database(world, chat, message, total_left, batches_left):
    state = await chat(message)
    assert state["result"]["catalog_update"]["status"] == "sold", state["assistant_text"]
    total, batches, *_ = await _state(world)
    assert (total, batches) == (total_left, batches_left)


@needs_db
@pytest.mark.asyncio
async def test_photo_chat_missing_color_replies_with_available_colors(world, chat):
    state = await chat("sell to noon 21 quantity red")
    assert state["result"]["catalog_update"]["status"] == "rejected"
    assert "White" in state["assistant_text"] and "Black" in state["assistant_text"]
    total, batches, *_ = await _state(world)
    assert (total, batches) == (23, [10, 5, 8, 0])


@needs_db
@pytest.mark.asyncio
async def test_photo_chat_is_never_a_new_batch_even_with_price_and_quantity(world, chat):
    await chat("sell to noon 21 quantity price 50000")
    async with world["factory"]() as db:
        assert len((await db.scalars(select(ProductProp))).all()) == 4  # no receipt batch was created


@needs_db
@pytest.mark.asyncio
async def test_barcode_chat_sale(world, chat):
    state = await chat("sell to noon 4 quantity", mode="barcode", barcode="6221234567890")
    assert state["result"]["type"] == "barcode_match" and state["result"]["catalog_update"]["status"] == "sold"
    assert state["result"]["product"]["quantity"] == 19


@needs_db
@pytest.mark.asyncio
async def test_chat_sale_by_moderator_is_refused(world, chat):
    state = await chat("sell to noon", role="moderator")
    assert state["result"]["catalog_update"]["status"] == "permission_denied"
    assert "Admin and Dev" in state["assistant_text"]
    total, *_ = await _state(world)
    assert total == 23


@needs_db
@pytest.mark.asyncio
async def test_chat_unreadable_quantity_asks_before_selling(world, chat):
    state = await chat("sell to noon 21 50")
    assert state["result"]["catalog_update"]["status"] == "needs_clarification"
    total, *_ = await _state(world)
    assert total == 23


@needs_db
@pytest.mark.asyncio
async def test_regenerating_a_sale_is_refused_so_stock_is_never_sold_twice(world, chat):
    from fastapi import HTTPException
    from app.api.chat import send_message

    with pytest.raises(HTTPException) as refused:
        await send_message(uuid4(), None, message="sell to noon", mode="image", barcode=None, file=None,
                           message_id=uuid4(), db=None, user=None)
    assert refused.value.status_code == 409
