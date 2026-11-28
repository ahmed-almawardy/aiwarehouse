from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from app.services.product_command_rules import (
    format_catalog_update_message,
    parse_explicit_product_command,
)
from app.services.catalog import apply_quantity_delta, update_product_price_quantity
from app.models.entities import Product, ProductProp


@pytest.mark.parametrize(
    ("message", "expected_delta"),
    [
        ("حدّث الكمية لتكون أكثر بـ 500", 500),
        ("حدث الكمية لتكون اكثر ب 500", 500),
        ("Increase quantity by 500", 500),
        ("increase stock by ٥٠٠", 500),
        ("قلل الكمية بمقدار 20", -20),
        ("decrease stock by 20", -20),
    ],
)
def test_relative_stock_update_is_parsed_as_delta(message, expected_delta):
    result = parse_explicit_product_command(message, default_currency="EGP")

    assert result is not None
    assert result["action"] == "update"
    assert result["quantity"] is None
    assert result["quantity_delta"] == expected_delta
    assert result.get("needs_clarification") is not True


@pytest.mark.parametrize(
    ("message", "expected_quantity"),
    [
        ("حدّث الكمية إلى 500", 500),
        ("حدث الكمية لتصبح ٥٠٠", 500),
        ("Set quantity to 500", 500),
        ("change quantity from 150 to 500", 500),
        ("set stock = 500", 500),
    ],
)
def test_exact_stock_target_is_parsed_as_absolute_quantity(message, expected_quantity):
    result = parse_explicit_product_command(message, default_currency="EGP")

    assert result is not None
    assert result["action"] == "update"
    assert result["quantity"] == expected_quantity
    assert result["quantity_delta"] is None


@pytest.mark.parametrize(
    ("message", "expected_delta"),
    [
        ("increase price with 50", Decimal("50.00")),
        ("increase the price by 50", Decimal("50.00")),
        ("raise price by 25.50", Decimal("25.50")),
        ("decrease price by 20", Decimal("-20.00")),
        ("reduce the cost with 10.75", Decimal("-10.75")),
        ("زود السعر بـ 50", Decimal("50.00")),
        ("ارفع سعر المنتج بمقدار 12.50", Decimal("12.50")),
        ("خفض السعر بمقدار 5", Decimal("-5.00")),
    ],
)
def test_relative_price_update_is_parsed_as_signed_money_delta(message, expected_delta):
    result = parse_explicit_product_command(message, default_currency="EGP")

    assert result is not None
    assert result["action"] == "update"
    assert result["price"] is None
    assert result["price_delta"] == expected_delta
    assert result.get("needs_clarification") is not True


def test_exact_price_target_is_not_parsed_as_relative_delta():
    result = parse_explicit_product_command("set price to 500", default_currency="EGP")

    assert result is not None
    assert result["price"] == Decimal("500.00")
    assert result["price_delta"] is None


@pytest.mark.parametrize(
    "message",
    [
        "اجعل الكمية أكثر من 500",
        "update the quantity to be greater than 500",
        "set stock above 500",
    ],
)
def test_comparison_is_not_misinterpreted_as_exact_quantity(message):
    result = parse_explicit_product_command(message, default_currency="EGP")

    assert result is not None
    assert result["action"] == "update"
    assert result["quantity"] is None
    assert result["quantity_delta"] is None
    assert result["needs_clarification"] is True
    assert "القيمة النهائية" in result["clarification_message"]



@pytest.mark.asyncio
async def test_parse_product_command_uses_rules_before_model(monkeypatch):
    import importlib
    import sys
    import types

    factory_stub = types.ModuleType("app.ai.factory")
    factory_stub.get_chat_model = lambda: (_ for _ in ()).throw(AssertionError("LLM should not be called for explicit numeric commands"))
    monkeypatch.setitem(sys.modules, "app.ai.factory", factory_stub)
    sys.modules.pop("app.services.product_command", None)
    parser_module = importlib.import_module("app.services.product_command")

    result = await parser_module.parse_product_command("حدّث الكمية لتكون أكثر بـ 500")

    assert result["action"] == "update"
    assert result["quantity"] is None
    assert result["quantity_delta"] == 500


