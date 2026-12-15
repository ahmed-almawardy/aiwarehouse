"""Stock-out orders ("Prepare to stock-out"): plan, export (PDF / Excel) and stock out several variants of one product."""
from typing import Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_admin_or_dev
from app.api.withdrawals import _serialized_product
from app.db.session import get_db
from app.models.entities import User
from app.services.catalog import set_audit_actor
from app.services.stock_out_orders import MAX_LINES, order_pdf, order_xlsx, plan_order, stock_out_order

router = APIRouter(tags=["Stock-out orders"])
FILES = {"pdf": ("application/pdf", order_pdf), "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", order_xlsx)}


class OrderItem(BaseModel):
    product_prop_id: UUID
    quantity: int = Field(gt=0, le=2_147_483_647)


class OrderRequest(BaseModel):
    items: list[OrderItem] = Field(min_length=1, max_length=MAX_LINES)
    merchant_id: UUID | None = None
    note: str | None = Field(default=None, max_length=1000)


def _items(payload: OrderRequest) -> list[dict]:
    return [{"product_prop_id": item.product_prop_id, "quantity": item.quantity} for item in payload.items]


async def _plan(db: AsyncSession, product_id: UUID, payload: OrderRequest, *, with_photos: bool = False) -> dict:
    try:
        return await plan_order(db, product_id, _items(payload), payload.merchant_id, with_photos=with_photos)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/api/v1/products/{product_id}/stock-out-order/plan")
async def plan_stock_out_order(product_id: UUID, payload: OrderRequest, db: AsyncSession = Depends(get_db),
                               _user: User = Depends(require_admin_or_dev)):
    """Each variant's quantity, stock row by stock row (oldest first), with its price."""
    return await _plan(db, product_id, payload)


@router.post("/api/v1/products/{product_id}/stock-out-order/export")
async def export_stock_out_order(product_id: UUID, payload: OrderRequest, format: Literal["pdf", "xlsx"] = Query(default="pdf"),
                                 lang: Literal["en", "ar"] = Query(default="en"), db: AsyncSession = Depends(get_db),
                                 _user: User = Depends(require_admin_or_dev)):
    """The order as a PDF or an Excel file named after the product."""
    plan = await _plan(db, product_id, payload, with_photos=True)  # each variant's photo, shrunk, in the file
    media_type, render = FILES[format]
    name = ((plan["product_name_ar"] if lang == "ar" and plan["product_name_ar"] else plan["product_name"]) or "order").strip()
    filename = f"{name}.{format}"
    return Response(render(plan, lang), media_type=media_type, headers={
        "Content-Disposition": f"attachment; filename=\"order.{format}\"; filename*=UTF-8''{quote(filename)}"})


@router.post("/api/v1/products/{product_id}/stock-out-order", status_code=201)
async def create_stock_out_order(product_id: UUID, payload: OrderRequest, db: AsyncSession = Depends(get_db),
                                 user: User = Depends(require_admin_or_dev)):
    """Stock out every variant of the order to one merchant, in one transaction."""
    await set_audit_actor(db, str(user.id))
    try:
        result = await stock_out_order(db, product_id, merchant_id=payload.merchant_id, items=_items(payload),
                                       note=payload.note, actor_user_id=str(user.id))
        await db.commit()
    except LookupError as exc:
        await db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {**result, "product": await _serialized_product(db, product_id)}
