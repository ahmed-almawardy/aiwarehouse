# cython: boundscheck=True, wraparound=True
# ruff: noqa: F821  (_find and _find_char are bound through globals(), see the constants)
"""Accounting hot paths (Cython-compiled when built, see the package docstring; C types in accounting.pxd).

Everything that runs once per cell or per row of a sheet lives here, so it is compiled:

* values: parsing text by column type, with fast paths for plain numbers and ISO / day-first dates;
* rules: the problem of each cell (required / nullable / type) for many rows at once;
* upload: Excel/CSV values -> text cells, dropping empty rows, and the cells of each new row with defaults;
* XLSX reading: a direct scan of the sheet and shared-string XML (same values as openpyxl, checked in tests);
* XLSX writing: the XML of sheet rows (typed numbers and dates, text never as a formula, cell notes);
* Calc: matching rows to products, parsing amounts, and taking costs from stock rows oldest first.

Bounds and negative-index checks stay on (header line): this code reads uploaded files.
The pure-Python source is the reference: tests/test_speedups.py checks the compiled module gives identical results.
"""
from __future__ import annotations

import json
import math
import os
import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from json.encoder import encode_basestring as _json_string  # the C string escaper of the json module

MAX_CELL_LENGTH = 2000
KINDS = {"string": 0, "integer": 1, "decimal": 2, "date": 3, "datetime": 4, "boolean": 5}
DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")
_THOUSANDS = re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$")
_NUMBER_JUNK = re.compile(r"[^\d.,+-]")
_ANY_DIGIT = re.compile(r"\d")
_ISO_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]")
_TRUE = frozenset({"true", "yes", "y", "1", "نعم", "صح", "اه", "آه"})
_FALSE = frozenset({"false", "no", "n", "0", "لا", "خطأ", "خطا"})
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d", "%d/%m/%y", "%d %b %Y", "%d %B %Y", "%b %d %Y", "%B %d %Y")
_TIME_FORMATS = ("%H:%M:%S", "%H:%M", "%I:%M %p", "%I:%M:%S %p")
# _find / _find_char(text, needle, start, end) are str.find. Compiled, accounting.pxd maps both names to CPython's
# PyUnicode_Find / PyUnicode_FindChar so the positions stay C integers (Cython would box them on every call).
globals().update(_find=str.find, _find_char=str.find)
_MISSING = object()
_EMPTY = frozenset()
_ONE = Decimal(1)
_ZERO = Decimal(0)
_LATEST = datetime.max
_EXCEL_EPOCH = datetime(1899, 12, 30)  # Excel's day 0 (Windows 1900 date system)
_EXCEL_EPOCH_DAY = date(1899, 12, 30)
_EXCEL_EPOCH_ORDINAL = _EXCEL_EPOCH_DAY.toordinal()


# ---------------------------------------------------------------- values

def clean(text) -> str:
    value = text if isinstance(text, str) else str(text)
    if not value.isascii():
        value = value.translate(DIGITS)
    return value.strip()


def _digits(value, start, end):
    """True when value[start:end] is only ASCII digits (and not empty)."""
    if start >= end:
        return False
    for index in range(start, end):
        code = ord(value[index])
        if code < 48 or code > 57:
            return False
    return True


def _plain_number(value, allow_dot):
    """-12 / +3 / 1599.50 / .5: an optional sign, digits, and (when allowed) one dot. No separators or text."""
    length = len(value)
    start = 1 if length and (value[0] == "-" or value[0] == "+") else 0
    dot = _find_char(value, ".", start, length) if allow_dot else -1
    if dot < 0:
        return _digits(value, start, length)
    if not _digits(value, dot + 1, length):
        return False
    return dot == start or _digits(value, start, dot)


def parse_decimal(text) -> Decimal:
    """1,599.00 / EGP 1599 / 15,5 / (15.00) / -3 -> Decimal. Currency words and symbols around the number are ignored."""
    value = clean(text)
    if _plain_number(value, True):
        return Decimal(value)
    negative = value.startswith("(") and value.endswith(")")
    value = _NUMBER_JUNK.sub("", value)
    if not _ANY_DIGIT.search(value):
        raise ValueError("not a number")
    if "," in value and "." in value:
        value = value.replace(",", "")
    elif "," in value:
        value = value.replace(",", "") if _THOUSANDS.match(value) else value.replace(",", ".")
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("not a number") from exc
    if not number.is_finite():
        raise ValueError("not a number")
    return -abs(number) if negative else number


def parse_integer(text) -> int:
    value = clean(text)
    if _plain_number(value, False):
        return int(value)
    number = parse_decimal(value)
    if number != number.to_integral_value():
        raise ValueError("not a whole number")
    return int(number)


