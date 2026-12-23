"""Accounting templates, their columns and rows, and file uploads. The caller owns the transaction.

Matching rules and calc settings point at columns by id; deleting a column removes it from both.
Uploading a report again (or one whose days overlap another's) does not have to count its sales twice: see ``repeated``
in import_file.
"""
from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from uuid import UUID, uuid4

from sqlalchemy import Text, cast, delete, func, select, update
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.accounting import AccountingColumn, AccountingRow, AccountingTemplate, AccountingUpload
from app.models.entities import Merchant, utcnow
from app.schemas.accounting import CalcSettings, ColumnIn, ColumnUpdate, MatchRule, TemplateCreate, TemplateUpdate
from app.services.accounting_files import read_table
from app.services.accounting_values import (
    DEFAULT_NOW, DEFAULT_TODAY, MAX_CELL_LENGTH, default_text, local_now, parse_decimal, row_problems, suggest_from_values, validate_rows,
)
from app.services.field_errors import FieldValueError
from app.speedups import accounting as kernel

_ROLE_FIELDS = ("quantity", "revenue", "cost", "date", "type", "total")  # one column each; "fees" is a list of columns
_key = kernel.name_key  # column names are compared without case and extra spaces
# Columns of a marketplace report that say nothing about the sale itself: offered unticked when its columns are picked.
_SIDE_COLUMNS = frozenset(("marketplace", "fulfillment", "fulfilment", "order city", "order state", "order postal", "tax collection model",
                           "transaction status", "transaction release date"))
_CHANGING = re.compile(r"\b(status|release)\b|حالة", re.I)  # columns that change in a later report of the same sale


# ---------------------------------------------------------------- serialization

def column_dict(column: AccountingColumn) -> dict:
    return {
        "id": str(column.id), "name": column.name, "data_type": column.data_type, "position": column.position,
        "required": column.required, "nullable": column.nullable, "default_value": column.default_value,
    }


def template_dict(template: AccountingTemplate, merchant: Merchant | None, row_count: int = 0, upload_count: int = 0) -> dict:
    return {
        "id": str(template.id), "name": template.name,
        "merchant": {"id": str(template.merchant_id), "name": merchant.name if merchant else None,
                     "is_active": bool(merchant and merchant.is_active)},
        "columns": [column_dict(column) for column in template.columns],
        "match_rules": template.match_rules or [], "calc_settings": CalcSettings(**(template.calc_settings or {})).model_dump(),
        "row_count": row_count, "upload_count": upload_count,
        "created_at": template.created_at.isoformat() if template.created_at else None,
        "updated_at": template.updated_at.isoformat() if template.updated_at else None,
    }


# ---------------------------------------------------------------- templates

async def _merchant(db: AsyncSession, merchant_id) -> Merchant:
    merchant = await db.get(Merchant, merchant_id)
    if merchant is None or not merchant.is_active:
        raise FieldValueError("Choose an active merchant for this template.", field="merchant", reason="merchant_inactive")
    return merchant


async def _check_name(db: AsyncSession, name: str, template_id=None) -> None:
    query = select(AccountingTemplate.id).where(func.lower(AccountingTemplate.name) == name.casefold())
    if template_id:
        query = query.where(AccountingTemplate.id != template_id)
    if await db.scalar(query):
        raise FieldValueError("A template with this name already exists.", field="name", reason="template_name_taken")


def _check_columns(columns: list[ColumnIn]) -> None:
    seen = set()
    for column in columns:
        if _key(column.name) in seen:
            raise FieldValueError(f"Column '{column.name}' is entered more than once.", field="columns",
                                  reason="column_repeated", values=[column.name])
        seen.add(_key(column.name))


def _references(rules: list[MatchRule], calc: CalcSettings, ids: dict[str, str]) -> tuple[list[dict], dict]:
    """Rules and calc settings with column keys turned into column ids (unknown keys are an error)."""
    def column_id(key: str | None, field: str) -> str | None:
        if key is None:
            return None
        if key not in ids:
            raise FieldValueError("A matching or calculation setting points at a column that does not exist.",
                                  field=field, reason="unknown_column", values=[key])
        return ids[key]
    match_rules = [{"column": column_id(rule.column, "match_rules"), "attribute": rule.attribute} for rule in rules]
    settings = calc.model_dump()
    for field in _ROLE_FIELDS:
        settings[field] = column_id(settings[field], "calc_settings")
    settings["fees"] = [column_id(key, "calc_settings") for key in settings["fees"]]
    used = {settings["quantity"], settings["revenue"], settings["total"], settings["cost"] if calc.cost_source == "file" else None}
    if used & set(settings["fees"]):
        raise FieldValueError("A fees column cannot be the quantity, the sales, the cost or the total too: it would count twice.",
                              field="calc_settings", reason="fee_repeated")
    return match_rules, settings


