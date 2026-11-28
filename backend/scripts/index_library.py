"""Index product images from a CSV manifest.

CSV columns: sku,name,description,image_path,barcode,barcode_format,price,quantity
Each CSV row is one image. Rows sharing an SKU become one product.
Paths are relative to DATA_DIR (e.g. imports/chair/front.jpg).
"""
import argparse
import asyncio
import csv
from decimal import Decimal
from collections import defaultdict
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.db.session import AsyncSessionLocal, engine
from app.models import Product, ProductBarcode, ProductImage
from app.services.barcodes import new_internal_barcode, write_code128_svg
from app.services.vector_search import ensure_collection, index_images


async def run(csv_path: Path, skip_existing: bool = False):
    await asyncio.to_thread(ensure_collection)

    grouped = defaultdict(list)
    with csv_path.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            key = (row.get("sku") or row.get("name") or row.get("image_path") or "").strip()
            if key:
                grouped[key].append(row)

    pending_index_items = []
    async with AsyncSessionLocal() as db:
        for sku, rows in grouped.items():
            first = rows[0]
            product = None
            if first.get("sku"):
                product = await db.scalar(
                    select(Product)
                    .where(Product.sku == first["sku"].strip())
                    .options(selectinload(Product.images), selectinload(Product.barcodes))
                )
            # A SKU may have several image rows. Accept a value repeated on any
            # row, but reject conflicting non-empty values instead of silently
            # choosing whichever image happens to appear first in the CSV.
            supplied_prices = {
                (row.get("price") or "").strip() for row in rows
                if (row.get("price") or "").strip()
            }
            supplied_quantities = {
                (row.get("quantity") or "").strip() for row in rows
                if (row.get("quantity") or "").strip()
            }
            if len(supplied_prices) > 1 or len(supplied_quantities) > 1:
                raise ValueError(f"Conflicting price/quantity values found for product {sku!r}.")

            if product is None:
                raw_price = next(iter(supplied_prices), "")
                raw_quantity = next(iter(supplied_quantities), "")
                if not raw_price or not raw_quantity:
                    raise ValueError(
                        f"New product {sku!r} must include explicit price and quantity columns; "
                        "use 0 only when zero is the intended value."
                    )
                parsed_price = Decimal(raw_price).quantize(Decimal("0.01"))
                parsed_quantity = int(raw_quantity)
                if not parsed_price.is_finite() or not Decimal("0") <= parsed_price <= Decimal("9999999999.99"):
                    raise ValueError(f"Price for product {sku!r} must fit NUMERIC(12,2) and be non-negative.")
                if not 0 <= parsed_quantity <= 2_147_483_647:
                    raise ValueError(f"Quantity for product {sku!r} must be between 0 and 2,147,483,647.")
                product = Product(
                    sku=(first.get("sku") or "").strip() or None,
                    name=(first.get("name") or sku).strip()[:255],
                    description=(first.get("description") or "").strip() or None,
                    price=parsed_price,
                    quantity=parsed_quantity,
                    status="active",
                )
                db.add(product)
                await db.flush()
                external_value = (first.get("barcode") or "").strip()
                barcode_value = external_value or new_internal_barcode()
                collision = await db.scalar(select(ProductBarcode.id).where(ProductBarcode.value == barcode_value))
                if collision:
                    raise RuntimeError(f"Barcode already belongs to another product: {barcode_value}")
                barcode_path = None if external_value else write_code128_svg(barcode_value, str(product.id))
                db.add(ProductBarcode(
                    product_id=product.id,
                    value=barcode_value,
                    symbology=(first.get("barcode_format") or "EXTERNAL") if external_value else "CODE_128",
                    source="external" if external_value else "internal",
                    is_primary=True,
                    file_path=str(barcode_path) if barcode_path else None,
                ))
                await db.flush()
            else:
                if supplied_prices:
                    updated_price = Decimal(next(iter(supplied_prices))).quantize(Decimal("0.01"))
                    if not updated_price.is_finite() or not Decimal("0") <= updated_price <= Decimal("9999999999.99"):
                        raise ValueError(f"Price for product {sku!r} must fit NUMERIC(12,2) and be non-negative.")
                    product.price = updated_price
                if supplied_quantities:
                    updated_quantity = int(next(iter(supplied_quantities)))
                    if not 0 <= updated_quantity <= 2_147_483_647:
                        raise ValueError(f"Quantity for product {sku!r} must be between 0 and 2,147,483,647.")
                    product.quantity = updated_quantity

            existing_by_path = {image.image_path: image for image in product.images}
            for row in rows:
                source_path = (settings.data_dir / (row.get("image_path") or "")).resolve()
                if not source_path.is_file():
                    print(f"SKIP missing image: {source_path}")
                    continue
                product_dir = settings.media_dir / "products" / str(product.id)
                product_dir.mkdir(parents=True, exist_ok=True)
                destination = product_dir / source_path.name
                if not destination.exists():
                    import shutil
                    shutil.copy2(source_path, destination)
                existing_record = existing_by_path.get(str(destination))
                if existing_record is not None:
                    # Default behavior deliberately re-indexes existing rows so a new
                    # DINO model/collection can be populated without recreating products.
                    if not skip_existing:
                        pending_index_items.append({
                            "image_id": str(existing_record.id),
                            "product_id": str(product.id),
                            "image_path": str(destination),
                            "image_type": existing_record.image_type or "original",
                        })
                    continue
                record = ProductImage(product_id=product.id, image_path=str(destination), image_type="original")
                db.add(record)
                await db.flush()
                pending_index_items.append({
                    "image_id": str(record.id),
                    "product_id": str(product.id),
                    "image_path": str(destination),
                    "image_type": "original",
                })
                existing_by_path[str(destination)] = record
            await db.commit()
            print(f"Prepared product {product.name}")

    if pending_index_items:
        await asyncio.to_thread(index_images, pending_index_items)
        print(f"Indexed {len(pending_index_items)} product image(s) into DINOv2/Qdrant")

    await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path, help="CSV product-image manifest")
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip image rows already in PostgreSQL (use for incremental imports, not a full re-index).",
    )
    args = parser.parse_args()
    asyncio.run(run(args.manifest, skip_existing=args.skip_existing))