def _fast_date(value):
    """2026-12-10 or 10/12/2026 (exactly), else None. An impossible date raises ValueError (no other format fits)."""
    if len(value) != 10:
        return None
    if value[4] == "-" and value[7] == "-" and _digits(value, 0, 4) and _digits(value, 5, 7) and _digits(value, 8, 10):
        return date(int(value[0:4]), int(value[5:7]), int(value[8:10]))
    if value[2] == "/" and value[5] == "/" and _digits(value, 0, 2) and _digits(value, 3, 5) and _digits(value, 6, 10):
        return date(int(value[6:10]), int(value[3:5]), int(value[0:2]))
    return None


def parse_date(text) -> date:
    value = clean(text)
    if len(value) > 10 and _ISO_PREFIX.match(value):
        value = value[:10]  # a datetime given for a date column: its date
    found = _fast_date(value)
    if found is not None:
        return found
    value = value.replace(",", "")
    for pattern in _DATE_FORMATS:
        try:
            return datetime.strptime(value, pattern).date()
        except ValueError:
            continue
    raise ValueError("not a date")


def parse_datetime(text) -> datetime:
    value = clean(text)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.replace(tzinfo=None) if parsed.tzinfo else parsed
    except ValueError:
        pass
    day, _, clock = value.partition(" ")
    parsed_day = parse_date(day)
    if not clock:
        return datetime.combine(parsed_day, time())
    clock = clock.strip().upper()
    for pattern in _TIME_FORMATS:
        try:
            return datetime.combine(parsed_day, datetime.strptime(clock, pattern).time())
        except ValueError:
            continue
    raise ValueError("not a date and time")


def parse_boolean(text) -> bool:
    value = clean(text).casefold()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ValueError("not yes or no")


def parse_value(kind, text):
    """Parse by kind (KINDS): 0 text, 1 whole number, 2 number, 3 date, 4 date and time, 5 yes/no."""
    if kind == 1:
        return parse_integer(text)
    if kind == 2:
        return parse_decimal(text)
    if kind == 3:
        return parse_date(text)
    if kind == 4:
        return parse_datetime(text)
    if kind == 5:
        return parse_boolean(text)
    return str(text)


def value_ok(kind, text) -> bool:
    """Whether a non-empty cell is a valid value of its kind (plain numbers are checked without parsing)."""
    if kind == 0:
        return True
    value = clean(text)
    if (kind == 1 or kind == 2) and _plain_number(value, kind == 2):
        return True
    try:
        parse_value(kind, value)
    except (ValueError, ArithmeticError):
        return False
    return True


def is_blank(value) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    return str(value).strip() == ""


# ---------------------------------------------------------------- rules

def compile_columns(columns) -> list:
    """Columns as (key, kind, required, nullable, problem code) tuples for the row checks."""
    return [(str(column.id), KINDS[column.data_type], bool(column.required), bool(column.nullable), "invalid_" + column.data_type)
            for column in columns]


def row_problems(spec, cells) -> dict:
    """{column id: problem} of one row: missing_column, value_required or invalid_<type>."""
    problems = {}
    for key, kind, required, nullable, code in spec:
        value = cells.get(key, _MISSING)
        if value is _MISSING:
            if required:
                problems[key] = "missing_column"
            continue
        if is_blank(value):
            if not nullable:
                problems[key] = "value_required"
            continue
        if kind != 0 and not value_ok(kind, value):
            problems[key] = code
    return problems


def validate_rows(spec, cells_list) -> tuple:
    """The problems of many rows at once, and how many rows have one."""
    results = []
    invalid = 0
    for cells in cells_list:
        problems = row_problems(spec, cells if cells is not None else {})
        if problems:
            invalid += 1
        results.append(problems)
    return results, invalid


# ---------------------------------------------------------------- upload

def cell_text(value):
    """A cell from Excel/CSV as text (None for an empty cell)."""
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if "\x00" in text:  # PostgreSQL cannot store NUL characters
            text = text.replace("\x00", "").strip()
        return text[:MAX_CELL_LENGTH] if text else None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time() else value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.strftime("%H:%M:%S")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        text = repr(value)
        if "e" in text or "n" in text:  # exponent, inf or nan: written out in full
            return format(Decimal(text).normalize(), "f")
        return text  # the shortest repr has no trailing zeros: already normalized
    text = str(value).strip()
    return text[:MAX_CELL_LENGTH] if text else None


def shape_rows(raw_rows, already_text=False) -> tuple:
    """Text cells; empty rows dropped; trailing empty columns removed; every row padded to the same width.
    Returns (header, body, width); header is None when every row is empty."""
    rows = []
    width = 0
    for raw in raw_rows:
        row = list(raw) if already_text else [cell_text(value) for value in raw]
        last = len(row) - 1
        while last >= 0 and row[last] is None:
            last -= 1
        if last < 0:
            continue  # an empty row
        rows.append(row)
        if last + 1 > width:
            width = last + 1
    if not rows:
        return None, [], 0
    for row in rows:
        size = len(row)
        if size < width:
            row.extend([None] * (width - size))
        elif size > width:
            del row[width:]
    return rows[0], rows[1:], width