async def _counts(db: AsyncSession, template_ids: list) -> dict:
    if not template_ids:
        return {}
    rows = dict((await db.execute(select(AccountingRow.template_id, func.count()).where(
        AccountingRow.template_id.in_(template_ids)).group_by(AccountingRow.template_id))).all())
    uploads = dict((await db.execute(select(AccountingUpload.template_id, func.count()).where(
        AccountingUpload.template_id.in_(template_ids)).group_by(AccountingUpload.template_id))).all())
    return {template_id: (int(rows.get(template_id, 0)), int(uploads.get(template_id, 0))) for template_id in template_ids}


async def list_templates(db: AsyncSession, *, search: str | None = None, limit: int = 20, offset: int = 0) -> dict:
    query = select(AccountingTemplate, Merchant).join(Merchant, Merchant.id == AccountingTemplate.merchant_id)
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.where(AccountingTemplate.name.ilike(pattern) | Merchant.name.ilike(pattern))
    total = int(await db.scalar(select(func.count()).select_from(query.subquery())) or 0)
    found = (await db.execute(query.order_by(AccountingTemplate.updated_at.desc(), AccountingTemplate.id).limit(limit).offset(offset))).all()
    templates = [template for template, _ in found]
    for template in templates:
        await db.refresh(template, ["columns"])
    counts = await _counts(db, [template.id for template in templates])
    return {
        "items": [template_dict(template, merchant, *counts.get(template.id, (0, 0))) for template, merchant in found],
        "total": total, "limit": limit, "offset": offset, "has_more": offset + len(found) < total,
    }


async def load_template(db: AsyncSession, template_id) -> AccountingTemplate:
    template = await db.get(AccountingTemplate, template_id)
    if template is None:
        raise LookupError("Accounting template not found.")
    await db.refresh(template, ["columns"])
    return template


async def get_template(db: AsyncSession, template_id) -> dict:
    template = await load_template(db, template_id)
    merchant = await db.get(Merchant, template.merchant_id)
    return template_dict(template, merchant, *(await _counts(db, [template.id])).get(template.id, (0, 0)))


async def create_template(db: AsyncSession, payload: TemplateCreate, *, actor_user_id=None) -> dict:
    _check_columns(payload.columns)
    await _check_name(db, payload.name)
    merchant = await _merchant(db, payload.merchant_id)
    template = AccountingTemplate(id=uuid4(), name=payload.name, merchant_id=merchant.id, match_rules=[], calc_settings={},
                                  created_by=UUID(str(actor_user_id)) if actor_user_id else None)
    ids = {}
    for position, item in enumerate(payload.columns):
        column = AccountingColumn(id=uuid4(), position=position, name=item.name, data_type=item.data_type, required=item.required,
                                  nullable=item.nullable, default_value=item.default_value or None)
        template.columns.append(column)
        ids[item.key or item.name] = str(column.id)
        ids[str(column.id)] = str(column.id)
    template.match_rules, template.calc_settings = _references(payload.match_rules, payload.calc_settings, ids)
    db.add(template)
    await db.flush()
    return template_dict(template, merchant)


async def update_template(db: AsyncSession, template_id, payload: TemplateUpdate) -> AccountingTemplate:
    template = await load_template(db, template_id)
    if payload.name is not None and payload.name != template.name:
        await _check_name(db, payload.name, template.id)
        template.name = payload.name
    if payload.merchant_id is not None and payload.merchant_id != template.merchant_id:
        template.merchant_id = (await _merchant(db, payload.merchant_id)).id
    ids = {str(column.id): str(column.id) for column in template.columns}
    if payload.match_rules is not None or payload.calc_settings is not None:
        rules = payload.match_rules if payload.match_rules is not None else [MatchRule(**rule) for rule in template.match_rules or []]
        calc = payload.calc_settings or CalcSettings(**(template.calc_settings or {}))
        template.match_rules, template.calc_settings = _references(rules, calc, ids)
    template.updated_at = utcnow()
    await db.flush()
    return template


