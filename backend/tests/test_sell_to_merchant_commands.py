from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from app.models.entities import Merchant, Product, ProductProp, ProductMerchantStock, StockMovement
from app.services.sell_commands import parse_sell_command
from app.services.inventory import sell_unassigned_stock_to_merchant


class _Rows:
    def __init__(self, rows):
        self.rows = list(rows)

    def all(self):
        return self.rows


class _Session:
    def __init__(self, scalar_results, row_results):
        self.scalar_results = list(scalar_results)
        self.row_results = list(row_results)
        self.added = []
        self.flushed = 0

    async def scalar(self, _statement):
        if not self.scalar_results:
            raise AssertionError("Unexpected scalar query in sell inventory test")
        return self.scalar_results.pop(0)

    async def scalars(self, _statement):
        if not self.row_results:
            raise AssertionError("Unexpected scalars query in sell inventory test")
        return _Rows(self.row_results.pop(0))

    def add(self, row):
        self.added.append(row)

    async def flush(self):
        self.flushed += 1
        for row in self.added:
            if getattr(row, "id", None) is None:
                row.id = uuid4()


def _catalog():
    now = datetime.now(timezone.utc)
    product = Product(
        id=uuid4(), name="Samsung S26", sku="SAM-S26", price=Decimal("100.00"),
        quantity=55, status="active", created_at=now, updated_at=now,
    )
    merchant = Merchant(
        id=uuid4(), name="Noon", slug="noon", merchant_type="marketplace",
        is_active=True, is_system=True,
    )
    props = [
        ProductProp(
            id=uuid4(), product_id=product.id, price=Decimal("100.00"), quantity=10,
            color_name="White", color_hex="#FFFFFF", currency="EGP",
            created_at=now - timedelta(days=3), updated_at=now,
        ),
        ProductProp(
            id=uuid4(), product_id=product.id, price=Decimal("110.00"), quantity=15,
            color_name="Black", color_hex="#000000", currency="EGP",
            created_at=now - timedelta(days=2), updated_at=now,
        ),
        ProductProp(
            id=uuid4(), product_id=product.id, price=Decimal("120.00"), quantity=30,
            color_name="White", color_hex="#FFFFFF", currency="USD",
            created_at=now - timedelta(days=1), updated_at=now,
        ),
    ]
    product.product_props = props
    for prop in props:
        prop.merchant_stocks = []
    return product, merchant, props


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("sell to noon", {"merchant_identifier": "Noon", "quantity": None, "color_name": None, "price": None}),
        ("sell to amazon white", {"merchant_identifier": "Amazon Egypt", "quantity": None, "color_name": "white", "price": None}),
        ("sell to noon 21 quantity", {"merchant_identifier": "Noon", "quantity": 21, "color_name": None, "price": None}),
        ("sell to noon 21 quantity black", {"merchant_identifier": "Noon", "quantity": 21, "color_name": "black", "price": None}),
        ("sell to noon 21 quantity price 50000", {"merchant_identifier": "Noon", "quantity": 21, "price": "50000.00", "currency": "EGP"}),
        ("sell to noon price 50000 USD", {"merchant_identifier": "Noon", "quantity": None, "price": "50000.00", "currency": "USD"}),
        ("sell to noon price 50000 CNY", {"merchant_identifier": "Noon", "quantity": None, "price": "50000.00", "currency": "CNY"}),
        ("sell to noon price 50000 currency JPY", {"merchant_identifier": "Noon", "quantity": None, "price": "50000.00", "currency": "JPY"}),
        ("بيع الى نون ٢١ وحدة ابيض", {"merchant_identifier": "Noon", "quantity": 21, "color_name": "ابيض"}),
    ],
)
def test_sell_command_examples_parse_deterministically(message, expected):
    command = parse_sell_command(message)
    assert command is not None
    assert command["action"] == "sell_to_merchant"
    for key, value in expected.items():
        assert command[key] == value


def test_sell_command_requires_an_explicit_merchant():
    command = parse_sell_command("sell this product")
    assert command["needs_clarification"] is True
    assert command["merchant_identifier"] is None


def test_sell_command_is_routed_to_database_from_default_photo_tab():
    from app.services.product_command_rules import is_explicit_product_update_request

    assert is_explicit_product_update_request("sell to noon") is True
    assert is_explicit_product_update_request("sell Samsung S26 21 quantity to noon") is True


@pytest.mark.asyncio
async def test_product_command_parser_returns_sell_action_without_calling_llm(monkeypatch):
    from app.services import product_command

    monkeypatch.setattr(
        product_command, "get_chat_model",
        lambda: (_ for _ in ()).throw(AssertionError("Sell commands must be parsed deterministically")),
    )
    command = await product_command.parse_product_command("sell to noon 21 quantity black price 50000")
    assert command["action"] == "sell_to_merchant"
    assert command["merchant_identifier"] == "Noon"
    assert command["quantity"] == 21
    assert command["color_hex"] == "#000000"
    assert command["price"] == "50000.00"
    assert command["currency"] == "EGP"


@pytest.mark.asyncio
async def test_sell_without_quantity_or_colour_moves_only_oldest_available_batch():
    product, merchant, props = _catalog()
    session = _Session([product, merchant, 0, 0, 0, None], [props])

    result = await sell_unassigned_stock_to_merchant(
        session, product, merchant_identifier="Noon", actor_user_id=uuid4(),
    )

    balances = [row for row in session.added if isinstance(row, ProductMerchantStock)]
    movements = [row for row in session.added if isinstance(row, StockMovement)]
    assert result["quantity_moved"] == 10
    assert result["batch_selection"] == "oldest_batch"
    assert len(balances) == len(movements) == 1
    assert balances[0].product_prop_id == props[0].id
    assert balances[0].quantity == 10
    assert product.quantity == 55
    assert props[0].quantity == 10


