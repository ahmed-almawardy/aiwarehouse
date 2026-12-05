"""Restock endpoint: copy existing batches with a new quantity and price (one transaction)."""
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.dependencies import require_admin_or_dev
from app.api.withdrawals import _serialized_product
from app.db.session import get_db
from app.models.entities import Product, User
from app.schemas.auth import BatchCopyRequest
from app.services.batch_copies import copy_batches
from app.services.catalog import set_audit_actor

router = APIRouter(tags=["Products"])


@router.post("/api/v1/products/{product_id}/props/copy", status_code=201)
async def copy_product_batches(
    product_id: UUID,
    payload: BatchCopyRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_or_dev),
):
    product = await db.scalar(
        select(Product).where(Product.id == product_id).options(selectinload(Product.product_props)).with_for_update()
    )
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    created_files: list[Path] = []
    await set_audit_actor(db, str(user.id))
    try:
        created = await copy_batches(
            db, product, [item.model_dump() for item in payload.items],
            actor_user_id=str(user.id), created_files=created_files,
        )
        created_ids = [str(prop.id) for prop in created]
        await db.commit()
    except (LookupError, ValueError) as exc:
        await db.rollback()
        for path in created_files:
            path.unlink(missing_ok=True)
        raise HTTPException(status_code=404 if isinstance(exc, LookupError) else 422, detail=str(exc)) from exc
    except Exception:
        await db.rollback()
        for path in created_files:
            path.unlink(missing_ok=True)
        raise
    return {"created_batch_ids": created_ids, "product": await _serialized_product(db, product_id)}
