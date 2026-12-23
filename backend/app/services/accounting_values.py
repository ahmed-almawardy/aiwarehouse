"""Accounting cell values (pure functions): the type a new column gets from its name, parsing text by column type,
and the rule check of one cell.

Rules of a column (see models/accounting.py):
* required + nullable (the default): the column must be in the uploaded file; its cells may be empty.
* required + not nullable: the column must be in the file and every cell needs a value.
* optional + nullable: the column may be missing from the file and its cells may be empty.
* optional + not nullable: the column may be missing; when it is there, every cell needs a value.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from app.core.config import settings
from app.speedups import accounting as kernel  # compiled with Cython when built; the parsers and checks live there

logger = logging.getLogger(__name__)
MAX_CELL_LENGTH = kernel.MAX_CELL_LENGTH
DEFAULT_TODAY, DEFAULT_NOW = "today", "now"

_SEPARATORS = re.compile(r"[\s_\-./]+|(?<=[a-z])(?=[A-Z])")  # between words: spaces, _ - . / and OrderDate's capital
# Words that end in "date" but are not dates ("Last update" stays text; "Pickup date" and "Purchase date" are dates).
_NOT_DATES = ("update", "mandate", "validate", "candidate", "accommodate", "consolidate", "liquidate")

_NUMBER = re.compile(r"^[+-]?(\d+|\d{1,3}(,\d{3})+)(\.\d+)?$")
_QUANTITY = re.compile(r"\b(qty|quantity|units?|pieces|pcs)\b|كمية|عدد", re.I)
_PRICE = re.compile(r"\b(price|cost|amount|value|sales|revenue|fees?)\b|سعر|تكلفة|مبلغ|قيمة", re.I)  # "Unit price" is no quantity
_MONEY = re.compile(r"\b(price|cost|amount|total|net|sales|revenue|fees?|commissions?|credits?|rebates?|refunds?|tax|vat|charges?|other|balance|paid)\b"
                    r"|سعر|تكلفة|مبلغ|إجمالي|اجمالي|صافي|مبيعات|إيراد|رسوم|عمولة|ضريبة|خصم", re.I)
# Numbers that are names, not amounts: they stay text whatever they look like.
_CODE = re.compile(r"\b(id|ids|sku|asin|ean|upc|gtin|barcode|code|codes|postal|post ?code|zip|phone|mobile|reference|ref|no|number)\b"
                   r"|رقم|كود|باركود|تليفون|موبايل|بريدي", re.I)

parse_decimal, parse_integer = kernel.parse_decimal, kernel.parse_integer
parse_date, parse_datetime, parse_boolean, is_blank = kernel.parse_date, kernel.parse_datetime, kernel.parse_boolean, kernel.is_blank


def suggest_column(name: str) -> tuple[str, str | None]:
    """Type and default value a column gets when it is first added: "...date" -> date (today), "...datetime" ->
    datetime (now), anything else -> string. Arabic names starting with "تاريخ" are dates too."""
    words = [word.casefold() for word in _SEPARATORS.split(name or "") if word]
    if "".join(words).endswith(("datetime", "timestamp")):
        return "datetime", DEFAULT_NOW
    last = words[-1] if words else ""
    if (last.endswith("date") and not last.endswith(_NOT_DATES)) or (name or "").strip().startswith("تاريخ"):
        return "date", DEFAULT_TODAY
    return "string", None


def suggest_from_values(name: str, cells: list[str | None]) -> tuple[str, str | None]:
    """Type and default value of a column read from a sample file: from its name (suggest_column), else from what it
    holds: whole numbers under a quantity's name, numbers under an amount's name (or with decimals or a minus sign).
    Codes (SKU, order id, postal code …) stay text even when they are digits only. A date column whose cells are mostly
    no dates is text, and one the file leaves empty in places gets no default: a date would be made up there."""
    data_type, default_value = suggest_column(name)
    values = [value for value in cells if value]
    if not values:
        return data_type, default_value
    if data_type != "string":
        dates = sum(kernel.value_ok(kernel.KINDS[data_type], value) for value in values)
        return ("string", None) if dates * 2 < len(values) else (data_type, default_value if len(values) == len(cells) else None)
    words = " ".join(_SEPARATORS.sub(" ", name or "").split())
    plain = [value.translate(kernel.DIGITS).strip() for value in values]
    if _CODE.search(words) or not all(_NUMBER.match(value) for value in plain):
        return "string", None
    whole = not any("." in value for value in plain)
    if _QUANTITY.search(words) and not _PRICE.search(words):
        return ("integer" if whole else "decimal"), None
    if _MONEY.search(words) or _PRICE.search(words) or not whole or any(value.startswith("-") for value in plain):
        return "decimal", None
    return "string", None


def _local_zone() -> ZoneInfo | None:
    try:
        return ZoneInfo(settings.report_timezone)
    except Exception:  # pragma: no cover - unknown zone name
        logger.warning("REPORT_TIMEZONE %r is no time zone: Accounting reads the times of a file in UTC.", settings.report_timezone)
        return None


LOCAL_ZONE = _local_zone()
kernel.set_zone(LOCAL_ZONE)  # a file's times written with their zone ("… PM UTC") are kept in the business's time


def local_now() -> datetime:
    return datetime.now(LOCAL_ZONE).replace(tzinfo=None, microsecond=0)


def default_text(default_value: str | None, now: datetime | None = None) -> str | None:
    """What an empty cell becomes on upload: today's date, the current time, or the fixed text."""
    if not default_value:
        return None
    now = now or local_now()
    if default_value == DEFAULT_TODAY:
        return now.date().isoformat()
    if default_value == DEFAULT_NOW:
        return now.strftime("%Y-%m-%d %H:%M:%S")
    return default_value


def parse_value(data_type: str, text: str):
    return kernel.parse_value(kernel.KINDS[data_type], text)


def cell_problem(column, cells: dict) -> str | None:
    """None, or why this cell breaks its column's rules (a code the dashboard translates):
    missing_column, value_required, invalid_integer, invalid_decimal, invalid_date, invalid_datetime, invalid_boolean."""
    return kernel.row_problems(kernel.compile_columns([column]), cells).get(str(column.id))


def row_problems(columns, cells: dict) -> dict[str, str]:
    return kernel.row_problems(kernel.compile_columns(columns), cells)


def validate_rows(columns, cells_list) -> tuple[list[dict[str, str]], int]:
    """The problems of many rows (one compiled pass) and how many rows have one."""
    return kernel.validate_rows(kernel.compile_columns(columns), cells_list)
