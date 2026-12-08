from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

# The catalog service imports the Qdrant/DINO provider facade. These tests are
# exercised in CI where backend requirements are installed; on a minimal local
# runner, skip rather than failing collection due to an absent optional stack.
pytest.importorskip("qdrant_client")
pytest.importorskip("transformers")

from app.core.config import settings
from app.models.entities import Product, ProductProp, ProductImage
from app.services.catalog import create_draft_product, serialize_product
from app.services.product_descriptions import format_bilingual_description


def test_product_serializer_uses_original_photo_as_canonical_image(tmp_path, monkeypatch):
    media_root = tmp_path / "media"
    original_path = media_root / "products" / "p1" / "original.jpg"
    generated_path = media_root / "generated" / "generated.png"
    original_path.parent.mkdir(parents=True)
    generated_path.parent.mkdir(parents=True)
    original_path.write_bytes(b"original")
    generated_path.write_bytes(b"generated")
    monkeypatch.setattr(settings, "data_dir", tmp_path)

    product = Product(
        id=uuid4(), name="Test item", sku="T-1",
        description=format_bilingual_description(
            "كرسي مكتب مبطن بظهر قابل للتعديل.",
            "An upholstered office chair with an adjustable backrest.",
        ),
        price=Decimal("12.50"), quantity=4, status="in_stock",
        created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
    )
    # Deliberately put generated first to prove serialization does not rely on
    # ORM relationship ordering.
    product.images = [
        ProductImage(id=uuid4(), image_path=str(generated_path), image_type="generated", variant="studio"),
        ProductImage(id=uuid4(), image_path=str(original_path), image_type="original", variant="original"),
    ]
    product.barcodes = []

    result = serialize_product(product)

    assert result["image"] == "/media/products/p1/original.jpg"
    assert result["original_image"]["image_type"] == "original"
    assert result["images"][0]["image_type"] == "original"
    assert result["stock_status"] == "in_stock"
    assert result["created_at"] and result["updated_at"]
    assert result["description_ar"] == "كرسي مكتب مبطن بظهر قابل للتعديل."
    assert result["description_en"] == "An upholstered office chair with an adjustable backrest."


@pytest.mark.asyncio
async def test_ai_draft_creation_refuses_missing_price_or_quantity():
    source_image = Path("/not-needed.jpg")
    with pytest.raises(ValueError, match="Both product price and quantity"):
        await create_draft_product(
            object(), name="New product", description="Generated description",
            source_image=source_image, generated=[{"variant": "studio", "path": "/not-needed.png"}],
            actor_role="admin", price=None, quantity=3,
        )

    with pytest.raises(ValueError, match="Both product price and quantity"):
        await create_draft_product(
            object(), name="New product", description="Generated description",
            source_image=source_image, generated=[{"variant": "studio", "path": "/not-needed.png"}],
            actor_role="admin", price=Decimal("20.00"), quantity=None,
        )


@pytest.mark.asyncio
async def test_ai_draft_creation_rejects_monolingual_description_before_writing():
    with pytest.raises(ValueError, match="AI-generated product descriptions must contain Arabic first and English second"):
        await create_draft_product(
            object(), name="New product", description="A product description in English only.",
            source_image=Path("/not-needed.jpg"), generated=[],
            actor_role="admin", price=Decimal("20.00"), quantity=3,
        )


def test_product_without_original_photo_does_not_promote_generated_variant(tmp_path, monkeypatch):
    media_root = tmp_path / "media"
    generated_path = media_root / "generated" / "only-generated.png"
    generated_path.parent.mkdir(parents=True)
    generated_path.write_bytes(b"generated")
    monkeypatch.setattr(settings, "data_dir", tmp_path)

    product = Product(
        id=uuid4(), name="Generated-only item", sku="T-2", description="No source photo",
        price=Decimal("2.00"), quantity=1, status="in_stock",
        created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
    )
    product.images = [
        ProductImage(id=uuid4(), image_path=str(generated_path), image_type="generated", variant="studio"),
    ]
    product.barcodes = []

    result = serialize_product(product)

    assert result["original_image"] is None
    assert result["image"] is None
    assert result["images"][0]["image_type"] == "generated"


