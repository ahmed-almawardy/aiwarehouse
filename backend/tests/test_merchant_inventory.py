from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.models.entities import Merchant, Product, ProductProp, ProductMerchantStock, StockMovement
from app.schemas import MerchantCreate, ProductCreate, ProductPropCreate, ProductStockReceive
from app.services.inventory import apply_merchant_stock_delta, merchant_dict, serialize_inventory_value_totals


class _Rows:
    def __init__(self, rows): self.rows = list(rows)
    def all(self): return self.rows


class FakeSession:
    """Queued query results. The product total (SUM of variant quantities) is computed from ``props``."""

    def __init__(self, scalar_results=(), row_results=(), props=()):
        self.scalar_results = list(scalar_results)
        self.row_results = list(row_results)
        self.props = props
        self.added = []
        self.flush_count = 0
        self.statements = []

    async def scalar(self, statement):
        self.statements.append(statement)
        if "product_barcodes" in str(statement).lower():  # a new variant's barcode is checked for uniqueness: no clash
            return None
        if "sum(product_props.quantity)" in str(statement).lower():
            return sum(int(prop.quantity or 0) for prop in self.props)
        if not self.scalar_results:
            raise AssertionError(f"Unexpected scalar query: {statement}")
        return self.scalar_results.pop(0)

    async def scalars(self, statement):
        if not self.row_results:
            raise AssertionError(f"Unexpected scalars query: {statement}")
        return _Rows(self.row_results.pop(0))

    def add(self, instance):
        self.added.append(instance)

    async def flush(self):
        self.flush_count += 1
        for item in self.added:
            if getattr(item, "id", None) is None:
                item.id = uuid4()


def _total(product):
    """Derived product quantity: the sum of its variants."""
    return sum(int(prop.quantity or 0) for prop in product.product_props)


def _product(quantity=12):
    now = datetime.now(timezone.utc)
    product = Product(id=uuid4(), name="Desk Lamp", status="in_stock", created_at=now, updated_at=now)
    product.images = []
    product.barcodes = []
    prop = ProductProp(
        id=uuid4(), product_id=product.id, price=Decimal("350.00"), quantity=quantity,
        color_name="Matte Black", color_hex="#171717", currency="EGP",
        created_at=now, updated_at=now,
    )
    prop.merchant_stocks = []
    product.product_props = [prop]
    return product


def _merchant(name="Amazon Egypt", slug="amazon-egypt", active=True):
    return Merchant(
        id=uuid4(), name=name, slug=slug, merchant_type="marketplace",
        is_active=active, is_system=False,
    )


@pytest.mark.asyncio
async def test_stock_receipt_increases_selected_merchant_and_aggregate_only():
    product = _product(quantity=12)
    merchant = _merchant()
    prop = product.product_props[0]
    balance = ProductMerchantStock(
        id=uuid4(), product_id=product.id, product_prop_id=prop.id, merchant_id=merchant.id, quantity=4,
    )
    prop.quantity = 12
    session = FakeSession([merchant, prop, balance], props=product.product_props)

    result = await apply_merchant_stock_delta(
        session, product, merchant_identifier=merchant.id, quantity_delta=8,
        actor_user_id=uuid4(), note="Shipment #AMZ-100", movement_type="restock",
    )

    assert balance.quantity == 12
    assert _total(product) == 20
    assert result["merchant_name"] == "Amazon Egypt"
    assert result["quantity_before"] == 4
    assert result["quantity_after"] == 12
    assert result["product_quantity"] == 20
    movement = next(item for item in session.added if isinstance(item, StockMovement))
    assert movement.quantity_delta == 8
    assert movement.quantity_before == 4
    assert movement.quantity_after == 12
    assert movement.note == "Shipment #AMZ-100"
    assert session.flush_count >= 1


