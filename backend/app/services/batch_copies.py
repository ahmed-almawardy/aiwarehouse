"""Restock: create new batches that copy existing ones, with a new quantity and price.

Each new batch takes everything from its source batch (colour, currency, description,
photos) except quantity and price. All batches are created in one transaction; the caller
commits, and on failure removes the photo copies listed in ``created_files``.
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import select

from app.models.entities import Product, ProductMedia, ProductProp
from app.services.inventory import create_product_prop_batch
from app.services.media import add_media
from app.services.storage import copy_into_product_media


async def copy_batches(
    db,
    product: Product,
    items: list[dict],
    *,
    actor_user_id: str | None,
    created_files: list[Path],
) -> list[ProductProp]:
    sources = {prop.id: prop for prop in product.product_props or []}
    created: list[ProductProp] = []
    for index, item in enumerate(items, start=1):
        source = sources.get(UUID(str(item["source_product_prop_id"])))
        if source is None:
            raise LookupError(f"Row {index}: the selected batch does not belong to this product.")
        prop = await create_product_prop_batch(
            db, product,
            price=item["price"], quantity=item["quantity"],
            color_name=source.color_name, color_hex=source.color_hex,
            currency=source.currency, description_ar=source.description_ar, description_en=source.description_en,
            # The same variant restocked: it keeps what tells it apart (style, size, FN SKU, "Set of").
            set_of=source.set_of, style=source.style, size=source.size, label=source.label, fn_sku=source.fn_sku,
            actor_user_id=actor_user_id, movement_type="batch_created",
            note=f"Restocked from batch {source.id}.",
        )
        photos = (await db.scalars(select(ProductMedia).where(
            ProductMedia.product_prop_id == source.id, ProductMedia.kind == "photo",
        ).order_by(ProductMedia.position, ProductMedia.created_at))).all()
        photo_files = [Path(row.file_path) for row in photos if Path(row.file_path).is_file()]
        if not photo_files and source.photo_path and Path(source.photo_path).is_file():
            photo_files = [Path(source.photo_path)]
        for photo in photo_files:  # the new batch gets its own copy of every photo (the first one is its cover)
            destination = await asyncio.to_thread(
                copy_into_product_media, photo, str(product.id), f"batch-{prop.id}-{uuid4().hex}.jpg",
            )
            created_files.append(destination)
            await add_media(db, product.id, prop, kind="photo", path=destination, actor_user_id=actor_user_id)
        created.append(prop)
    await db.flush()
    return created
