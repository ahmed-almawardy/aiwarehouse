"""Accounting cell values (pure functions): the type a new column gets from its name, parsing text by column type,
and the rule check of one cell.

Rules of a column (see models/accounting.py):
* required + nullable (the default): the column must be in the uploaded file; its cells may be empty.
* required + not nullable: the column must be in the file and every cell needs a value.
* optional + nullable: the column may be missing from the file and its cells may be empty.
* optional + not nullable: the column may be missing; when it is there, every cell needs a value.
"""
from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from app.core.config import settings
from app.speedups import accounting as kernel  # compiled with Cython when built; the parsers and checks live there

MAX_CELL_LENGTH = kernel.MAX_CELL_LENGTH
DEFAULT_TODAY, DEFAULT_NOW = "today", "now"

_SEPARATORS = re.compile(r"[\s_\-.]+")
# Words that end in "date" but are not dates ("Last update" stays text).
_NOT_DATES = ("update", "mandate", "validate", "candidate", "accommodate", "consolidate", "liquidate", "sedate")

parse_decimal, parse_integer = kernel.parse_decimal, kernel.parse_integer
parse_date, parse_datetime, parse_boolean, is_blank = kernel.parse_date, kernel.parse_datetime, kernel.parse_boolean, kernel.is_blank


def suggest_column(name: str) -> tuple[str, str | None]:
    """Type and default value a column gets when it is first added: "...date" -> date (today), "...datetime" ->
    datetime (now), anything else -> string. Arabic names starting with "تاريخ" are dates too."""
    compact = _SEPARATORS.sub("", name or "").casefold()
    if compact.endswith(("datetime", "timestamp")):
        return "datetime", DEFAULT_NOW
    if (compact.endswith("date") and not compact.endswith(_NOT_DATES)) or (name or "").strip().startswith("تاريخ"):
        return "date", DEFAULT_TODAY
    return "string", None


def local_now() -> datetime:
    try:
        return datetime.now(ZoneInfo(settings.report_timezone)).replace(tzinfo=None, microsecond=0)
    except Exception:  # pragma: no cover - unknown zone name
        return datetime.now().replace(microsecond=0)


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