async def delete_template(db: AsyncSession, template_id) -> None:
    template = await load_template(db, template_id)
    await db.delete(template)
    await db.flush()


# ---------------------------------------------------------------- columns

async def add_column(db: AsyncSession, template_id, payload: ColumnIn) -> AccountingTemplate:
    template = await load_template(db, template_id)
    if any(_key(column.name) == _key(payload.name) for column in template.columns):
        raise FieldValueError("This template already has a column with that name.", field="name", reason="column_repeated", values=[payload.name])
    column = AccountingColumn(id=uuid4(), template_id=template.id, position=len(template.columns), name=payload.name,
                              data_type=payload.data_type, required=payload.required, nullable=payload.nullable,
                              default_value=payload.default_value or None)
    db.add(column)
    # Rows already in the sheet get the new column as an empty cell (they are not "missing" it).
    await db.execute(update(AccountingRow).where(AccountingRow.template_id == template.id)
                     .values(cells=AccountingRow.cells.op("||")(func.jsonb_build_object(str(column.id), ""))))
    template.updated_at = utcnow()
    await db.flush()
    db.expire(template, ["columns"])
    return await load_template(db, template.id)


async def update_column(db: AsyncSession, template_id, column_id, payload: ColumnUpdate) -> AccountingTemplate:
    template = await load_template(db, template_id)
    column = next((item for item in template.columns if item.id == column_id), None)
    if column is None:
        raise LookupError("Column not found.")
    if payload.name is not None and _key(payload.name) != _key(column.name):
        if any(_key(item.name) == _key(payload.name) for item in template.columns if item.id != column.id):
            raise FieldValueError("This template already has a column with that name.", field="name", reason="column_repeated", values=[payload.name])
    if payload.name is not None:
        column.name = payload.name
    for field in ("data_type", "required", "nullable"):
        if getattr(payload, field) is not None:
            setattr(column, field, getattr(payload, field))
    if payload.clear_default:
        column.default_value = None
    elif payload.default_value is not None:
        column.default_value = payload.default_value or None
    if payload.position is not None:
        ordered = [item for item in template.columns if item.id != column.id]
        ordered.insert(min(payload.position, len(ordered)), column)
        for position, item in enumerate(ordered):
            item.position = position
    template.updated_at = utcnow()
    await db.flush()
    db.expire(template, ["columns"])
    return await load_template(db, template.id)


async def delete_column(db: AsyncSession, template_id, column_id) -> AccountingTemplate:
    template = await load_template(db, template_id)
    column = next((item for item in template.columns if item.id == column_id), None)
    if column is None:
        raise LookupError("Column not found.")
    if len(template.columns) == 1:
        raise FieldValueError("A template needs at least one column.", field="columns", reason="last_column")
    key = str(column.id)
    await db.delete(column)
    await db.execute(update(AccountingRow).where(AccountingRow.template_id == template.id)
                     .values(cells=AccountingRow.cells.op("-")(key)))
    template.match_rules = [rule for rule in template.match_rules or [] if rule.get("column") != key]
    settings = CalcSettings(**(template.calc_settings or {})).model_dump()
    template.calc_settings = {**settings, **{field: None for field in _ROLE_FIELDS if settings[field] == key},
                              "fees": [fee for fee in settings["fees"] if fee != key]}
    for position, item in enumerate(item for item in template.columns if item.id != column.id):
        item.position = position
    template.updated_at = utcnow()
    await db.flush()
    db.expire(template, ["columns"])
    return await load_template(db, template.id)


# ---------------------------------------------------------------- rows

def row_dict(row: AccountingRow, columns, number: int | None = None) -> dict:
    return {"id": str(row.id), "number": number, "cells": row.cells or {}, "problems": row_problems(columns, row.cells or {})}


async def row_cells(db: AsyncSession, template_id) -> tuple[list, list[dict]]:
    """Ids and cells of every row in sheet order, as two lists. PostgreSQL aggregates them into one array and one
    JSON document that is decoded in a single call: no per-row objects (a sheet can hold 50,000 rows)."""
    order = (AccountingRow.position, AccountingRow.created_at)
    ids, cells = (await db.execute(select(
        func.array_agg(aggregate_order_by(AccountingRow.id, *order)),
        cast(func.json_agg(aggregate_order_by(AccountingRow.cells, *order)), Text),
    ).where(AccountingRow.template_id == template_id))).one()
    return list(ids or []), [item or {} for item in json.loads(cells)] if cells else []