def build_cells(body, present, defaults) -> list:
    """The cells of each new row: the file's values for the template columns it has ("" for an empty cell), then
    the defaults in empty cells. present: [(column id, file index)]; defaults: [(column id, text)]."""
    result = []
    for values in body:
        cells = {}
        for key, index in present:
            value = values[index]
            cells[key] = value if value else ""
        for key, text in defaults:
            if is_blank(cells.get(key)):
                cells[key] = text
        result.append(cells)
    return result


def json_objects(items) -> list:
    """Each cells dict as compact JSON text (non-ASCII kept), ready for PostgreSQL COPY into a jsonb column."""
    result = []
    for cells in items:
        parts = []
        for key, value in cells.items():
            parts.append(_json_string(key) + ":" + (_json_string(value) if isinstance(value, str) else json.dumps(value)))
        result.append("{" + ",".join(parts) + "}")
    return result


def random_ids(count) -> list:
    """`count` random version-4 UUIDs as text, from one urandom call (uuid4() per row costs far more)."""
    data = bytearray(os.urandom(16 * count))
    for index in range(count):
        data[index * 16 + 6] = (data[index * 16 + 6] & 0x0F) | 0x40  # version 4
        data[index * 16 + 8] = (data[index * 16 + 8] & 0x3F) | 0x80  # RFC 4122 variant
    text = data.hex()
    ids = []
    for index in range(count):
        part = text[index * 32:index * 32 + 32]
        ids.append(f"{part[:8]}-{part[8:12]}-{part[12:16]}-{part[16:20]}-{part[20:]}")
    return ids


# ---------------------------------------------------------------- XLSX reading (a scan of the XML parts)

class UnsupportedXlsx(ValueError):
    """The fast reader does not handle this file; the caller reads it with openpyxl instead."""


_ENTITY = re.compile(r"&(#x[0-9a-fA-F]+|#[0-9]+|amp|lt|gt|quot|apos);")
_NAMED = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}


def _entity(match):
    name = match.group(1)
    if name[0] == "#":
        return chr(int(name[2:], 16) if name[1] == "x" else int(name[1:]))
    return _NAMED[name]


def _xml_text(raw):
    """Text content as an XML parser gives it: line ends normalized, then entities and character references."""
    if "\r" in raw:
        raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    if "&" in raw:
        if raw.count("&") != len(_ENTITY.findall(raw)):
            raise UnsupportedXlsx("unknown entity")
        raw = _ENTITY.sub(_entity, raw)
    return raw


def _runs_text(fragment):
    """Text of the <t> elements of a string item without phonetic runs (<rPh>), like openpyxl's Text.content."""
    if "<rPh" in fragment:
        parts = []
        position = 0
        while True:
            start = _find(fragment, "<rPh", position, len(fragment))
            if start < 0:
                parts.append(fragment[position:])
                break
            parts.append(fragment[position:start])
            end = _find(fragment, "</rPh>", start, len(fragment))
            if end < 0:
                raise UnsupportedXlsx("broken phonetic run")
            position = end + 6
        fragment = "".join(parts)
    pieces = []
    position = 0
    size = len(fragment)
    while True:
        start = _find(fragment, "<t", position, len(fragment))
        if start < 0:
            break
        after = fragment[start + 2] if start + 2 < size else "\x00"
        if after == ">":
            content = start + 3
        elif after == "/" or _space(after):
            close = _find_char(fragment, ">", start, len(fragment))
            if close < 0:
                raise UnsupportedXlsx("broken text tag")
            if fragment[close - 1] == "/":  # <t/>
                position = close + 1
                continue
            content = close + 1
        else:  # another tag that starts with t
            position = start + 2
            continue
        end = _find(fragment, "</t>", content, len(fragment))
        if end < 0:
            raise UnsupportedXlsx("unclosed text")
        pieces.append(fragment[content:end])
        position = end + 4
    return _xml_text("".join(pieces))


def _root_is(text, name):
    """Whether the document element is <name ...> without a namespace prefix."""
    position = 0
    size = len(text)
    while True:
        start = _find_char(text, "<", position, len(text))
        if start < 0 or start + 1 >= size:
            return False
        following = text[start + 1]
        if following == "?" or following == "!":
            position = start + 2
            continue
        end = start + 1 + len(name)
        return text.startswith(name, start + 1) and end < size and text[end] in " >/\r\n\t"