@pytest.mark.asyncio
async def test_parse_product_command_uses_rules_for_relative_price_before_model(monkeypatch):
    import importlib
    import sys
    import types

    factory_stub = types.ModuleType("app.ai.factory")
    factory_stub.get_chat_model = lambda: (_ for _ in ()).throw(
        AssertionError("LLM should not be called for explicit numeric price changes")
    )
    monkeypatch.setitem(sys.modules, "app.ai.factory", factory_stub)
    sys.modules.pop("app.services.product_command", None)
    parser_module = importlib.import_module("app.services.product_command")

    result = await parser_module.parse_product_command("increase price with 50")

    assert result["action"] == "update"
    assert result["price"] is None
    assert result["price_delta"] == "50.00"
    assert result.get("needs_clarification") is not True


def test_create_product_values_are_still_extracted():
    result = parse_explicit_product_command(
        "أضف هذا المنتج بسعر 133 جنيه وكمية 150", default_currency="EGP"
    )

    assert result is not None
    assert result["action"] == "create"
    assert result["price"] == Decimal("133.00")
    assert result["quantity"] == 150


def test_non_product_question_does_not_become_write_command():
    assert parse_explicit_product_command("كم سعر المنتج؟", default_currency="EGP") is None


def test_relative_stock_delta_validates_bounds():
    assert apply_quantity_delta(150, 500) == 650
    assert apply_quantity_delta(150, -50) == 100
    with pytest.raises(ValueError, match="allowed range"):
        apply_quantity_delta(150, -151)
    with pytest.raises(ValueError, match="allowed range"):
        apply_quantity_delta(2_147_483_647, 1)
    with pytest.raises(ValueError, match="non-zero"):
        apply_quantity_delta(150, 0)


class FakeAsyncSession:
    def __init__(self, product):
        self.product = product
        self.prop = ProductProp(
            id=uuid4(), product_id=product.id, price=product.price, quantity=product.quantity,
            color_name="Black", color_hex="#000000", currency="EGP",
            created_at=product.created_at, updated_at=product.updated_at,
        )
        self.product.product_props = [self.prop]
        self.commits = 0
        self.statements = []
        self.flushes = 0

    async def scalar(self, statement):
        self.statements.append(statement)
        sql = str(statement).lower()
        if "product_props" in sql:
            return self.prop
        return self.product

    async def flush(self):
        self.flushes += 1

    async def commit(self):
        self.commits += 1


@pytest.mark.asyncio
async def test_product_service_requires_merchant_for_stock_change():
    product = Product(
        id=uuid4(), name="Motorcycle", sku="MOTO-001",
        price=Decimal("133.00"), quantity=150, status="active",
        created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
    )
    product.images = []
    product.barcodes = []
    session = FakeAsyncSession(product)

    with pytest.raises(ValueError, match="Select a merchant"):
        await update_product_price_quantity(
            session, str(product.id), actor_role="admin", quantity_delta=500,
        )

    assert product.quantity == 150
    assert session.commits == 0


@pytest.mark.asyncio
async def test_product_service_increases_existing_price_under_row_lock():
    product = Product(
        id=uuid4(), name="Television", sku="TV-001",
        price=Decimal("452.00"), quantity=244, status="active",
        created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
    )
    product.images = []
    product.barcodes = []
    session = FakeAsyncSession(product)

    updated = await update_product_price_quantity(
        session,
        str(product.id),
        actor_role="admin",
        price_delta=Decimal("50.00"),
    )

    assert updated.price == Decimal("502.00")
    assert session.commits == 1
    assert session.statements[0]._for_update_arg is not None


@pytest.mark.asyncio
async def test_screenshot_price_request_updates_452_to_502_and_reports_success():
    command = parse_explicit_product_command(
        "increase price with 50", default_currency="EGP"
    )
    assert command is not None

    product = Product(
        id=uuid4(), name="Television", sku="TV-001",
        price=Decimal("452.00"), quantity=244, status="active",
        created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
    )
    product.images = []
    product.barcodes = []
    session = FakeAsyncSession(product)
    updated = await update_product_price_quantity(
        session,
        str(product.id),
        actor_role="admin",
        price=command["price"],
        price_delta=command["price_delta"],
        quantity=command["quantity"],
        quantity_delta=command["quantity_delta"],
    )

    response_result = {
        "type": "image_match",
        "relation": "score_threshold_match",
        "products": [{
            "name": updated.name,
            "price": format(updated.price, ".2f"),
            "currency": "EGP",
            "quantity": updated.quantity,
        }],
        "catalog_update": {
            "status": "updated",
            "updated_fields": ["price"],
            "price_before": "452.00",
            "price_delta": str(command["price_delta"]),
            "price_after": format(updated.price, ".2f"),
        },
    }
    reply = format_catalog_update_message(response_result)

    assert updated.price == Decimal("502.00")
    assert session.commits == 1
    assert session.statements[0]._for_update_arg is not None
    assert "تم تحديث Television بنجاح" in reply
    assert "502.00 EGP" in reply