@pytest.mark.asyncio
async def test_stock_receipt_creates_new_merchant_balance():
    product = _product(quantity=0)
    merchant = _merchant("Noon", "noon")
    prop = product.product_props[0]
    session = FakeSession([merchant, prop, None], props=product.product_props)

    result = await apply_merchant_stock_delta(
        session, product, merchant_identifier="noon", quantity_delta=6,
        actor_user_id=None, movement_type="initial_stock",
    )

    new_balance = next(item for item in session.added if isinstance(item, ProductMerchantStock))
    assert new_balance.quantity == 6
    assert new_balance.product_id == product.id
    assert new_balance.merchant_id == merchant.id
    assert _total(product) == 6
    assert result["quantity_after"] == 6


@pytest.mark.asyncio
async def test_stock_cannot_be_removed_from_a_merchant_that_does_not_have_enough():
    product = _product(quantity=12)
    merchant = _merchant()
    prop = product.product_props[0]
    balance = ProductMerchantStock(
        id=uuid4(), product_id=product.id, product_prop_id=prop.id, merchant_id=merchant.id, quantity=4,
    )
    session = FakeSession([merchant], [[balance], [prop]], props=product.product_props)

    with pytest.raises(ValueError, match="only 4 are available"):
        await apply_merchant_stock_delta(
            session, product, merchant_identifier=merchant.id, quantity_delta=-5,
            actor_user_id=None,
        )

    assert balance.quantity == 4
    assert _total(product) == 12
    assert session.added == []


@pytest.mark.asyncio
async def test_inactive_or_missing_merchant_is_rejected_before_stock_changes():
    product = _product(quantity=12)
    session = FakeSession([None])

    with pytest.raises(ValueError, match="active merchant/dealer"):
        await apply_merchant_stock_delta(
            session, product, merchant_identifier="not-a-merchant", quantity_delta=5,
            actor_user_id=None,
        )

    assert _total(product) == 12
    assert session.added == []


def test_product_create_requires_valid_color_fields():
    base = {"name": "Desk Lamp", "price": "350.00", "quantity": 0}
    with pytest.raises(ValidationError):
        ProductCreate(**base)
    product = ProductCreate(**base, color_name="Matte Black", color_hex="#171717")
    assert product.color_name == "Matte Black"
    assert product.color_hex == "#171717"


def test_stock_receipt_requires_merchant_destination():
    with pytest.raises(ValidationError):
        ProductStockReceive(quantity=3)
    with pytest.raises(ValidationError):
        ProductStockReceive(merchant_id=uuid4(), quantity=0)
    receipt = ProductStockReceive(merchant_id=uuid4(), quantity=3)
    assert receipt.quantity == 3


def test_product_and_product_prop_creation_do_not_require_merchant():
    product = ProductCreate(
        name="Samsung TV", price="850.00", quantity=3,
        color_name="White", color_hex="#FFFFFF", currency="EGP",
    )
    batch = ProductPropCreate(
        price="550.00", quantity=4, color_name="White", color_hex="#FFFFFF", currency="EGP",
    )
    # ProductCreate.merchant_id is only the optional supplier (Product.merchant_from), never a stock allocation.
    assert product.model_dump()["merchant_id"] is None
    assert "merchant_id" not in batch.model_dump()
    assert product.quantity == 3
    assert batch.quantity == 4


@pytest.mark.asyncio
async def test_create_product_prop_batch_keeps_quantity_unassigned_without_merchant():
    from app.services.inventory import create_product_prop_batch

    product = _product(quantity=0)
    session = FakeSession(props=product.product_props)
    prop = await create_product_prop_batch(
        session, product, price="850.00", quantity=3,
        color_name="White", color_hex="#FFFFFF", currency="EGP",
        note="New product batch; merchant assigned later.",
        description_en="White painted wood finish.",
    )
    assert prop.quantity == 3
    assert prop.description_en == "White painted wood finish."
    assert _total(product) + prop.quantity == 3  # the new variant carries the product's new units
    assert not any(isinstance(item, (ProductMerchantStock, StockMovement)) for item in session.added)
    from app.models.entities import ProductBarcode  # every new variant gets its own barcode
    assert [item.product_prop_id for item in session.added if isinstance(item, ProductBarcode)] == [prop.id]
    from app.models.entities import StockReceipt  # ...but the opening quantity is the variant's first stock-in
    [receipt] = [item for item in session.added if isinstance(item, StockReceipt)]
    assert (receipt.receipt_type, receipt.quantity, receipt.variant_quantity_after, receipt.merchant_id) == ("initial", 3, 3, None)


