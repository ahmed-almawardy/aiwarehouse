"""HTTP endpoints for batch withdrawals; the dashboard calls the same functions over the realtime RPC."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy import select

from app.api.dependencies import require_admin_or_dev, require_roles
from app.db.session import get_db
from app.models.entities import Product, ProductMerchantStock, ProductProp, User
from app.schemas.auth import BatchWithdrawRequest
from app.services.catalog import serialize_product, set_audit_actor
from app.services.withdrawals import list_withdrawals, withdraw_batch

router = APIRouter(tags=["Withdrawals"])


async def _serialized_product(db: AsyncSession, product_id: UUID) -> dict | None:
    product = await db.scalar(select(Product).where(Product.id == product_id).options(
        selectinload(Product.images), selectinload(Product.barcodes), selectinload(Product.merchant_from),
        selectinload(Product.product_props).selectinload(ProductProp.merchant_stocks).selectinload(ProductMerchantStock.merchant),
    ).execution_options(populate_existing=True))
    return serialize_product(product) if product else None


@router.post("/api/v1/products/{product_id}/props/{prop_id}/withdraw", status_code=201)
async def withdraw_product_batch(
    product_id: UUID,
    prop_id: UUID,
    payload: BatchWithdrawRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_or_dev),
):
    """Send a batch to a merchant: deducts the batch and product quantity and records both ledgers."""
    await set_audit_actor(db, str(user.id))
    try:
        withdrawal = await withdraw_batch(
            db, product_id, prop_id, merchant_id=payload.merchant_id, quantity=payload.quantity,
            note=payload.note, actor_user_id=str(user.id),
        )
        await db.commit()
    except LookupError as exc:
        await db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"withdrawal": withdrawal, "product": await _serialized_product(db, product_id)}


@router.get("/api/v1/admin/withdrawals")
async def admin_list_withdrawals(
    search: str | None = Query(default=None, max_length=160),
    merchant_id: UUID | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_roles("admin", "dev", "moderator")),
):
    return await list_withdrawals(db, search=search, merchant_id=merchant_id, limit=limit, offset=offset)