@pytest.mark.asyncio
async def test_product_service_rejects_price_decrease_below_zero_without_commit():
    product = Product(
        id=uuid4(), name="Television", price=Decimal("20.00"), quantity=1,
        status="active", created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
    )
    session = FakeAsyncSession(product)

    with pytest.raises(ValueError, match="cannot be negative"):
        await update_product_price_quantity(
            session, str(product.id), actor_role="admin", price_delta=Decimal("-25.00")
        )

    assert product.price == Decimal("20.00")
    assert session.commits == 0


def test_updated_image_match_message_reports_relative_price_change():
    result = {
        "type": "image_match",
        "catalog_update": {
            "status": "updated",
            "updated_fields": ["price"],
            "price_before": "452.00",
            "price_delta": "50.00",
            "price_after": "502.00",
        },
        "products": [{"name": "Television", "price": "502.00", "currency": "EGP"}],
    }

    message = format_catalog_update_message(result)

    assert "تم تحديث Television بنجاح" in message
    assert "زيادة السعر بمقدار 50.00" in message
    assert "502.00 EGP" in message


@pytest.mark.asyncio
async def test_product_service_rejects_stock_change_without_receiving_merchant():
    product = Product(
        id=uuid4(), name="Motorcycle", price=Decimal("133.00"), quantity=150,
        status="active", created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    session = FakeAsyncSession(product)

    with pytest.raises(ValueError, match="Select a merchant"):
        await update_product_price_quantity(
            session, str(product.id), actor_role="admin", quantity_delta=-151,
        )

    assert product.quantity == 150
    assert session.commits == 0


@pytest.mark.asyncio
async def test_product_service_rejects_read_only_role():
    product = Product(
        id=uuid4(), name="Motorcycle", price=Decimal("133.00"), quantity=150,
        status="active", created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    session = FakeAsyncSession(product)

    with pytest.raises(PermissionError):
        await update_product_price_quantity(
            session,
            str(product.id),
            actor_role="normal",
            quantity_delta=500,
        )

    assert session.commits == 0


def test_updated_image_match_message_reports_the_product_mutation():
    result = {
        "type": "image_match",
        "relation": "same_product",
        "catalog_update": {
            "status": "updated",
            "updated_fields": ["quantity"],
            "quantity_before": 150,
            "quantity_after": 650,
            "quantity_delta": 500,
        },
        "products": [{"name": "Motorcycle", "quantity": 650}],
    }

    message = format_catalog_update_message(result)

    assert "تم تحديث Motorcycle بنجاح" in message
    assert "150" not in message
    assert "650" in message
    assert "500" in message


def test_ambiguous_update_message_asks_for_exact_value_without_claiming_success():
    command = parse_explicit_product_command("اجعل الكمية أكثر من 500", default_currency="EGP")
    result = {
        "type": "image_match",
        "catalog_update": {
            "status": "needs_clarification",
            "message": command["clarification_message"],
        },
    }

    message = format_catalog_update_message(result)

    assert "القيمة النهائية" in message
    assert "تم تحديث" not in message


@pytest.mark.asyncio
async def test_screenshot_update_request_is_parsed_but_requires_merchant_before_write():
    command = parse_explicit_product_command(
        "حدّث الكمية لتكون أكثر بـ 500", default_currency="EGP"
    )
    product = Product(
        id=uuid4(), name="New Product", sku="MOTO-NEW",
        price=Decimal("133.00"), quantity=150, status="active",
        created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
    )
    product.images = []
    product.barcodes = []
    session = FakeAsyncSession(product)

    assert command["quantity_delta"] == 500
    with pytest.raises(ValueError, match="Select a merchant"):
        await update_product_price_quantity(
            session, str(product.id), actor_role="admin",
            price=command["price"], quantity=command["quantity"],
            quantity_delta=command["quantity_delta"],
        )
    assert product.quantity == 150
    assert session.commits == 0


@pytest.mark.parametrize(
    "message",
    [
        "Update Samsung TV with price 550, quantity 4 and color white",
        "Update Samsung TV with price 666, quantity 1 and color black",
        "حدث تلفزيون سامسونج بسعر ٥٥٠ وكمية ٤ ولون أبيض",
    ],
)
@pytest.mark.asyncio
async def test_price_quantity_and_color_command_selects_existing_batch_without_llm(message, monkeypatch):
    import importlib
    import sys
    import types

    factory_stub = types.ModuleType("app.ai.factory")
    factory_stub.get_chat_model = lambda: (_ for _ in ()).throw(
        AssertionError("Complete batch fields must be parsed deterministically")
    )
    monkeypatch.setitem(sys.modules, "app.ai.factory", factory_stub)
    sys.modules.pop("app.services.product_command", None)
    parser_module = importlib.import_module("app.services.product_command")

    result = await parser_module.parse_product_command(message)

    assert result["action"] == "update"
    assert result["price"] is not None
    assert result["quantity"] in {1, 4}
    assert result["color_name"]
    assert result["create_new_batch"] is False
    assert result["currency_explicit"] is False


@pytest.mark.asyncio
async def test_explicit_new_batch_phrase_sets_create_new_batch(monkeypatch):
    import importlib
    import sys
    import types

    factory_stub = types.ModuleType("app.ai.factory")
    factory_stub.get_chat_model = lambda: (_ for _ in ()).throw(
        AssertionError("Explicit new-batch command must be parsed deterministically")
    )
    monkeypatch.setitem(sys.modules, "app.ai.factory", factory_stub)
    sys.modules.pop("app.services.product_command", None)
    parser_module = importlib.import_module("app.services.product_command")

    result = await parser_module.parse_product_command(
        "Create a new batch for Samsung TV at price 550 quantity 4 color white at Noon"
    )
    assert result["create_new_batch"] is True


def test_common_product_color_names_resolve_to_stable_hex_values():
    from app.services.product_command_rules import extract_color_and_merchant, resolve_color_hex

    parsed = extract_color_and_merchant("receive product color white at Noon")
    assert parsed["color_name"] == "white"
    assert parsed["merchant_identifier"] == "Noon"
    assert resolve_color_hex("white") == "#FFFFFF"
    assert resolve_color_hex("silver") == "#C0C0C0"
    assert resolve_color_hex("ذهبي") == "#D4AF37"


@pytest.mark.asyncio
async def test_stock_command_with_price_and_color_selects_matching_batch_without_mutating_it(monkeypatch):
    from app.models.entities import Product
    from app.services import catalog, inventory
    from datetime import datetime, timezone
    from decimal import Decimal
    from uuid import uuid4

    now = datetime.now(timezone.utc)
    product = Product(
        id=uuid4(), name="Samsung TV", sku="TV-SAM-1", price=Decimal("850.00"),
        quantity=8, status="active", created_at=now, updated_at=now,
    )
    target_prop_id = uuid4()
    target = type("Batch", (), {
        "id": target_prop_id, "product_id": product.id, "price": Decimal("550.00"),
        "quantity": 4, "color_name": "White", "color_hex": "#FFFFFF", "currency": "EGP",
    })()
    selected = {}

    class Session:
        committed = False
        async def scalar(self, statement): return product
        async def commit(self): self.committed = True

    async def fake_find(db, product_id, **kwargs):
        selected["selectors"] = kwargs
        return target

    async def fake_stock(db, product_arg, **kwargs):
        selected["stock"] = kwargs
        return {"product_prop_id": str(kwargs.get("product_prop_id")), "quantity_after": 7}

    async def fake_set_audit_actor(db, actor): return None
    async def fake_get_product(db, product_id): return product

    monkeypatch.setattr(inventory, "find_matching_product_prop", fake_find)
    monkeypatch.setattr(inventory, "allocate_unassigned_stock", fake_stock)
    monkeypatch.setattr(catalog, "set_audit_actor", fake_set_audit_actor)
    monkeypatch.setattr(catalog, "get_product", fake_get_product)

    session = Session()
    result = await catalog.update_product_price_quantity(
        session, str(product.id), actor_role="admin", quantity_delta=3,
        merchant_id=str(uuid4()), price="550.00", color_name="White", currency="EGP",
    )

    assert result is product
    assert selected["selectors"]["price"] == Decimal("550.00")
    assert selected["selectors"]["color_name"] == "White"
    assert selected["selectors"]["currency"] == "EGP"
    assert selected["stock"]["product_prop_id"] == target_prop_id
    assert target.price == Decimal("550.00")
    assert target.color_name == "White"
    assert session.committed is True


@pytest.mark.asyncio
async def test_stock_command_with_no_batch_attributes_uses_fifo_without_prop_id(monkeypatch):
    from app.models.entities import Product
    from app.services import catalog, inventory
    from datetime import datetime, timezone
    from decimal import Decimal
    from uuid import uuid4

    now = datetime.now(timezone.utc)
    product = Product(
        id=uuid4(), name="Samsung TV", sku="TV-SAM-2", price=Decimal("850.00"),
        quantity=3, status="active", created_at=now, updated_at=now,
    )
    captured = {}

    class Session:
        committed = False
        async def scalar(self, statement): return product
        async def commit(self): self.committed = True

    async def fail_if_matching(*args, **kwargs):
        raise AssertionError("FIFO commands must not run the batch attribute matcher")

    async def fake_stock(db, product_arg, **kwargs):
        captured.update(kwargs)
        return {"product_prop_id": None}

    async def fake_set_audit_actor(db, actor): return None
    async def fake_get_product(db, product_id): return product

    monkeypatch.setattr(inventory, "find_matching_product_prop", fail_if_matching)
    monkeypatch.setattr(inventory, "allocate_unassigned_stock", fake_stock)
    monkeypatch.setattr(catalog, "set_audit_actor", fake_set_audit_actor)
    monkeypatch.setattr(catalog, "get_product", fake_get_product)

    session = Session()
    await catalog.update_product_price_quantity(
        session, str(product.id), actor_role="admin", quantity_delta=5,
        merchant_id=str(uuid4()),
    )

    assert captured["product_prop_id"] is None
    assert session.committed is True


@pytest.mark.asyncio
async def test_stock_command_with_unmatched_price_color_is_rejected_without_commit(monkeypatch):
    from app.models.entities import Product
    from app.services import catalog, inventory
    from datetime import datetime, timezone
    from decimal import Decimal
    from uuid import uuid4

    now = datetime.now(timezone.utc)
    product = Product(
        id=uuid4(), name="Samsung TV", sku="TV-SAM-3", price=Decimal("850.00"),
        quantity=3, status="active", created_at=now, updated_at=now,
    )

    class Session:
        committed = False
        async def scalar(self, statement): return product
        async def commit(self): self.committed = True

    async def no_match(*args, **kwargs): return None
    async def fake_set_audit_actor(db, actor): return None

    monkeypatch.setattr(inventory, "find_matching_product_prop", no_match)
    monkeypatch.setattr(catalog, "set_audit_actor", fake_set_audit_actor)
    session = Session()

    with pytest.raises(ValueError, match="No existing ProductProp matches"):
        await catalog.update_product_price_quantity(
            session, str(product.id), actor_role="admin", quantity_delta=2,
            merchant_id=str(uuid4()), price="550.00", color_name="White",
        )
    assert session.committed is False


@pytest.mark.asyncio
async def test_product_command_marks_currency_as_selector_only_when_user_says_it(monkeypatch):
    import importlib
    import sys
    import types

    factory_stub = types.ModuleType("app.ai.factory")
    factory_stub.get_chat_model = lambda: (_ for _ in ()).throw(
        AssertionError("These explicit stock requests are parsed deterministically")
    )
    monkeypatch.setitem(sys.modules, "app.ai.factory", factory_stub)
    sys.modules.pop("app.services.product_command", None)
    parser_module = importlib.import_module("app.services.product_command")

    without_currency = await parser_module.parse_product_command(
        "Restock Samsung TV quantity by 4 at Noon with price 550 and color white"
    )
    with_currency = await parser_module.parse_product_command(
        "Restock Samsung TV quantity by 4 at Noon with price 550 and color white EGP"
    )

    assert without_currency["currency"] == "EGP"
    assert without_currency["currency_explicit"] is False
    assert with_currency["currency"] == "EGP"
    assert with_currency["currency_explicit"] is True
    assert without_currency["create_new_batch"] is False
    assert with_currency["create_new_batch"] is False


@pytest.mark.asyncio
async def test_non_json_chat_model_reply_is_retried_then_fails_closed(monkeypatch):
    """Ordinary prose from the command model must never crash or mutate."""
    import importlib
    import sys
    import types

    class FakeResponse:
        def __init__(self, content):
            self.content = content

    class FakeModel:
        def __init__(self):
            self.calls = 0

        async def ainvoke(self, messages):
            self.calls += 1
            return FakeResponse("I can help you update that product, but please clarify.")

    fake_model = FakeModel()
    factory_stub = types.ModuleType("app.ai.factory")
    factory_stub.get_chat_model = lambda: fake_model
    monkeypatch.setitem(sys.modules, "app.ai.factory", factory_stub)
    sys.modules.pop("app.services.product_command", None)
    parser_module = importlib.import_module("app.services.product_command")

    result = await parser_module.parse_product_command("add this item to listing")

    assert fake_model.calls == 2
    assert result["action"] == "create"
    assert result["needs_clarification"] is True
    assert "لم يتم إنشاء أي سجل" in result["clarification_message"]
    assert result.get("parse_error") is None


@pytest.mark.asyncio
async def test_price_question_with_non_json_model_reply_is_not_treated_as_mutation(monkeypatch):
    import importlib
    import sys
    import types

    class FakeResponse:
        content = "The current price depends on the selected product batch."

    class FakeModel:
        async def ainvoke(self, messages):
            raise AssertionError("Read-only question must not invoke command parser model")

    factory_stub = types.ModuleType("app.ai.factory")
    factory_stub.get_chat_model = FakeModel
    monkeypatch.setitem(sys.modules, "app.ai.factory", factory_stub)
    sys.modules.pop("app.services.product_command", None)
    parser_module = importlib.import_module("app.services.product_command")

    result = await parser_module.parse_product_command("what is the price of this product?")

    assert result["action"] == "none"
    assert result.get("parse_error") is None
    assert result.get("needs_clarification") is not True


@pytest.mark.asyncio
async def test_non_json_model_reply_for_pending_draft_keeps_existing_safe_retry_behavior(monkeypatch):
    import importlib
    import sys
    import types

    class FakeResponse:
        content = "You need to provide some more information."

    class FakeModel:
        async def ainvoke(self, messages):
            raise AssertionError("Read-only question must not invoke command parser model")

    factory_stub = types.ModuleType("app.ai.factory")
    factory_stub.get_chat_model = FakeModel
    monkeypatch.setitem(sys.modules, "app.ai.factory", factory_stub)
    sys.modules.pop("app.services.product_command", None)
    parser_module = importlib.import_module("app.services.product_command")

    result = parser_module._command_fallback(
        "Create this pending product using only these values: price maybe around 500",
        pending_create=True,
    )

    assert result["action"] == "none"
    assert result["parse_error"] is True


def test_extract_json_handles_plain_fenced_and_prefixed_structured_responses():
    from app.services.product_command import _extract_json

    expected = {"action": "update", "price": "500"}
    assert _extract_json('{"action":"update","price":"500"}') == expected
    assert _extract_json('```json\n{"action":"update","price":"500"}\n```') == expected
    assert _extract_json('Result follows:\n{"action":"update","price":"500"}') == expected
    assert _extract_json(expected) == expected


def test_command_parser_fallback_marks_unparseable_mutation_as_clarification_only():
    from app.services.product_command import _command_fallback

    create_result = _command_fallback("add this item to listing")
    assert create_result["action"] == "create"
    assert create_result["needs_clarification"] is True
    assert create_result.get("price") is None
    assert create_result.get("quantity") is None

    update_result = _command_fallback("update product details")
    assert update_result["action"] == "update"
    assert update_result["needs_clarification"] is True
    assert update_result.get("price") is None
    assert update_result.get("quantity") is None
