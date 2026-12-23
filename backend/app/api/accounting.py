"""Accounting (Admin and Dev): templates, their sheet of rows, uploads, Calc (profit or loss per product), linking a file's
SKUs to the variants they are, purchase prices, and downloads."""
from typing import Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_admin_or_dev
from app.db.session import get_db
from app.models.entities import User
from app.schemas.accounting import (
    MONTH, ColumnIn, ColumnUpdate, PurchasePriceIn, RowsDelete, RowUpdate, SkuLink, TemplateCreate, TemplateUpdate,
)
from app.services import accounting as service
from app.services import accounting_links as links
from app.services.accounting_calc import calculate
from app.services.accounting_files import MAX_FILE_BYTES, calc_workbook, sheet_workbook
from app.services.field_errors import value_error_detail

router = APIRouter(prefix="/api/v1/accounting", tags=["Accounting"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

LABELS = {
    "en": {
        "missing_column": "This column was not in the uploaded file.", "value_required": "A value is required.",
        "invalid_integer": "Not a whole number.", "invalid_decimal": "Not a number.", "invalid_date": "Not a date.",
        "invalid_datetime": "Not a date and time.", "invalid_boolean": "Not yes or no.",
        "summary": "Summary", "by_product": "Profit by product", "by_sku": "By SKU", "unlinked": "SKUs with no product", "excluded": "Rows left out",
        "template": "Template", "merchant": "Merchant", "month": "Month", "all_months": "All months", "cost_source": "Purchase price from",
        "generated_at": "Calculated at", "rows_used": "Rows used", "total": "Total",
        "product": "Product", "category": "Category", "variant": "Variant", "skus": "SKU", "label": "Description", "rows": "Rows",
        "units": "Units sold", "revenue": "Sales", "unit_cost": "Purchase price / unit", "cost": "Total purchase", "fees": "Fees", "net_sales": "Net sales",
        "commission": "Commission", "tax": "Tax", "net_after": "Net after commission and tax", "profit": "Profit / loss",
        "profit_rate": "Profit % of purchase", "margin": "Margin %", "estimated_units": "Units costed at an estimate",
        "charges": "Account charges (no product)", "no_label": "No description", "profit_after_charges": "Profit after account charges",
        "file_total": "\"{name}\" in the file", "file_difference": "Difference from net sales", "transfers": "Transferred to the bank (not counted)",
        "invalid_rows": "Rows with problems", "unmatched_rows": "Rows matching no product", "empty_rows": "Rows with no SKU", "ambiguous_rows": "Rows matching several products",
        "undated_rows": "Rows without a date", "other_rows": "Rows without a quantity, price or cost",
        "row": "Row", "reason": "Reason", "invalid_row": "Breaks a column rule", "unmatched": "Matches no product", "ambiguous": "Matches several products",
        "bad_quantity": "Quantity is not a number", "bad_revenue": "Price, sales or fees are not a number", "missing_cost": "Cost is missing",
        "no_date": "No date: its month is not known", "no_item": "No SKU (the cell to match is empty)",
        "stock_in": "Typed purchase prices, then Stock In", "file": "The file", "profit_name": "Profit",
    },
    "ar": {
        "missing_column": "العمود ده مكانش في الملف المرفوع.", "value_required": "لازم تكتب قيمة.",
        "invalid_integer": "مش رقم صحيح.", "invalid_decimal": "مش رقم.", "invalid_date": "مش تاريخ.",
        "invalid_datetime": "مش تاريخ ووقت.", "invalid_boolean": "مش نعم أو لا.",
        "summary": "الملخص", "by_product": "الربح لكل منتج", "by_sku": "لكل SKU", "unlinked": "أكواد SKU من غير منتج", "excluded": "صفوف متحسبتش",
        "template": "القالب", "merchant": "التاجر", "month": "الشهر", "all_months": "كل الشهور", "cost_source": "سعر الشراء من",
        "generated_at": "وقت الحساب", "rows_used": "الصفوف المحسوبة", "total": "الإجمالي",
        "product": "المنتج", "category": "القسم", "variant": "النوع", "skus": "كود SKU", "label": "الوصف", "rows": "الصفوف",
        "units": "الكمية المباعة", "revenue": "المبيعات", "unit_cost": "سعر شراء الوحدة", "cost": "إجمالي الشراء", "fees": "الرسوم", "net_sales": "صافي المبيعات",
        "commission": "العمولة", "tax": "الضريبة", "net_after": "الصافي بعد العمولة والضريبة", "profit": "الربح / الخسارة",
        "profit_rate": "نسبة الربح من الشراء", "margin": "هامش الربح %", "estimated_units": "وحدات تكلفتها تقديرية",
        "charges": "مصاريف على الحساب (من غير منتج)", "no_label": "من غير وصف", "profit_after_charges": "الربح بعد مصاريف الحساب",
        "file_total": "\"{name}\" في الملف", "file_difference": "الفرق عن صافي المبيعات", "transfers": "اتحوّل للبنك (مش محسوب)",
        "invalid_rows": "صفوف فيها مشاكل", "unmatched_rows": "صفوف مش مطابقة لأي منتج", "empty_rows": "صفوف من غير SKU", "ambiguous_rows": "صفوف مطابقة لأكتر من منتج",
        "undated_rows": "صفوف من غير تاريخ", "other_rows": "صفوف من غير كمية أو سعر أو تكلفة",
        "row": "الصف", "reason": "السبب", "invalid_row": "مخالف لقواعد عمود", "unmatched": "مش مطابق لأي منتج", "ambiguous": "مطابق لأكتر من منتج",
        "bad_quantity": "الكمية مش رقم", "bad_revenue": "السعر أو المبيعات أو الرسوم مش رقم", "missing_cost": "التكلفة ناقصة",
        "no_date": "من غير تاريخ: مش معروف شهره", "no_item": "من غير SKU (خانة المطابقة فاضية)",
        "stock_in": "أسعار الشراء المكتوبة، وبعدها إدخال المخزون", "file": "الملف", "profit_name": "الربح",
    },
}


def _fail(exc: Exception):
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
    if isinstance(exc, IntegrityError):
        raise HTTPException(status_code=409, detail="This name or SKU is already used.") from exc
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=422, detail=value_error_detail(exc)) from exc
    raise exc


async def _run(db: AsyncSession, action, *, commit: bool = True):
    try:
        result = await action
        if commit:
            await db.commit()
        return result
    except Exception as exc:
        await db.rollback()
        _fail(exc)


async def _read(upload: UploadFile) -> bytes:
    data = await upload.read(MAX_FILE_BYTES + 1)
    await upload.close()
    return data


def _download(content: bytes, filename: str) -> Response:
    return Response(content, media_type=XLSX, headers={
        "Content-Disposition": f"attachment; filename=\"export.xlsx\"; filename*=UTF-8''{quote(filename)}",
        "Cache-Control": "no-store",
    })


@router.get("/templates")
async def list_templates(search: str | None = Query(default=None, max_length=120), limit: int = Query(default=12, ge=1, le=100),
                         offset: int = Query(default=0, ge=0), db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    return await service.list_templates(db, search=search, limit=limit, offset=offset)


@router.post("/templates", status_code=201)
async def create_template(payload: TemplateCreate, db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    created = await _run(db, service.create_template(db, payload, actor_user_id=user.id))
    return await service.get_template(db, UUID(created["id"]))


@router.post("/columns/from-file")
async def columns_from_file(file: UploadFile = File(...), user: User = Depends(require_admin_or_dev)):
    """A sample file's columns with their suggested types and some of their values, to pick from (nothing is saved)."""
    try:
        return await run_in_threadpool(service.suggested_columns, file.filename or "", await _read(file))
    except ValueError as exc:
        _fail(exc)


@router.get("/templates/{template_id}")
async def get_template(template_id: UUID, db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    return await _run(db, service.get_template(db, template_id), commit=False)


@router.patch("/templates/{template_id}")
async def update_template(template_id: UUID, payload: TemplateUpdate, db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    await _run(db, service.update_template(db, template_id, payload))
    return await service.get_template(db, template_id)


@router.delete("/templates/{template_id}", status_code=204)
async def delete_template(template_id: UUID, db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    await _run(db, service.delete_template(db, template_id))
    return Response(status_code=204)


@router.post("/templates/{template_id}/columns", status_code=201)
async def add_column(template_id: UUID, payload: ColumnIn, db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    await _run(db, service.add_column(db, template_id, payload))
    return await service.get_template(db, template_id)


@router.patch("/templates/{template_id}/columns/{column_id}")
async def update_column(template_id: UUID, column_id: UUID, payload: ColumnUpdate, db: AsyncSession = Depends(get_db),
                        user: User = Depends(require_admin_or_dev)):
    await _run(db, service.update_column(db, template_id, column_id, payload))
    return await service.get_template(db, template_id)


@router.delete("/templates/{template_id}/columns/{column_id}")
async def delete_column(template_id: UUID, column_id: UUID, db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    await _run(db, service.delete_column(db, template_id, column_id))
    return await service.get_template(db, template_id)


@router.get("/templates/{template_id}/rows")
async def list_rows(template_id: UUID, limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0),
                    only_invalid: bool = Query(default=False), db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    return await _run(db, service.list_rows(db, template_id, limit=limit, offset=offset, only_invalid=only_invalid), commit=False)


@router.post("/templates/{template_id}/rows", status_code=201)
async def add_row(template_id: UUID, db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    return await _run(db, service.add_row(db, template_id))


@router.patch("/templates/{template_id}/rows/{row_id}")
async def update_row(template_id: UUID, row_id: UUID, payload: RowUpdate, db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    return await _run(db, service.update_row(db, template_id, row_id, payload.cells))


@router.post("/templates/{template_id}/rows/delete")
async def delete_rows(template_id: UUID, payload: RowsDelete, db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    return {"deleted": await _run(db, service.delete_rows(db, template_id, payload.ids))}


@router.post("/templates/{template_id}/uploads", status_code=201)
async def upload_file(template_id: UUID, file: UploadFile = File(...), repeated: Literal["add", "skip", "ask"] = Query(default="add"),
                      db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    """Add a file's rows. ``repeated``: rows the sheet has already are added again, skipped, or asked about (422
    ``rows_repeated`` with how many; nothing is saved)."""
    data = await _read(file)
    return await _run(db, service.import_file(db, template_id, file.filename or "upload", data, actor_user_id=user.id, repeated=repeated))


@router.post("/templates/{template_id}/calc")
async def calc(template_id: UUID, month: str | None = Query(default=None, pattern=MONTH), db: AsyncSession = Depends(get_db),
               user: User = Depends(require_admin_or_dev)):
    return await _run(db, calculate(db, template_id, month), commit=False)


@router.get("/templates/{template_id}/link-options")
async def link_options(template_id: UUID, sku: str = Query(default="", max_length=2000), label: str = Query(default="", max_length=2000),
                       search: str | None = Query(default=None, max_length=120), db: AsyncSession = Depends(get_db),
                       user: User = Depends(require_admin_or_dev)):
    """The variants a SKU of the file could be, the closest first."""
    return {"items": await _run(db, links.link_options(db, template_id, sku=sku, label=label, search=(search or "").strip() or None), commit=False)}


@router.post("/templates/{template_id}/links", status_code=201)
async def link_sku(template_id: UUID, payload: SkuLink, db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    return await _run(db, links.link_sku(db, template_id, payload, actor_user_id=user.id))


@router.delete("/templates/{template_id}/links", status_code=204)
async def unlink_sku(template_id: UUID, sku: str = Query(min_length=1, max_length=100), db: AsyncSession = Depends(get_db),
                     user: User = Depends(require_admin_or_dev)):
    await _run(db, links.unlink_sku(db, template_id, sku, actor_user_id=user.id))
    return Response(status_code=204)


@router.post("/templates/{template_id}/links/from-file")
async def link_listings(template_id: UUID, file: UploadFile = File(...), db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    """Link every SKU of Amazon's All Listings / Inventory report by its ASIN."""
    data = await _read(file)
    return await _run(db, links.link_listings(db, template_id, file.filename or "", data, actor_user_id=user.id))


@router.post("/purchase-prices", status_code=204)
async def set_purchase_price(payload: PurchasePriceIn, db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    await _run(db, links.set_purchase_price(db, payload, actor_user_id=user.id))
    return Response(status_code=204)


@router.get("/templates/{template_id}/export.xlsx")
async def export_sheet(template_id: UUID, lang: str = Query(default="en", pattern="^(en|ar)$"), db: AsyncSession = Depends(get_db),
                       user: User = Depends(require_admin_or_dev)):
    template = await _run(db, service.load_template(db, template_id), commit=False)
    _, rows = await service.row_cells(db, template.id)
    content = await run_in_threadpool(sheet_workbook, template.name, template.columns, rows, LABELS[lang], lang == "ar")  # off the event loop
    return _download(content, f"{template.name}.xlsx")


@router.get("/templates/{template_id}/calc.xlsx")
async def export_calc(template_id: UUID, lang: str = Query(default="en", pattern="^(en|ar)$"), month: str | None = Query(default=None, pattern=MONTH),
                      db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    result = await _run(db, calculate(db, template_id, month), commit=False)
    labels = LABELS[lang]
    result = {**result, "cost_source": labels[result["cost_source"]]}
    name = " ".join(part for part in (labels["profit_name"], month) if part)
    return _download(await run_in_threadpool(calc_workbook, result, labels, lang == "ar"), f"{result['template']} - {name}.xlsx")