@pytest.mark.asyncio
async def test_sell_colour_without_quantity_moves_every_available_matching_colour_batch():
    product, _merchant, props = _catalog()
    session = _Session([product, _merchant, 0, 0, 0, None, None], [props])

    result = await sell_unassigned_stock_to_merchant(
        session, product, merchant_identifier="Noon", color_name="White",
        color_hex="#FFFFFF", actor_user_id=uuid4(),
    )

    balances = [row for row in session.added if isinstance(row, ProductMerchantStock)]
    assert result["quantity_moved"] == 40
    assert result["batch_selection"] == "color_all_fifo"
    assert [row.product_prop_id for row in balances] == [props[0].id, props[2].id]
    assert [row.quantity for row in balances] == [10, 30]


@pytest.mark.asyncio
async def test_sell_exact_quantity_consumes_oldest_batches_fifo():
    product, _merchant, props = _catalog()
    session = _Session([product, _merchant, 0, 0, 0, None, None], [props])

    result = await sell_unassigned_stock_to_merchant(
        session, product, merchant_identifier="Noon", quantity=21,
        actor_user_id=uuid4(),
    )

    balances = [row for row in session.added if isinstance(row, ProductMerchantStock)]
    assert result["quantity_moved"] == 21
    assert [row.product_prop_id for row in balances] == [props[0].id, props[1].id]
    assert [row.quantity for row in balances] == [10, 11]


@pytest.mark.asyncio
async def test_sell_rejects_missing_colour_and_lists_available_colours_without_mutation():
    product, _merchant, props = _catalog()
    session = _Session([product, _merchant, 0, 0, 0], [props])

    with pytest.raises(ValueError, match="Available colours: Black, White"):
        await sell_unassigned_stock_to_merchant(
            session, product, merchant_identifier="Noon", color_name="Green",
            color_hex="#388E3C", actor_user_id=uuid4(),
        )

    assert session.added == []
    assert [prop.price for prop in props] == [Decimal("100.00"), Decimal("110.00"), Decimal("120.00")]


@pytest.mark.asyncio
async def test_sell_with_price_updates_only_touched_batches_and_defaults_currency_to_egp():
    product, _merchant, props = _catalog()
    session = _Session([product, _merchant, 0, 0, 0, None, None], [props])

    result = await sell_unassigned_stock_to_merchant(
        session, product, merchant_identifier="Noon", quantity=21,
        price="50000", currency=None, actor_user_id=uuid4(),
    )

    assert props[0].price == Decimal("50000.00")
    assert props[0].currency == "EGP"
    assert props[1].price == Decimal("50000.00")
    assert props[1].currency == "EGP"
    assert props[2].price == Decimal("120.00")
    assert props[2].currency == "USD"
    assert result["price"] == "50000.00"
    assert result["currency"] == "EGP"
    assert result["price_updated"] is True


@pytest.mark.asyncio
async def test_sell_insufficient_quantity_is_atomic_and_does_not_partially_allocate():
    product, _merchant, props = _catalog()
    session = _Session([product, _merchant, 0, 0, 0], [props])

    with pytest.raises(ValueError, match=r"Only 55 unassigned unit\(s\) are available"):
        await sell_unassigned_stock_to_merchant(
            session, product, merchant_identifier="Noon", quantity=56,
            actor_user_id=uuid4(),
        )

    assert session.added == []


def test_sell_color_hex_and_name_must_agree():
    product, _merchant, props = _catalog()
    session = _Session([product, _merchant, 0, 0, 0], [props])

    with pytest.raises(ValueError, match="colour name and HEX code conflict"):
        import asyncio
        asyncio.run(sell_unassigned_stock_to_merchant(
            session, product, merchant_identifier="Noon",
            color_name="White", color_hex="#000000", actor_user_id=uuid4(),
        ))

    assert session.added == []



@pytest.mark.asyncio
async def test_sell_color_matches_by_canonical_hex_across_arabic_and_english_names():
    product, merchant, props = _catalog()
    props[0].color_name = "White"
    session = _Session([product, merchant, 0, 0, 0, None, None], [props])

    result = await sell_unassigned_stock_to_merchant(
        session, product, merchant_identifier="Noon",
        color_name="ابيض", color_hex="#FFFFFF", actor_user_id=uuid4(),
    )

    assert result["quantity_moved"] == 40
    assert [item["color_name"] for item in result["items"]] == ["White", "White"]


@pytest.mark.asyncio
async def test_sell_quantity_uses_only_unassigned_stock_after_other_merchant_allocations():
    product, merchant, props = _catalog()
    # Older batches already have 6 and 5 units allocated to other merchants.
    # Only the remaining 4, 15 and 25 units may be moved to this merchant.
    session = _Session([product, merchant, 6, 0, 5, None, None, None], [props])

    result = await sell_unassigned_stock_to_merchant(
        session, product, merchant_identifier="Noon", quantity=21,
        actor_user_id=uuid4(),
    )

    balances = [row for row in session.added if isinstance(row, ProductMerchantStock)]
    assert result["quantity_moved"] == 21
    assert [row.quantity for row in balances] == [4, 15, 2]
    assert [row.product_prop_id for row in balances] == [prop.id for prop in props]
    assert product.quantity == 55