def xlsx_shared_strings(text) -> list:
    if not text:
        return []
    if "<![CDATA[" in text or not _root_is(text, "sst"):
        raise UnsupportedXlsx("prefixed or unusual shared strings")
    strings = []
    position = 0
    size = len(text)
    while True:
        start = _find(text, "<si", position, len(text))
        if start < 0 or start + 3 >= size:
            break
        after = text[start + 3]
        if after == "/":
            strings.append("")
            position = start + 5
            continue
        if not _tag_follows(text, start + 3):
            position = start + 3
            continue
        end = _find(text, "</si>", start, len(text))
        if end < 0:
            raise UnsupportedXlsx("unclosed shared string")
        strings.append(_runs_text(text[_find_char(text, ">", start, len(text)) + 1:end]).replace("x005F_", ""))
        position = end + 5
    return strings


def _space(character):
    return character == " " or character == "\t" or character == "\n" or character == "\r"


def _tag_follows(text, position):
    """Whether the character at `position` ends a tag name (so "<c" is a <c> tag and not <col>)."""
    if position >= len(text):
        return False
    character = text[position]
    return character == ">" or character == "/" or _space(character)


def _number_at(text, start, end):
    """The non-negative integer written in text[start:end] (digits only)."""
    if start >= end or end - start > 9:
        raise UnsupportedXlsx("empty or long number")
    number = 0
    for index in range(start, end):
        code = ord(text[index])
        if code < 48 or code > 57:
            raise UnsupportedXlsx("not a number")
        number = number * 10 + code - 48
    return number


def _column_at(text, start, end):
    """Zero-based column of the cell reference in text[start:end], like "AB12" -> 27."""
    index = 0
    for position in range(start, min(end, start + 3)):  # Excel has at most 3 column letters (XFD)
        code = ord(text[position])
        if 65 <= code <= 90:
            index = index * 26 + code - 64
        elif 97 <= code <= 122:
            index = index * 26 + code - 96
        else:
            break
    if index == 0:
        raise UnsupportedXlsx("bad cell reference")
    return index - 1


def _canonical_integer(raw):
    """Whether str(int(raw)) == raw (no sign other than a leading "-", no leading zeros, no spaces)."""
    length = len(raw)
    start = 1 if length > 1 and raw[0] == "-" else 0
    if not _digits(raw, start, length):
        return False
    return raw[start] != "0" or (start == 0 and length == 1)


