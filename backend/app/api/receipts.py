"""Stock in and Received from merchants (HTTP); the dashboard calls the same functions over the realtime RPC."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_admin_or_dev, require_roles
from app.api.withdrawals import _serialized_product
from app.db.session import get_db
from app.models.entities import User
from app.schemas import StockInRequest
from app.services.catalog import set_audit_actor
from app.services.receipts import list_receipts, receive_variant_stock

router = APIRouter(tags=["Stock in"])


@router.post("/api/v1/products/{product_id}/props/{prop_id}/stock-in", status_code=201)
async def stock_in_variant(
    product_id: UUID,
    prop_id: UUID,
    payload: StockInRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_or_dev),
):
    """Add stock to a variant: its quantity goes up, its colour and price stay; the receipt keeps the unit price."""
    await set_audit_actor(db, str(user.id))
    try:
        receipt = await receive_variant_stock(
            db, product_id, prop_id, merchant_id=payload.merchant_id, quantity=payload.quantity,
            unit_price=payload.unit_price, note=payload.note, actor_user_id=str(user.id),
        )
        await db.commit()
    except LookupError as exc:
        await db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"receipt": receipt, "product": await _serialized_product(db, product_id)}


@router.get("/api/v1/admin/receipts")
async def admin_list_receipts(
    search: str | None = Query(default=None, max_length=160),
    merchant_id: UUID | None = Query(default=None),
    product_id: UUID | None = Query(default=None),
    product_prop_id: UUID | None = Query(default=None),
    open_only: bool = Query(default=False, description="Only stock rows that still hold units"),
    order: str = Query(default="desc", pattern="^(asc|desc)$", description="created_at order: desc = newest first"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(require_roles("admin", "dev", "moderator")),
):
    """Every stock-in (opening stock, stock added, quantity corrections), newest first."""
    return await list_receipts(
        db, search=search, merchant_id=merchant_id, product_id=product_id, product_prop_id=product_prop_id,
        open_only=open_only, limit=limit, offset=offset, oldest_first=order == "asc",
    )