def test_merchant_directory_accepts_future_dealers():
    merchant = MerchantCreate(name="Delta Retail Partner", merchant_type="dealer")
    assert merchant.name == "Delta Retail Partner"
    assert merchant.merchant_type == "dealer"


def test_product_color_and_merchant_stock_are_normalized_database_models():
    # Colour, price and quantity live on the variant only (revision 0f1a5cedf60d).
    assert not {"color_name", "color_hex", "price", "quantity", "sku"} & set(Product.__table__.c.keys())
    assert {"color_name", "color_hex", "price", "quantity"} <= set(ProductProp.__table__.c.keys())
    assert ProductMerchantStock.__table__.c.product_id.foreign_keys
    assert ProductMerchantStock.__table__.c.merchant_id.foreign_keys
    assert StockMovement.__table__.c.merchant_id.foreign_keys
    assert ProductProp.__table__.c.product_id.foreign_keys
    assert ProductProp.__table__.c.price.type.precision == 12
    assert ProductProp.__table__.c.price.type.scale == 2
    assert ProductProp.__table__.c.currency.type.length == 3
    assert ProductMerchantStock.__table__.c.product_prop_id.foreign_keys
    assert any(c.name == "uq_product_prop_merchant_stock" for c in ProductMerchantStock.__table__.constraints)
    assert any(c.name == "ck_product_merchant_stock_nonnegative" for c in ProductMerchantStock.__table__.constraints)


def test_merchant_serializer_exposes_status_and_contact_fields():
    merchant = _merchant()
    data = merchant_dict(merchant)
    assert data["name"] == "Amazon Egypt"
    assert data["slug"] == "amazon-egypt"
    assert data["is_active"] is True
    assert data["merchant_type"] == "marketplace"


@pytest.mark.parametrize("role", ["admin", "dev", "moderator"])
def test_product_editors_can_create_and_edit_product_metadata(role):
    from app.core.permissions import PRODUCT_EDITOR_ROLES, can_write_products

    assert role in PRODUCT_EDITOR_ROLES
    assert can_write_products(role) is True


@pytest.mark.parametrize("role", ["admin", "dev"])
def test_only_admin_and_dev_can_allocate_stock(role):
    from app.core.permissions import can_manage_stock
    assert can_manage_stock(role) is True


@pytest.mark.parametrize("role", ["moderator", "normal"])
def test_moderator_and_normal_cannot_allocate_stock(role):
    from app.core.permissions import can_manage_stock
    assert can_manage_stock(role) is False


def test_normal_cannot_create_or_edit_products():
    from app.core.permissions import can_write_products
    assert can_write_products("normal") is False

@pytest.mark.parametrize(
    ("command", "expected_merchant", "expected_color"),
    [
        ("Restock SKU-1 by 10 at Amazon Egypt, color Matte Black", "Amazon Egypt", "Matte Black"),
        ("استلم ٢٠ وحدة لدى نون لون أبيض", "Noon", "أبيض"),
        ("Stock this at Jumia", "Jumia", None),
        ("Receive 5 units at Website", "Website", None),
        ("Restock 8 units for dealer: Delta Retail Partner", "Delta Retail Partner", None),
        ("Restock SKU-2 at Amazon Egypt with color #1E88E5", "Amazon Egypt", "#1E88E5"),
    ],
)
def test_stock_command_extracts_merchant_and_explicit_color(command, expected_merchant, expected_color):
    from app.services.product_command_rules import extract_color_and_merchant

    result = extract_color_and_merchant(command)
    assert result["merchant_identifier"] == expected_merchant
    if expected_color is not None:
        assert result["color_name"] == expected_color