def excel_date(value, as_timedelta):
    """openpyxl's from_excel for the Windows (1900) epoch: a serial number as datetime, time or timedelta."""
    if as_timedelta:
        span = timedelta(days=value)
        if span.microseconds:
            span = timedelta(seconds=span.total_seconds() // 1, microseconds=round(span.microseconds, -3))
        return span
    day, fraction = divmod(value, 1)
    diff = timedelta(milliseconds=round(fraction * 86400 * 1000))
    if 0 <= value < 1 and diff.days == 0:
        minutes, seconds = divmod(diff.seconds, 60)
        hours, minutes = divmod(minutes, 60)
        return time(hours, minutes, seconds, diff.microseconds)
    if 0 < value < 60:
        day += 1
    return _EXCEL_EPOCH + timedelta(days=day) + diff


def _two(number):
    return str(number) if number > 9 else "0" + str(number)


def excel_date_text(value):
    """cell_text(excel_date(value, False)) without building datetime objects, with the same millisecond rounding."""
    day, fraction = divmod(value, 1)
    milliseconds = round(fraction * 86400 * 1000)
    if 0 <= value < 1 and milliseconds < 86400000:  # a time of day
        seconds = milliseconds // 1000
        return _two(seconds // 3600) + ":" + _two(seconds // 60 % 60) + ":" + _two(seconds % 60)
    if 0 < value < 60:
        day += 1  # Excel's 1900 leap-year quirk
    ordinal = _EXCEL_EPOCH_ORDINAL + int(day) + milliseconds // 86400000
    if ordinal < 365000:  # before the year 1000 (or 1): the exact path
        return cell_text(excel_date(value, False))
    text = date.fromordinal(ordinal).isoformat()  # ValueError past the year 9999
    milliseconds %= 86400000
    if not milliseconds:
        return text
    seconds = milliseconds // 1000
    return text + " " + _two(seconds // 3600) + ":" + _two(seconds // 60 % 60) + ":" + _two(seconds % 60)


def _short_decimal(raw):
    """Whether repr(float(raw)) == raw, so the text can be kept as it is: a plain decimal (optional "-", digits, ".",
    digits) without leading or trailing zeros, at most 15 significant digits (they survive the trip through a double
    and nothing shorter maps to it), in repr's fixed-point range (1e-4 <= |x| < 1e16)."""
    length = len(raw)
    start = 1 if length and raw[0] == "-" else 0
    dot = _find_char(raw, ".", start, length)
    if dot <= start or dot >= length - 1 or raw[length - 1] == "0":
        return False
    if not _digits(raw, start, dot) or not _digits(raw, dot + 1, length):
        return False
    if raw[start] != "0":
        return length - start - 1 <= 15
    if dot != start + 1:
        return False  # leading zeros
    first = dot + 1
    while raw[first] == "0":  # stops: the last character is not "0"
        first += 1
    return first - dot - 1 < 4 and length - first <= 15


def _cell_text_at(text, start, end, kind, style, shared_text, date_styles, timedelta_styles, to_date, dates):
    """The text of a cell whose content is text[start:end] (between <c ...> and </c>), as cell_text gives it for the
    value openpyxl reads (data_only: a formula's cached value)."""
    if kind == "inlineStr":
        open_tag = _find(text, "<is", start, end)
        if open_tag < 0:
            return None
        close = _find(text, "</is>", open_tag, end)
        if close < 0:
            return None  # <is/>: an empty string
        return cell_text(_runs_text(text[_find_char(text, ">", open_tag, end) + 1:close]))
    open_tag = _find(text, "<v", start, end)
    if open_tag < 0 or not _tag_follows(text, open_tag + 2):
        return None
    open_end = _find_char(text, ">", open_tag, end)
    if open_end < 0 or text[open_end - 1] == "/":
        return None  # <v/>
    close = _find(text, "</v>", open_end, end)
    if close < 0:
        raise UnsupportedXlsx("unclosed value")
    if close == open_end + 1:
        return None  # <v></v>
    if kind == "s":
        return shared_text[_number_at(text, open_end + 1, close)]
    raw = text[open_end + 1:close]
    if kind == "n":
        dated = style in date_styles
        if not dated and _canonical_integer(raw):
            return raw
        if not dated and _short_decimal(raw):
            return raw
        if dated and to_date is None:
            found = dates.get(raw)  # dates repeat: each distinct serial is converted once per sheet
            if found is not None:
                return found
        number = float(raw) if ("." in raw or "E" in raw or "e" in raw) else int(raw)
        if not dated:
            return cell_text(number)
        try:
            if to_date is not None:
                return cell_text(to_date(number, style in timedelta_styles))
            found = cell_text(excel_date(number, True)) if style in timedelta_styles else excel_date_text(number)
        except (OverflowError, ValueError):
            found = "#VALUE!"
        if len(dates) < 100000:
            dates[raw] = found
        return found
    if kind == "b":
        return "true" if int(raw) else "false"
    if kind == "str" or kind == "e":
        return cell_text(_xml_text(raw))
    raise UnsupportedXlsx("cell type " + kind)


def xlsx_sheet_rows(text, shared, date_styles, timedelta_styles, to_date, max_rows) -> list:
    """The rows of a worksheet part as lists of text cells (None for empty): the values openpyxl reads, through
    cell_text. Attributes are read in one pass over each <c> tag. Stops after max_rows rows. to_date: None for the
    1900 date system, else a function(serial, as_timedelta)."""
    if "<![CDATA[" in text or not _root_is(text, "worksheet"):
        raise UnsupportedXlsx("prefixed or unusual worksheet")
    data_start = _find(text, "<sheetData", 0, len(text))
    if data_start < 0:
        raise UnsupportedXlsx("no sheet data")
    data_end = _find(text, "</sheetData>", data_start, len(text))
    if data_end < 0:
        return []  # <sheetData/>: an empty sheet
    shared_text = [cell_text(item) for item in shared]
    dates = {}
    rows = []
    position = data_start
    while True:
        row_start = _find(text, "<row", position, data_end)
        if row_start < 0:
            break
        if not _tag_follows(text, row_start + 4):
            position = row_start + 4
            continue
        tag_end = _find_char(text, ">", row_start, data_end)
        if tag_end < 0:
            raise UnsupportedXlsx("broken row")
        if text[tag_end - 1] == "/":  # <row/>
            rows.append([])
            position = tag_end + 1
            continue
        row_end = _find(text, "</row>", tag_end, data_end)
        if row_end < 0:
            raise UnsupportedXlsx("unclosed row")
        cells = []
        column = -1
        cursor = tag_end + 1
        while True:
            cell_start = _find(text, "<c", cursor, row_end)
            if cell_start < 0:
                break
            if not _tag_follows(text, cell_start + 2):
                cursor = cell_start + 2
                continue
            cell_tag_end = _find_char(text, ">", cell_start, row_end)
            if cell_tag_end < 0:
                raise UnsupportedXlsx("broken cell")
            column += 1  # a cell without r follows the previous one
            style = 0
            kind = "n"
            at = cell_start + 2
            while at < cell_tag_end:  # attributes: name="value" pairs
                if _space(text[at]) or text[at] == "/":
                    at += 1
                    continue
                name_start = at
                while at < cell_tag_end and text[at] != "=" and not _space(text[at]):
                    at += 1
                name_end = at
                while at < cell_tag_end and (_space(text[at]) or text[at] == "="):
                    at += 1
                if at >= cell_tag_end:
                    raise UnsupportedXlsx("broken attribute")
                if text[at] == '"':
                    value_end = _find_char(text, '"', at + 1, cell_tag_end)
                elif text[at] == "'":
                    value_end = _find_char(text, "'", at + 1, cell_tag_end)
                else:
                    raise UnsupportedXlsx("unquoted attribute")
                if value_end < 0:
                    raise UnsupportedXlsx("unclosed attribute")
                if name_end - name_start == 1:
                    name = text[name_start]
                    if name == "r":
                        column = _column_at(text, at + 1, value_end)
                    elif name == "s":
                        style = _number_at(text, at + 1, value_end)
                    elif name == "t":
                        kind = text[at + 1:value_end]
                at = value_end + 1
            if text[cell_tag_end - 1] == "/":
                value = None
                cursor = cell_tag_end + 1
            else:
                cell_end = _find(text, "</c>", cell_tag_end, row_end)
                if cell_end < 0:
                    raise UnsupportedXlsx("unclosed cell")
                value = _cell_text_at(text, cell_tag_end + 1, cell_end, kind, style, shared_text, date_styles, timedelta_styles,
                                      to_date, dates)
                cursor = cell_end + 4
            while len(cells) <= column:
                cells.append(None)
            cells[column] = value
        rows.append(cells)
        if len(rows) > max_rows:
            break
        position = row_end + 6
    return rows


# ---------------------------------------------------------------- XLSX writing (the XML of sheet rows)

_XML_ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def xml_escape(text) -> str:
    if "&" in text or "<" in text or ">" in text or '"' in text:
        text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    if not text.isascii() or not text.isprintable():
        text = _XML_ILLEGAL.sub("", text)  # characters XML cannot hold
    return text


def column_letter(index) -> str:
    """Excel column letters of a zero-based index: 0 -> A, 27 -> AB."""
    letters = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def excel_serial(value):
    """Days since 1899-12-30 as Excel stores dates (with Excel's 1900 leap-year quirk, like openpyxl)."""
    if isinstance(value, datetime):
        days = (value - _EXCEL_EPOCH).days
        fraction = (value.hour * 3600 + value.minute * 60 + value.second + value.microsecond / 1e6) / 86400
    else:
        days = (value - _EXCEL_EPOCH_DAY).days
        fraction = 0
    if 0 < days <= 60:
        days -= 1
    return days + fraction if fraction else days


def _number_text(value) -> str:
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return repr(value)
    return str(value)


def cell_xml(reference, value, style) -> str:
    """One <c> element: text inline (never a formula), numbers and booleans as values, dates as serial numbers."""
    style_attribute = f' s="{style}"' if style else ""
    if value is None or (isinstance(value, str) and not value):
        return f'<c r="{reference}"{style_attribute}/>' if style else ""
    if isinstance(value, str):
        space = ' xml:space="preserve"' if value[0] == " " or value[-1] == " " or "\n" in value or "\t" in value else ""
        return f'<c r="{reference}"{style_attribute} t="inlineStr"><is><t{space}>{xml_escape(value)}</t></is></c>'
    if isinstance(value, bool):
        return f'<c r="{reference}"{style_attribute} t="b"><v>{1 if value else 0}</v></c>'
    if isinstance(value, (datetime, date)):
        return f'<c r="{reference}"{style_attribute}><v>{_number_text(excel_serial(value))}</v></c>'
    if isinstance(value, Decimal):
        value = float(value)
    number = _number_text(value)
    if not number:
        return f'<c r="{reference}"{style_attribute}/>' if style else ""
    return f'<c r="{reference}"{style_attribute}><v>{number}</v></c>'


def rows_xml(rows, first_row) -> str:
    """<row> elements for rows of (value, style) cells, starting at sheet row `first_row`."""
    parts = []
    letters = []
    number = first_row
    for row in rows:
        while len(letters) < len(row):
            letters.append(column_letter(len(letters)))
        cells = []
        index = 0
        for value, style in row:
            cells.append(cell_xml(f"{letters[index]}{number}", value, style))
            index += 1
        parts.append(f'<row r="{number}">{"".join(cells)}</row>')
        number += 1
    return "".join(parts)


def _number_as_is(kind, text):
    """Whether a valid whole number (kind 1) or number (kind 2) cell would be written exactly as its text: a canonical
    integer (a number cell: at most 15 digits, exact as a double), or a short decimal (repr of its float is the text)."""
    if _canonical_integer(text):
        return kind == 1 or len(text) <= 15
    return kind == 2 and _short_decimal(text)


def sheet_rows_xml(spec, rows, problems, first_row, styles) -> tuple:
    """The data rows of the sheet download: valid cells typed (numbers, dates), a cell that breaks a rule as its text
    on the problem style. rows: cells dicts; problems: their problems (validate_rows); styles: (problem, date,
    date and time). Returns (xml, notes) with notes = [(cell reference, problem code, row, column)], zero-based."""
    problem_style, date_style, datetime_style = styles
    letters = [column_letter(index) for index in range(len(spec))]
    parts = []
    notes = []
    date_serials = {}  # dates repeat: each distinct text is parsed once
    datetime_serials = {}
    number = first_row
    position = 0
    for cells in rows:
        found = problems[position]
        row_cells = []
        index = 0
        for key, kind, required, nullable, code in spec:
            reference = f"{letters[index]}{number}"
            index += 1
            text = cells.get(key)
            problem = found.get(key) if found else None
            if problem is not None:
                row_cells.append(cell_xml(reference, text if text else None, problem_style))
                notes.append((reference, problem, number - 1, index - 1))
            elif not is_blank(text):
                if kind == 0:
                    row_cells.append(cell_xml(reference, text if isinstance(text, str) else str(text), 0))
                elif (kind == 1 or kind == 2) and isinstance(text, str) and _number_as_is(kind, text):
                    row_cells.append(f'<c r="{reference}"><v>{text}</v></c>')  # what parsing would write anyway
                elif kind == 3 or kind == 4:
                    serials = date_serials if kind == 3 else datetime_serials
                    serial = serials.get(text)
                    if serial is None:
                        serial = _number_text(excel_serial(parse_value(kind, text)))
                        if len(serials) < 100000:
                            serials[text] = serial
                    row_cells.append(f'<c r="{reference}" s="{date_style if kind == 3 else datetime_style}"><v>{serial}</v></c>')
                else:
                    row_cells.append(cell_xml(reference, parse_value(kind, text), 0))
        parts.append(f'<row r="{number}">{"".join(row_cells)}</row>')
        number += 1
        position += 1
    return "".join(parts), notes


_VML_HEAD = ('<xml xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office" '
             'xmlns:x="urn:schemas-microsoft-com:office:excel"><o:shapelayout v:ext="edit"><o:idmap v:ext="edit" data="{blocks}"/>'
             '</o:shapelayout><v:shapetype id="_x0000_t202" coordsize="21600,21600" o:spt="202" path="m,l,21600r21600,l21600,xe">'
             '<v:stroke joinstyle="miter"/><v:path gradientshapeok="t" o:connecttype="rect"/></v:shapetype>')
_VML_SHAPE = ('<v:shape id="_x0000_s{id:04d}" type="#_x0000_t202" style="position:absolute; margin-left:59.25pt;margin-top:1.5pt;'
              'width:144px;height:79px;z-index:1;visibility:hidden" fillcolor="#ffffe1" o:insetmode="auto"><v:fill color2="#ffffe1"/>'
              '<v:shadow color="black" obscured="t"/><v:path o:connecttype="none"/><v:textbox style="mso-direction-alt:auto">'
              '<div style="text-align:left"/></v:textbox><x:ClientData ObjectType="Note"><x:MoveWithCells/><x:SizeWithCells/>'
              '<x:AutoFill>False</x:AutoFill><x:Row>{row}</x:Row><x:Column>{column}</x:Column></x:ClientData></v:shape>')


def notes_xml(notes, labels, author) -> tuple:
    """The comments part and its VML drawing (Excel shows a note only with both) for notes from sheet_rows_xml;
    labels: {problem code: note text}."""
    texts = {}
    comments = []
    shapes = []
    shape_id = 1026
    for reference, problem, row, column in notes:
        text = texts.get(problem)
        if text is None:
            text = xml_escape(str(labels.get(problem, problem)))
            texts[problem] = text
        comments.append(f'<comment ref="{reference}" authorId="0"><text><t>{text}</t></text></comment>')
        shapes.append(_VML_SHAPE.format(id=shape_id, row=row, column=column))
        shape_id += 1
    blocks = ",".join([str(block) for block in range(1, (shape_id - 1) // 1024 + 1)])  # shape id blocks in use
    comments_part = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                     '<comments xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><authors>'
                     f'<author>{xml_escape(author)}</author></authors><commentList>{"".join(comments)}</commentList></comments>')
    return comments_part, _VML_HEAD.format(blocks=blocks) + "".join(shapes) + "</xml>"


# ---------------------------------------------------------------- Calc

def norm(value) -> str:
    """Matching key: Arabic digits to ASCII, spaces collapsed, case folded."""
    text = value if isinstance(value, str) else str(value)
    if not text.isascii():
        text = text.translate(DIGITS)
    return " ".join(text.split()).casefold()


def _amount(key, cells):
    if not key:
        return None
    value = cells.get(key)
    return None if is_blank(value) else parse_decimal(value)


def _sale(number, cells, spec, rules, indexes, product_of, settings, matched, dated):
    """A row as a sale tuple, or the reason Calc leaves it out. matched (one dict per rule) and dated cache the
    variants of each distinct value and each distinct date text: they repeat from row to row."""
    if row_problems(spec, cells):
        return "invalid_row"
    candidates = None
    position = 0
    for key, attribute in rules:
        value = cells.get(key)
        seen = matched[position]
        position += 1
        found = seen.get(value) if isinstance(value, str) else None
        if found is None:
            found = _EMPTY if is_blank(value) else indexes[attribute].get(norm(value), _EMPTY)
            if isinstance(value, str):
                seen[value] = found
        candidates = set(found) if candidates is None else candidates & found  # a copy, as before: same set order
        if not candidates:
            return "unmatched"
    if not candidates:
        return "unmatched"
    products = {product_of[prop] for prop in candidates}
    if len(products) > 1:
        return "ambiguous"
    quantity_key, revenue_key, revenue_unit, fees_key, file_cost, cost_key, cost_unit, date_key = settings
    try:
        quantity = _amount(quantity_key, cells) if quantity_key else _ONE
        if quantity is None:
            raise ValueError
    except (ValueError, ArithmeticError):
        return "bad_quantity"
    try:
        price = _amount(revenue_key, cells)
        if price is None:
            raise ValueError
        revenue = price * quantity if revenue_unit else price
        fees = abs(_amount(fees_key, cells) or _ZERO)
    except (ValueError, ArithmeticError):
        return "bad_revenue"
    cost = None
    if file_cost:
        try:
            amount = _amount(cost_key, cells)
            if amount is None:
                raise ValueError
            cost = amount * quantity if cost_unit else amount
        except (ValueError, ArithmeticError):
            return "missing_cost"
    when = _LATEST
    if date_key:
        text = cells.get(date_key)
        if not is_blank(text):
            when = dated.get(text) if isinstance(text, str) else None
            if when is None:
                try:
                    when = parse_datetime(text)
                except ValueError:
                    when = _LATEST
                if isinstance(text, str):
                    dated[text] = when
    return ((when, number), number, products.pop(), candidates, quantity, revenue, fees, cost)


def collect_sales(rows, spec, rules, indexes, product_of, settings, max_listed) -> tuple:
    """The rows Calc uses and those it leaves out, in sheet order.
    rows: cells dicts; rules: [(column id, attribute)]; indexes: {attribute: {matching key: variant ids}};
    product_of: {variant id: product id}; settings: (quantity, revenue, revenue per unit, fees, cost from the file,
    cost, cost per unit, date) column ids and flags. Returns (sales, excluded, counts); a sale is
    ((date, number), number, product id, variant ids, quantity, revenue, fees, file cost or None)."""
    sales = []
    excluded = []
    counts = {}
    matched = [{} for _ in rules]
    dated = {}
    number = 0
    for cells in rows:
        number += 1
        sale = _sale(number, cells if cells is not None else {}, spec, rules, indexes, product_of, settings, matched, dated)
        if isinstance(sale, str):
            counts[sale] = counts.get(sale, 0) + 1
            if len(excluded) < max_listed:
                excluded.append({"number": number, "reason": sale})
        else:
            sales.append(sale)
    return sales, excluded, counts


def cost_sales(sales, totals, lots, fallback_price, last_price) -> None:
    """Adds each sale (in the order given) to its product's totals. Cost from the file, or from the variants' stock
    rows oldest first; units beyond the recorded stock use the last price taken for the product (else
    fallback_price(product id, variant ids)) and count as estimated; a return (negative quantity) uses the product's
    average cost so far. lots: {variant id: deque of [units left, unit price, received at]}."""
    for sale in sales:
        product_id = sale[2]
        props = sale[3]
        quantity = sale[4]
        item = totals[product_id]
        item["rows"] += 1
        item["units"] += quantity
        item["revenue"] += sale[5]
        item["fees"] += sale[6]
        item["props"].update(props)
        if sale[7] is not None:
            item["cost"] += sale[7]
            continue
        cost = _ZERO
        if quantity > 0:
            left = quantity
            while left > 0:
                oldest = None
                oldest_time = None
                for prop in props:
                    queue = lots.get(prop)
                    if queue:
                        received = queue[0][2]
                        if oldest is None or received < oldest_time:
                            oldest = prop
                            oldest_time = received
                if oldest is None:
                    price = last_price.get(product_id) or fallback_price(product_id, props)
                    cost += left * price
                    item["estimated"] += left
                    break
                queue = lots[oldest]
                lot = queue[0]
                taken = lot[0] if lot[0] < left else left  # min(left, units left), as min() picks
                cost += taken * lot[1]
                last_price[product_id] = lot[1]
                lot[0] -= taken
                left -= taken
                if lot[0] <= 0:
                    queue.popleft()
            item["consumed_units"] += quantity
            item["consumed_cost"] += cost
        elif quantity < 0:
            if item["consumed_units"]:
                average = item["consumed_cost"] / item["consumed_units"]
            else:
                average = last_price.get(product_id) or fallback_price(product_id, props)
            cost = quantity * average
        item["cost"] += cost
