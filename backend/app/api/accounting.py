"""Accounting (Admin and Dev): templates, their sheet of rows, uploads, Calc (profit or loss per product) and downloads."""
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
from app.schemas.accounting import ColumnIn, ColumnUpdate, RowsDelete, RowUpdate, TemplateCreate, TemplateUpdate
from app.services import accounting as service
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
        "summary": "Summary", "by_product": "Profit by product", "excluded": "Rows left out",
        "template": "Template", "merchant": "Merchant", "cost_source": "Cost from", "generated_at": "Calculated at",
        "rows_used": "Rows used", "units": "Units", "revenue": "Revenue", "cost": "Cost", "fees": "Fees", "profit": "Profit / loss",
        "margin": "Margin %", "invalid_rows": "Rows with problems", "unmatched_rows": "Rows matching no product",
        "ambiguous_rows": "Rows matching several products", "product": "Product", "brand": "Brand", "variants": "Variants",
        "rows": "Rows", "estimated_units": "Units costed at an estimate", "row": "Row", "reason": "Reason",
        "invalid_row": "Breaks a column rule", "unmatched": "Matches no product", "ambiguous": "Matches several products",
        "bad_quantity": "Quantity is not a number", "bad_revenue": "Price or revenue is not a number", "missing_cost": "Cost is missing",
        "stock_in": "Our Stock In prices", "file": "The file",
    },
    "ar": {
        "missing_column": "العمود ده مكانش في الملف المرفوع.", "value_required": "لازم تكتب قيمة.",
        "invalid_integer": "مش رقم صحيح.", "invalid_decimal": "مش رقم.", "invalid_date": "مش تاريخ.",
        "invalid_datetime": "مش تاريخ ووقت.", "invalid_boolean": "مش نعم أو لا.",
        "summary": "الملخص", "by_product": "الربح لكل منتج", "excluded": "صفوف متحسبتش",
        "template": "القالب", "merchant": "التاجر", "cost_source": "التكلفة من", "generated_at": "وقت الحساب",
        "rows_used": "الصفوف المحسوبة", "units": "الوحدات", "revenue": "الإيراد", "cost": "التكلفة", "fees": "الرسوم", "profit": "الربح / الخسارة",
        "margin": "هامش الربح %", "invalid_rows": "صفوف فيها مشاكل", "unmatched_rows": "صفوف مش مطابقة لأي منتج",
        "ambiguous_rows": "صفوف مطابقة لأكتر من منتج", "product": "المنتج", "brand": "الماركة", "variants": "الأنواع",
        "rows": "الصفوف", "estimated_units": "وحدات تكلفتها تقديرية", "row": "الصف", "reason": "السبب",
        "invalid_row": "مخالف لقواعد عمود", "unmatched": "مش مطابق لأي منتج", "ambiguous": "مطابق لأكتر من منتج",
        "bad_quantity": "الكمية مش رقم", "bad_revenue": "السعر أو الإيراد مش رقم", "missing_cost": "التكلفة ناقصة",
        "stock_in": "أسعار إدخال المخزون عندنا", "file": "الملف",
    },
}


def _fail(exc: Exception):
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=404, detail=str(exc).strip("'\"")) from exc
    if isinstance(exc, IntegrityError):
        raise HTTPException(status_code=409, detail="This name is already used.") from exc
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
    """Suggested columns from a sample file's header row (nothing is saved)."""
    try:
        return {"columns": await run_in_threadpool(service.suggested_columns, file.filename or "", await _read(file))}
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
async def upload_file(template_id: UUID, file: UploadFile = File(...), db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    data = await _read(file)
    return await _run(db, service.import_file(db, template_id, file.filename or "upload", data, actor_user_id=user.id))


@router.post("/templates/{template_id}/calc")
async def calc(template_id: UUID, db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    return await _run(db, calculate(db, template_id), commit=False)


@router.get("/templates/{template_id}/export.xlsx")
async def export_sheet(template_id: UUID, lang: str = Query(default="en", pattern="^(en|ar)$"), db: AsyncSession = Depends(get_db),
                       user: User = Depends(require_admin_or_dev)):
    template = await _run(db, service.load_template(db, template_id), commit=False)
    _, rows = await service.row_cells(db, template.id)
    content = await run_in_threadpool(sheet_workbook, template.name, template.columns, rows, LABELS[lang], lang == "ar")  # off the event loop
    return _download(content, f"{template.name}.xlsx")


@router.get("/templates/{template_id}/calc.xlsx")
async def export_calc(template_id: UUID, lang: str = Query(default="en", pattern="^(en|ar)$"), db: AsyncSession = Depends(get_db),
                      user: User = Depends(require_admin_or_dev)):
    result = await _run(db, calculate(db, template_id), commit=False)
    labels = LABELS[lang]
    result = {**result, "cost_source": labels[result["cost_source"]]}
    name = "الربح" if lang == "ar" else "Profit"
    return _download(await run_in_threadpool(calc_workbook, result, labels, lang == "ar"), f"{result['template']} - {name}.xlsx")