def test_role_capabilities_keep_product_editing_separate_from_stock_and_merchant_admin():
    from app.core.permissions import can_write_products, can_manage_stock, can_manage_merchants, can_delete_products_via_api
    assert can_write_products("moderator") is True
    assert can_manage_stock("moderator") is False
    assert can_manage_merchants("moderator") is False
    assert can_delete_products_via_api("moderator") is False
    assert can_write_products("normal") is False
    for role in ("admin", "dev"):
        assert can_write_products(role) is True
        assert can_manage_stock(role) is True
        assert can_manage_merchants(role) is True
        assert can_delete_products_via_api(role) is True

@pytest.mark.asyncio
async def test_unspecified_positive_stock_receipt_uses_oldest_product_prop_fifo():
    now = datetime.now(timezone.utc)
    product = _product(quantity=0)
    merchant = _merchant("Noon", "noon")
    oldest = product.product_props[0]
    oldest.created_at = now - timedelta(days=1)
    newest = ProductProp(
        id=uuid4(), product_id=product.id, price=Decimal("550.00"), quantity=0,
        color_name="White", color_hex="#FFFFFF", currency="EGP",
        created_at=now, updated_at=now,
    )
    newest.merchant_stocks = []
    product.product_props.append(newest)

    session = FakeSession([merchant, oldest, None], props=product.product_props)
    result = await apply_merchant_stock_delta(
        session, product, merchant_identifier=merchant.id, quantity_delta=4,
        actor_user_id=None,
    )

    balance = next(item for item in session.added if isinstance(item, ProductMerchantStock))
    movement = next(item for item in session.added if isinstance(item, StockMovement))
    assert balance.product_prop_id == oldest.id
    assert movement.product_prop_id == oldest.id
    assert result["product_prop_id"] == str(oldest.id)
    assert oldest.quantity == 4
    assert newest.quantity == 0
    assert _total(product) == 4


def test_stock_receive_schema_supports_fifo_selected_and_new_batch_modes():
    merchant_id = uuid4()
    prop_id = uuid4()
    fifo = ProductStockReceive(merchant_id=merchant_id, quantity=3)
    selected = ProductStockReceive(merchant_id=merchant_id, quantity=2, product_prop_id=prop_id)
    new_batch = ProductStockReceive(
        merchant_id=merchant_id, quantity=4, price="550.00",
        color_name="White", color_hex="#FFFFFF", currency="EGP",
    )
    assert fifo.product_prop_id is None and fifo.price is None
    assert selected.product_prop_id == prop_id
    assert new_batch.price == Decimal("550.00")
    assert new_batch.color_name == "White"
    assert new_batch.currency == "EGP"


@pytest.mark.asyncio
async def test_find_matching_product_prop_uses_exact_price_color_currency_and_fifo_order():
    from app.services.inventory import find_matching_product_prop

    product = _product(quantity=8)
    prop = product.product_props[0]
    session = FakeSession([prop])

    matched = await find_matching_product_prop(
        session,
        product.id,
        price="350.00",
        color_name="Matte Black",
        color_hex="#171717",
        currency="EGP",
        for_update=True,
    )

    assert matched is prop
    sql = str(session.statements[0]).lower()
    assert "product_props.price =" in sql
    assert "upper(product_props.color_hex)" in sql
    assert "lower(trim(product_props.color_name))" in sql
    assert "product_props.currency =" in sql
    assert "product_props.created_at asc" in sql
    assert session.statements[0]._for_update_arg is not None


@pytest.mark.asyncio
async def test_find_matching_product_prop_rejects_empty_selector():
    from app.services.inventory import find_matching_product_prop

    product = _product()
    with pytest.raises(ValueError, match="Provide a price, color"):
        await find_matching_product_prop(FakeSession(), product.id)


def test_deterministic_currency_parser_supports_multiple_batch_currencies():
    from app.services.product_command_rules import parse_explicit_product_command

    assert parse_explicit_product_command(
        "restock product quantity by 2 price 100 SAR", default_currency="EGP"
    )["currency"] == "SAR"
    assert parse_explicit_product_command(
        "restock product quantity by 2 price 100 GBP", default_currency="EGP"
    )["currency"] == "GBP"