async def list_rows(db: AsyncSession, template_id, *, limit: int = 100, offset: int = 0, only_invalid: bool = False) -> dict:
    """A page of rows with each cell's problem; ``invalid_total`` counts the rows Calc leaves out.
    Every row is checked (in one compiled pass) so the filter and the totals cover the whole sheet."""
    template = await load_template(db, template_id)
    ids, cells = await row_cells(db, template.id)
    problems, invalid_total = validate_rows(template.columns, cells)
    numbers = [index for index, found in enumerate(problems) if found] if only_invalid else range(len(ids))
    page = numbers[offset:offset + limit]
    return {
        "items": [{"id": str(ids[index]), "number": index + 1, "cells": cells[index], "problems": problems[index]} for index in page],
        "total": len(numbers), "row_total": len(ids), "invalid_total": invalid_total,
        "limit": limit, "offset": offset, "has_more": offset + len(page) < len(numbers),
    }


async def _next_position(db: AsyncSession, template_id) -> int:
    return int(await db.scalar(select(func.coalesce(func.max(AccountingRow.position), -1)).where(AccountingRow.template_id == template_id))) + 1


async def add_row(db: AsyncSession, template_id) -> dict:
    template = await load_template(db, template_id)
    now = local_now()
    cells = {str(column.id): default_text(column.default_value, now) or "" for column in template.columns}
    row = AccountingRow(id=uuid4(), template_id=template.id, position=await _next_position(db, template.id), cells=cells)
    db.add(row)
    await db.flush()
    number = int(await db.scalar(select(func.count()).where(AccountingRow.template_id == template.id)))
    return row_dict(row, template.columns, number)


async def update_row(db: AsyncSession, template_id, row_id, cells: dict[str, str | None]) -> dict:
    template = await load_template(db, template_id)
    row = await db.scalar(select(AccountingRow).where(AccountingRow.id == row_id, AccountingRow.template_id == template.id).with_for_update())
    if row is None:
        raise LookupError("Row not found.")
    known = {str(column.id) for column in template.columns}
    merged = dict(row.cells or {})
    for key, value in cells.items():
        if key not in known:
            raise FieldValueError("This column does not exist.", field="cells", reason="unknown_column", values=[key])
        merged[key] = "" if value is None else str(value)[:MAX_CELL_LENGTH]
    row.cells = merged
    await db.flush()
    return row_dict(row, template.columns)


async def delete_rows(db: AsyncSession, template_id, row_ids: list) -> int:
    result = await db.execute(delete(AccountingRow).where(AccountingRow.template_id == template_id, AccountingRow.id.in_(row_ids)))
    return int(result.rowcount or 0)


# ---------------------------------------------------------------- uploads

def suggested_columns(filename: str, data: bytes) -> dict:
    """The columns of a sample file, to pick a new template's from: their types (from the names and the values), three
    examples of what each holds, whether it has amounts below zero, and whether it is worth ticking. ``rows``: how many
    rows the file has."""
    headers, body = read_table(filename, data)
    columns = []
    for index, name in enumerate(headers):
        cells = [row[index] for row in body]
        data_type, default_value = suggest_from_values(name, cells)
        values = [value for value in cells if value]
        columns.append({
            "name": name, "data_type": data_type, "required": True, "nullable": True, "default_value": default_value,
            "samples": list(dict.fromkeys(values))[:3], "selected": _key(re.sub(r"[-_/]", " ", name)) not in _SIDE_COLUMNS,
            "negative": data_type in ("integer", "decimal") and any(parse_decimal(value) < 0 for value in values),
        })
    return {"columns": columns, "rows": len(body)}


async def _repeated(db: AsyncSession, template_id, cells: list[dict], compared: list[str]) -> list[bool]:
    """Which of the new rows are in the sheet already: the same text in every compared column. Each row of the sheet
    answers for one new row only, so a file that has the same line twice keeps both."""
    if not compared or not cells:
        return [False] * len(cells)
    _, kept = await row_cells(db, template_id)
    known = Counter(tuple(row.get(key) or "" for key in compared) for row in kept)
    found = []
    for row in cells:
        line = tuple(row.get(key) or "" for key in compared)
        found.append(known[line] > 0)
        known[line] -= 1
    return found


