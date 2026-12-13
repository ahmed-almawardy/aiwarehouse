from decimal import Decimal

import pytest
from sqlalchemy import Integer, Numeric

from app.models.entities import ChatMessage, Product, ProductProp, User


def test_price_and_quantity_live_on_the_variant_not_the_product():
    # Since revision 0f1a5cedf60d a product's price/quantity/colour/SKU are derived from its variants.
    assert not {"price", "quantity", "sku", "color_name", "color_hex"} & set(Product.__table__.c.keys())
    price = ProductProp.__table__.c.price
    quantity = ProductProp.__table__.c.quantity

    assert isinstance(price.type, Numeric)
    assert price.type.precision == 12
    assert price.type.scale == 2
    assert price.nullable is False

    assert isinstance(quantity.type, Integer)
    assert quantity.nullable is False
    updated_at = Product.__table__.c.updated_at
    assert updated_at.nullable is False
    assert updated_at.default is not None


def test_variant_price_has_no_implicit_default():
    assert ProductProp.__table__.c.price.default is None


def test_product_batch_details_are_nullable_text_fields():
    from sqlalchemy import Text
    from app.models.entities import ProductProp

    for column in ("description_ar", "description_en"):  # the single description became two columns
        assert isinstance(ProductProp.__table__.c[column].type, Text)
        assert ProductProp.__table__.c[column].nullable is True
    assert "description" not in ProductProp.__table__.c
    assert isinstance(ProductProp.__table__.c.photo_path.type, Text)
    assert ProductProp.__table__.c.photo_path.nullable is True


def test_product_creation_accepts_multiple_batches_with_optional_price_and_details():
    from app.schemas import ProductCreate

    product = ProductCreate(
        name="Storage Cabinet",
        price="2500.00",
        quantity=12,
        color_name="White",
        color_hex="#FFFFFF",
        batches=[
            {"quantity": 5, "color_name": "White", "color_hex": "#FFFFFF"},
            {
                "quantity": 7,
                "color_name": "Black",
                "color_hex": "#111111",
                "price": "2700.00",
                "description_en": "Matte black finish",
            },
        ],
    )
    assert product.batches is not None
    assert len(product.batches) == 2
    assert product.batches[0].price is None
    assert product.batches[0].quantity == 5
    assert product.batches[1].price == Decimal("2700.00")
    assert product.batches[1].description_en == "Matte black finish"


def test_product_batch_requires_quantity_and_color_and_rejects_empty_list():
    from pydantic import ValidationError
    from app.schemas import ProductBatchCreate, ProductCreate

    with pytest.raises(ValidationError):
        ProductBatchCreate(color_name="Red")
    with pytest.raises(ValidationError):
        ProductBatchCreate(quantity=2)
    with pytest.raises(ValidationError):
        ProductCreate(
            name="Desk", price="100.00", quantity=0,
            color_name="Gray", color_hex="#808080", batches=[],
        )


def test_product_create_requires_price_and_quantity():
    from pydantic import ValidationError
    from app.schemas import ProductCreate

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