def test_chat_update_confirmation_reports_selected_batch_and_merchant():
    from app.services.product_command_rules import format_catalog_update_message

    message = format_catalog_update_message({
        "catalog_update": {
            "status": "updated",
            "quantity_after": 14,
            "stock_movements": [{
                "quantity_delta": 5,
                "merchant_name": "Noon",
                "merchant_quantity_after": 9,
                "batch_quantity": 11,
                "price": "550.00",
                "currency": "EGP",
                "color_name": "White",
            }],
        },
        "products": [{"name": "Samsung TV"}],
    })

    assert "Noon" in message
    assert "550.00 EGP" in message
    assert "White" in message
    assert "إجمالي مخزون المنتج عبر جميع الدفعات: 14 وحدة" in message


def test_restock_request_with_batch_attributes_but_no_quantity_requires_clarification():
    from app.services.product_command_rules import parse_explicit_product_command

    parsed = parse_explicit_product_command(
        "restock Samsung TV at Noon with price 550 EGP and color white",
        default_currency="EGP",
    )
    assert parsed is not None
    assert parsed["needs_clarification"] is True
    assert parsed["quantity"] is None
    assert parsed["quantity_delta"] is None
    assert "عدد الوحدات" in parsed["clarification_message"]


def test_inventory_value_totals_sum_within_currency_and_never_convert_across_currencies():
    rows = [
        ("EGP", Decimal("2550.00")),
        ("EGP", Decimal("2200.00")),
        ("USD", Decimal("666.00")),
    ]
    assert serialize_inventory_value_totals(rows) == [
        {"currency": "EGP", "amount": "4750.00"},
        {"currency": "USD", "amount": "666.00"},
    ]


def test_inventory_value_totals_normalize_currency_and_preserve_two_decimal_places():
    assert serialize_inventory_value_totals([
        ("egp", Decimal("5416")),
        ("EGP", Decimal("0.1")),
    ]) == [{"currency": "EGP", "amount": "5416.10"}]


@pytest.mark.asyncio
async def test_allocate_unassigned_stock_requires_merchant_and_does_not_double_count():
    from app.services.inventory import allocate_unassigned_stock

    product = _product(quantity=3)
    prop = product.product_props[0]
    merchant = _merchant("Amazon Egypt", "amazon-egypt")
    # resolve merchant -> FIFO ProductProp rows -> allocated quantity ->
    # existing merchant balance. The batch already owns three unassigned units.
    session = FakeSession([merchant, 0, None], [[prop]], props=product.product_props)

    result = await allocate_unassigned_stock(
        session, product, merchant_identifier=merchant.id, quantity=2,
        actor_user_id=None, note="Allocate later to Amazon",
    )

    balance = next(item for item in session.added if isinstance(item, ProductMerchantStock))
    movement = next(item for item in session.added if isinstance(item, StockMovement))
    assert balance.quantity == 2
    assert balance.merchant_id == merchant.id
    assert movement.movement_type == "stock_allocation"
    assert movement.quantity_delta == 2
    assert prop.quantity == 3
    assert _total(product) == 3
    assert result["items"][0]["unassigned_quantity_after"] == 1


@pytest.mark.asyncio
async def test_allocate_unassigned_stock_rejects_over_allocation_without_mutating():
    from app.services.inventory import allocate_unassigned_stock

    product = _product(quantity=3)
    prop = product.product_props[0]
    merchant = _merchant()
    session = FakeSession([merchant, 0], [[prop]], props=product.product_props)

    with pytest.raises(ValueError, match=r"Only 3 unassigned unit\(s\) are available"):
        await allocate_unassigned_stock(
            session, product, merchant_identifier=merchant.id, quantity=4,
            actor_user_id=None,
        )

    assert prop.quantity == 3
    assert _total(product) == 3
    assert session.added == []