async def import_file(db: AsyncSession, template_id, filename: str, data: bytes, *, actor_user_id=None, repeated: str = "add") -> dict:
    """Add a file's rows to the template's sheet. Columns are matched by name (case and spaces ignored); a template
    column missing from the file is left out of each row's cells (reported on required columns); file columns the
    template does not have are ignored. Empty cells of a column with a default get it (today, now, or the text).
    repeated: what to do with rows the sheet has already: "add" them again, "skip" them, or "ask" (nothing is saved:
    an error says how many there are)."""
    template = await load_template(db, template_id)
    # compiled parsing, off the event loop
    headers, body = await asyncio.to_thread(read_table, filename, data, [column.name for column in template.columns])
    where = {_key(name): index for index, name in enumerate(headers)}
    present = [(column, where[_key(column.name)]) for column in template.columns if _key(column.name) in where]
    missing = [column for column in template.columns if _key(column.name) not in where]
    known = {_key(column.name) for column in template.columns}
    extra = [name for name in headers if _key(name) not in known]
    now, stamp = local_now(), utcnow()
    defaults = [(str(column.id), default_text(column.default_value, now)) for column in template.columns if column.default_value]
    dated = [(str(column.id), kernel.KINDS[column.data_type]) for column, _ in present if column.data_type in ("date", "datetime")]
    cells = kernel.build_cells(body, [(str(column.id), index) for column, index in present], defaults, dated)
    skipped = 0
    if repeated != "add":
        # A status changes from one report to the next, and a time filled in by the upload is never the same twice.
        compared = [str(column.id) for column, index in present if not _CHANGING.search(column.name)
                    and not (column.default_value in (DEFAULT_TODAY, DEFAULT_NOW) and any(not row[index] for row in body))]
        found = await _repeated(db, template.id, cells, compared)
        skipped = sum(found)
        if skipped and repeated == "ask":
            raise FieldValueError(f"{skipped} of the {len(cells)} rows of this file are in the sheet already.", field="file",
                                  reason="rows_repeated", values=[skipped, len(cells)])
        if skipped:
            cells = [row for row, again in zip(cells, found) if not again]
    upload = AccountingUpload(id=uuid4(), template_id=template.id, filename=(filename or "upload")[:255], row_count=len(cells),
                              missing_columns=[column.name for column in missing], extra_columns=extra,
                              uploaded_by=UUID(str(actor_user_id)) if actor_user_id else None)
    db.add(upload)
    await db.flush()
    if cells:
        await _insert_rows(db, template.id, upload.id, await _next_position(db, template.id), cells, stamp)
    template.updated_at = utcnow()
    await db.flush()
    _, invalid = validate_rows(template.columns, cells)
    return {
        "upload_id": str(upload.id), "filename": upload.filename, "imported": len(cells), "skipped": skipped, "invalid_rows": invalid,
        "missing_columns": upload.missing_columns,
        "missing_required": [column.name for column in missing if column.required],
        "extra_columns": extra,
    }


_ROW_COLUMNS = ("id", "template_id", "upload_id", "position", "cells", "created_at", "updated_at")


async def _insert_rows(db: AsyncSession, template_id, upload_id, start: int, cells: list[dict], stamp) -> None:
    """Bulk insert in the session's transaction: PostgreSQL COPY through asyncpg, with ids and the JSON of the cells
    made by the compiled kernel; batched INSERTs on any other driver."""
    driver = (await (await db.connection()).get_raw_connection()).driver_connection
    ids = kernel.random_ids(len(cells))
    if hasattr(driver, "copy_records_to_table"):
        texts = kernel.json_objects(cells)
        await driver.copy_records_to_table(AccountingRow.__tablename__, columns=_ROW_COLUMNS, records=[
            (ids[offset], template_id, upload_id, start + offset, texts[offset], stamp, stamp) for offset in range(len(cells))])
        return
    records = [dict(zip(_ROW_COLUMNS, (UUID(ids[offset]), template_id, upload_id, start + offset, cells[offset], stamp, stamp)))
               for offset in range(len(cells))]
    for chunk in range(0, len(records), 2000):
        await db.execute(AccountingRow.__table__.insert(), records[chunk:chunk + 2000])
