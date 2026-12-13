"""Contract checks for Admin/Dev product creation with multiple batch rows."""
from pathlib import Path

BACKEND = Path(__file__).parents[1]


def test_dashboard_product_create_endpoint_accepts_batch_rows_and_inherits_main_price():
    source = (BACKEND / "app" / "api" / "products.py").read_text(encoding="utf-8")
    assert 'if payload.batches is not None and user.role not in {"admin", "dev"}' in source
    assert "batches = payload.batches or [None]" in source
    assert "for index, batch in enumerate(batches, start=1)" in source
    assert "price=batch.price if batch and batch.price is not None else payload.price" in source
    assert "description_en=batch.description_en if batch else None" in source
    assert '"created_batch_ids": [str(prop.id) for prop in created_props]' in source


def test_batch_photo_upload_endpoint_is_admin_dev_only_and_attaches_to_the_selected_batch():
    source = (BACKEND / "app" / "api" / "products.py").read_text(encoding="utf-8")
    route = source.split('async def add_product_prop_image(', 1)[1].split('\n\n@router.', 1)[0]
    assert 'user: User = Depends(require_admin_or_dev)' in route
    assert 'item.id == prop_id' in route
    assert 'add_media(db, product.id, prop, kind="photo"' in route  # appends a photo; the first one becomes the cover
    assert '"product_prop_id": str(prop.id)' in route


def test_batch_description_and_photo_path_are_included_in_serialized_product_details():
    source = (BACKEND / "app" / "services" / "catalog.py").read_text(encoding="utf-8")
    assert '"description_en": prop.description_en' in source
    assert '"photo_url": media_url(prop.photo_path)' in source
    assert '"merchant_skus": serialize_merchant_skus(sku_rows)' in source


def test_dashboard_websocket_create_command_passes_batch_list_to_the_same_guarded_create_service():
    source = (BACKEND / "app" / "api" / "admin.py").read_text(encoding="utf-8")
    route = source.split('elif command_type == "products.create":', 1)[1].split(
        'elif command_type == "products.update":', 1
    )[0]
    assert "require_product_editor_ws()" in route
    assert "ProductCreate.model_validate" in route
    assert "products_api.create_product(model, db=db, user=actor)" in route

    product_route = (BACKEND / "app" / "api" / "products.py").read_text(encoding="utf-8")
    assert 'if payload.batches is not None and user.role not in {"admin", "dev"}' in product_route
