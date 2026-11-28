from decimal import Decimal

import pytest
from sqlalchemy import Integer, Numeric

from app.models.entities import ChatMessage, Product, User


def test_product_has_price_and_quantity_columns():
    price = Product.__table__.c.price
    quantity = Product.__table__.c.quantity

    assert isinstance(price.type, Numeric)
    assert price.type.precision == 12
    assert price.type.scale == 2
    assert price.nullable is False

    assert isinstance(quantity.type, Integer)
    assert quantity.nullable is False
    updated_at = Product.__table__.c.updated_at
    assert updated_at.nullable is False
    assert updated_at.default is not None


def test_product_price_and_quantity_have_no_implicit_defaults():
    assert Product.__table__.c.price.default is None
    assert Product.__table__.c.quantity.default is None


def test_product_create_requires_price_and_quantity():
    from pydantic import ValidationError
    from app.schemas.auth import ProductCreate

    with pytest.raises(ValidationError):
        ProductCreate(name="Desk")
    with pytest.raises(ValidationError):
        ProductCreate(name="Desk", price="0.00")
    with pytest.raises(ValidationError):
        ProductCreate(name="Desk", quantity=0)

    explicit_zero_is_valid = ProductCreate(name="Desk", price="0.00", quantity=0, color_name="Gray", color_hex="#808080")
    assert explicit_zero_is_valid.price == Decimal("0.00")
    assert explicit_zero_is_valid.quantity == 0
    assert explicit_zero_is_valid.color_name == "Gray"
    assert explicit_zero_is_valid.color_hex == "#808080"


def test_user_role_is_database_constrained():
    assert User.__table__.c.role.nullable is False
    constraint_sql = {
        str(constraint.sqltext)
        for constraint in User.__table__.constraints
        if getattr(constraint, "sqltext", None) is not None
    }
    assert any(
        "admin" in value and "dev" in value and "moderator" in value and "normal" in value
        for value in constraint_sql
    )


def test_chat_messages_persist_request_mode_and_barcode_for_regeneration():
    assert ChatMessage.__table__.c.mode.nullable is True
    assert ChatMessage.__table__.c.barcode.nullable is True
    assert ChatMessage.__table__.c.mode.type.length == 16
    assert ChatMessage.__table__.c.barcode.type.length == 160


def test_starlette_admin_creation_saves_unassigned_quantity_without_merchant():
    from pathlib import Path

    source = Path(__file__).parents[1] / "app" / "admin_panel.py"
    code = source.read_text(encoding="utf-8")
    assert 'exclude_fields_from_edit = ["id", "quantity", "price", "color_name", "color_hex", "created_at", "updated_at"]' in code
    assert 'if int(obj.quantity) > 0 and _request_role(request) not in {"admin", "dev"}:' in code
    assert 'quantity=int(obj.quantity)' in code
    assert 'merchant is selected later when stocking' in code
    assert 'for field_name in ("quantity", "price", "color_name", "color_hex"):' in code  # forged batch/stock edits are discarded
