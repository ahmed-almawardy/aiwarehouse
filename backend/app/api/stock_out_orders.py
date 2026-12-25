"""Reports & tools of the catalogue (التقارير والأدوات), for the variants selected on Product inventory:
stock-out orders ("Prepare to stock-out": plan, export PDF / Excel, stock out; of one product or several) and barcode labels.
The per-product addresses (``/products/{id}/stock-out-order…``) stay for older clients."""
from datetime import datetime, timezone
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
from app.services.barcode_labels import MAX_LABELS, label_rows, labels_pdf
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


class LabelsRequest(BaseModel):
    product_prop_ids: list[UUID] = Field(min_length=1, max_length=MAX_LABELS)


def _download(content: bytes, media_type: str, filename: str, fallback: str) -> Response:
    return Response(content, media_type=media_type, headers={
        "Content-Disposition": f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename)}"})


async def _plan(db: AsyncSession, product_id: UUID | None, payload: OrderRequest, *, for_file: bool = False) -> dict:
    try:
        return await plan_order(db, product_id, _items(payload), payload.merchant_id, for_file=for_file)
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
    return await _export(db, product_id, payload, format, lang)


async def _export(db: AsyncSession, product_id: UUID | None, payload: OrderRequest, format: str, lang: str) -> Response:
    """The file is named after the product, or "Stock-out order 2026-12-19" when the variants come from several."""
    plan = await _plan(db, product_id, payload, for_file=True)  # each variant's photo, shrunk, and its barcode in the file
    await db.commit()  # a variant that never had a barcode was given one
    media_type, render = FILES[format]
    name = ((plan["product_name_ar"] if lang == "ar" and plan["product_name_ar"] else plan["product_name"]) or "").strip()
    if not name:
        name = f"{'تحرير الطلبية' if lang == 'ar' else 'Stock-out order'} {datetime.now(timezone.utc):%Y-%m-%d}"
    return _download(render(plan, lang), media_type, f"{name}.{format}", f"order.{format}")


@router.post("/api/v1/products/{product_id}/stock-out-order", status_code=201)
async def create_stock_out_order(product_id: UUID, payload: OrderRequest, db: AsyncSession = Depends(get_db),
                                 user: User = Depends(require_admin_or_dev)):
    """Stock out every variant of the order to one merchant, in one transaction."""
    result = await _stock_out(db, product_id, payload, user)
    return {**result, "product": await _serialized_product(db, product_id)}


async def _stock_out(db: AsyncSession, product_id: UUID | None, payload: OrderRequest, user: User) -> dict:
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
    return result


# ------------------------------------------------- the selected variants (of one product or several): Reports & tools
@router.post("/api/v1/stock-out-orders/plan")
async def plan_selected_stock_out_order(payload: OrderRequest, db: AsyncSession = Depends(get_db),
                                        _user: User = Depends(require_admin_or_dev)):
    """Each selected variant's quantity, stock row by stock row (oldest first), with its price (shown in the dialog)."""
    return await _plan(db, None, payload)


@router.post("/api/v1/stock-out-orders/export")
async def export_selected_stock_out_order(payload: OrderRequest, format: Literal["pdf", "xlsx"] = Query(default="pdf"),
                                          lang: Literal["en", "ar"] = Query(default="en"), db: AsyncSession = Depends(get_db),
                                          _user: User = Depends(require_admin_or_dev)):
    """The order of the selected variants as a PDF or an Excel file, without prices."""
    return await _export(db, None, payload, format, lang)


@router.post("/api/v1/stock-out-orders", status_code=201)
async def create_selected_stock_out_order(payload: OrderRequest, db: AsyncSession = Depends(get_db),
                                          user: User = Depends(require_admin_or_dev)):
    """Stock out the selected variants (of any products) to one merchant, in one transaction; every product changed."""
    result = await _stock_out(db, None, payload, user)
    product_ids = list(dict.fromkeys(line["product_id"] for line in result["plan"]["lines"]))
    return {**result, "products": [await _serialized_product(db, UUID(product_id)) for product_id in product_ids]}


@router.post("/api/v1/barcode-labels")
async def download_barcode_labels(payload: LabelsRequest, lang: Literal["en", "ar"] = Query(default="en"),
                                  db: AsyncSession = Depends(get_db), _user: User = Depends(require_admin_or_dev)):
    """A printable PDF: one strip per selected variant, its barcode on the left and its main photo on the right."""
    try:
        rows = await label_rows(db, payload.product_prop_ids)
        await db.commit()  # a variant that had no barcode yet keeps the one it was just given
    except LookupError as exc:
        await db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    name = f"{'باركود' if lang == 'ar' else 'Barcodes'} {datetime.now(timezone.utc):%Y-%m-%d}.pdf"
    return _download(labels_pdf(rows, lang), "application/pdf", name, "barcodes.pdf")