def test_product_serializer_preserves_multiple_commercial_batches_under_one_product():
    now = datetime.now(timezone.utc)
    product = Product(
        id=uuid4(), name="Samsung TV", sku="TV-SAM-01", description="Bilingual description",
        price=Decimal("666.00"), quantity=8, status="in_stock",
        created_at=now, updated_at=now,
    )
    product.images = []
    product.barcodes = []
    first = ProductProp(
        id=uuid4(), product_id=product.id, price=Decimal("850.00"), quantity=3,
        color_name="White", color_hex="#FFFFFF", currency="EGP",
        created_at=now - timedelta(days=2), updated_at=now,
    )
    second = ProductProp(
        id=uuid4(), product_id=product.id, price=Decimal("550.00"), quantity=4,
        color_name="White", color_hex="#FFFFFF", currency="EGP",
        created_at=now - timedelta(days=1), updated_at=now,
    )
    third = ProductProp(
        id=uuid4(), product_id=product.id, price=Decimal("666.00"), quantity=1,
        color_name="Black", color_hex="#000000", currency="USD",
        created_at=now, updated_at=now,
    )
    for batch in (first, second, third):
        batch.merchant_stocks = []
    product.product_props = [third, first, second]  # serializer must sort by FIFO timestamp

    result = serialize_product(product)

    assert len(result["product_props"]) == 3
    assert [batch["price"] for batch in result["product_props"]] == ["850.00", "550.00", "666.00"]
    assert [batch["color_name"] for batch in result["product_props"]] == ["White", "White", "Black"]
    assert [batch["currency"] for batch in result["product_props"]] == ["EGP", "EGP", "USD"]
    assert len({batch["id"] for batch in result["product_props"]}) == 3
    assert [batch["batch_total_value"] for batch in result["product_props"]] == ["2550.00", "2200.00", "666.00"]
    assert result["inventory_value_by_currency"] == [
        {"currency": "EGP", "amount": "4750.00"},
        {"currency": "USD", "amount": "666.00"},
    ]
    # A product total spanning different currencies is intentionally not represented as one scalar.
    assert result["inventory_value"] is None
    assert result["inventory_value_currency"] is None
    assert result["quantity"] == 8


def test_product_serializer_sums_all_batches_when_currency_matches():
    now = datetime.now(timezone.utc)
    product = Product(
        id=uuid4(), name="Samsung TV", sku="TV-SAM-02", description="Bilingual description",
        price=Decimal("666.00"), quantity=8, status="in_stock", created_at=now, updated_at=now,
    )
    product.images = []
    product.barcodes = []
    product.product_props = [
        ProductProp(id=uuid4(), product_id=product.id, price=Decimal("850.00"), quantity=3, color_name="White", color_hex="#FFFFFF", currency="EGP", created_at=now - timedelta(days=2), updated_at=now),
        ProductProp(id=uuid4(), product_id=product.id, price=Decimal("550.00"), quantity=4, color_name="White", color_hex="#FFFFFF", currency="EGP", created_at=now - timedelta(days=1), updated_at=now),
        ProductProp(id=uuid4(), product_id=product.id, price=Decimal("666.00"), quantity=1, color_name="Black", color_hex="#000000", currency="EGP", created_at=now, updated_at=now),
    ]
    for batch in product.product_props:
        batch.merchant_stocks = []

    result = serialize_product(product)

    assert [batch["batch_total_value"] for batch in result["product_props"]] == ["2550.00", "2200.00", "666.00"]
    assert result["inventory_value"] == "5416.00"
    assert result["inventory_value_currency"] == "EGP"
    assert result["inventory_value_by_currency"] == [{"currency": "EGP", "amount": "5416.00"}]
