# cython: boundscheck=True, wraparound=True
# ruff: noqa: F821  (_find and _find_char are bound through globals(), see the constants)
"""Accounting hot paths (Cython-compiled when built, see the package docstring; C types in accounting.pxd).

Everything that runs once per cell or per row of a sheet lives here, so it is compiled:

* values: parsing text by column type, with fast paths for plain numbers and ISO / day-first dates; dates with a
  month name and a time zone, as marketplace reports write them, become local time;
* rules: the problem of each cell (required / nullable / type) for many rows at once;
* upload: Excel/CSV values -> text cells, dropping empty rows, finding the header under a report's notes, and the cells
  of each new row with defaults;
* XLSX reading: a direct scan of the sheet and shared-string XML (same values as openpyxl, checked in tests);
* XLSX writing: the XML of sheet rows (typed numbers and dates, text never as a formula, cell notes);
* Calc: matching rows to products, what a row is (sale, return, fee, bank transfer), its amounts, and the cost of its
  units: the typed purchase price, else stock rows oldest first.

Bounds and negative-index checks stay on (header line): this code reads uploaded files.
The pure-Python source is the reference: tests/test_speedups.py checks the compiled module gives identical results.
"""
from __future__ import annotations

import json
import math
import os
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from json.encoder import encode_basestring as _json_string  # the C string escaper of the json module

MAX_CELL_LENGTH = 2000
HEADER_WINDOW = 50  # the header of a file is one of its first rows (notes can stand above it)
KINDS = {"string": 0, "integer": 1, "decimal": 2, "date": 3, "datetime": 4, "boolean": 5}
DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")
_THOUSANDS = re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$")
_NUMBER_JUNK = re.compile(r"[^\d.,+-]")
_ANY_DIGIT = re.compile(r"\d")
_ISO_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]")
_TRUE = frozenset({"true", "yes", "y", "1", "نعم", "صح", "اه", "آه"})
_FALSE = frozenset({"false", "no", "n", "0", "لا", "خطأ", "خطا"})
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d", "%d/%m/%y")  # month names: _written_moment
_TIME_FORMATS = ("%H:%M:%S", "%H:%M", "%I:%M %p", "%I:%M:%S %p")
_MONTHS = {name: number for number, names in enumerate((
    ("jan", "january", "يناير"), ("feb", "february", "فبراير"), ("mar", "march", "مارس"), ("apr", "april", "أبريل", "ابريل", "إبريل"),
    ("may", "مايو"), ("jun", "june", "يونيو", "يونيه"), ("jul", "july", "يوليو", "يوليه"), ("aug", "august", "أغسطس", "اغسطس"),
    ("sep", "sept", "september", "سبتمبر"), ("oct", "october", "أكتوبر", "اكتوبر"), ("nov", "november", "نوفمبر"),
    ("dec", "december", "ديسمبر")), start=1) for name in names}
_HALVES = {"am": 0, "a.m.": 0, "ص": 0, "pm": 12, "p.m.": 12, "م": 12}
_ZONES = {"utc": 0, "gmt": 0, "z": 0, "eet": 120, "eest": 180, "pst": -480, "pdt": -420}  # minutes ahead of UTC
_OFFSET = re.compile(r"^(?:utc|gmt)?([+-])(\d{1,2})(?::?(\d{2}))?$")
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
_UTC = timezone.utc
_LOCAL_ZONE = None  # set_zone(): times that come with a time zone are given in this one (UTC while it is None)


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


def set_zone(zone) -> None:
    """The time zone of the business (a tzinfo): what a time written with its own zone is turned into."""
    global _LOCAL_ZONE
    _LOCAL_ZONE = zone


def _local(moment):
    """A date and time with a zone as local time, without the zone."""
    try:
        return moment.astimezone(_UTC if _LOCAL_ZONE is None else _LOCAL_ZONE).replace(tzinfo=None)
    except OverflowError as exc:
        raise ValueError("not a date and time") from exc


def _zone_minutes(text):
    """How far a zone is ahead of UTC, in minutes: UTC, GMT+2, +02:00, EET, PDT. ValueError for any other word."""
    name = text.casefold()
    known = _ZONES.get(name)
    if known is not None:
        return known
    match = _OFFSET.match(name)
    if match is None:
        raise ValueError("not a date and time")
    minutes = int(match.group(2)) * 60 + int(match.group(3) or 0)
    if minutes > 14 * 60:
        raise ValueError("not a date and time")
    return -minutes if match.group(1) == "-" else minutes


def _written_moment(value):
    """A date with a month name, as marketplace reports write it: "31 Oct 2026 10:02:03 PM UTC", "Oct 31, 2026", "١ نوفمبر ٢٠٢٦".
    The clock, AM/PM and the zone may be missing. (date and time, whether it had a zone); with a zone it is local time.
    None when the text has no month name in that place; ValueError when it has one and the rest makes no sense."""
    parts = value.replace(",", " ").split()
    if len(parts) < 3:
        return None
    month = _MONTHS.get(parts[1].casefold().rstrip("."))
    day = parts[0]
    if month is None:
        month = _MONTHS.get(parts[0].casefold().rstrip("."))
        day = parts[1]
        if month is None:
            return None
    year = parts[2]
    if len(day) > 2 or len(year) != 4 or not _digits(day, 0, len(day)) or not _digits(year, 0, 4):
        raise ValueError("not a date")
    hour = minute = second = 0
    position = 3
    if position < len(parts) and ":" in parts[position]:
        clock = parts[position].split(":")
        if len(clock) > 3 or any(len(item) > 2 or not _digits(item, 0, len(item)) for item in clock):
            raise ValueError("not a date and time")
        hour = int(clock[0])
        minute = int(clock[1])
        second = int(clock[2]) if len(clock) == 3 else 0
        position += 1
        half = _HALVES.get(parts[position].casefold()) if position < len(parts) else None
        if half is not None:
            if hour < 1 or hour > 12:
                raise ValueError("not a date and time")
            hour = hour % 12 + half
            position += 1
    moment = datetime(int(year), month, int(day), hour, minute, second)
    if position == len(parts):
        return moment, False
    if position != len(parts) - 1 or position == 3:  # words after the zone, or a zone without a time
        raise ValueError("not a date and time")
    return _local(moment.replace(tzinfo=timezone(timedelta(minutes=_zone_minutes(parts[position]))))), True


def _moment(value):
    """(date and time, whether it had a zone) of ISO text or of a date with a month name; None for any other text."""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return _written_moment(value)
    if parsed.tzinfo is None:
        return parsed, False
    return _local(parsed), True


def stored_date(kind, text):
    """A date (kind 3) or date-and-time (kind 4) cell of a file as the sheet keeps it: one written with its time zone
    becomes local time ("31 Oct 2026 10:02:03 PM UTC" -> "2026-11-01 00:02:03"), anything else stays as it is."""
    try:
        found = _moment(clean(text))
    except ValueError:
        return text
    if found is None or not found[1]:
        return text
    moment = found[0]
    return moment.date().isoformat() if kind == 3 else moment.replace(microsecond=0).isoformat(" ")


def parse_date(text) -> date:
    value = clean(text)
    if len(value) > 10 and _ISO_PREFIX.match(value):
        try:
            found = _moment(value)
        except ValueError:
            found = None
        if found is not None and found[1]:
            return found[0].date()  # with its time zone: the local day
        value = value[:10]  # a datetime given for a date column: its date
    day = _fast_date(value)
    if day is not None:
        return day
    found = _written_moment(value)
    if found is not None:
        return found[0].date()
    value = value.replace(",", "")
    for pattern in _DATE_FORMATS:
        try:
            return datetime.strptime(value, pattern).date()
        except ValueError:
            continue
    raise ValueError("not a date")


def parse_datetime(text) -> datetime:
    value = clean(text)
    found = _moment(value)
    if found is not None:
        return found[0]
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


def name_key(name) -> str:
    """Column names are compared without case and extra spaces."""
    return " ".join(name.split()).casefold()


def _has_letter(text):
    for character in text:
        if character.isalpha():
            return True
    return False


def header_row(rows, names) -> int:
    """Which of the first rows (text cells, no empty rows) holds the column names. A report can start with notes: a
    title, "All amounts in local currency", definitions. names: the keys (name_key) of the columns the sheet knows.

    * The row with most of those names, when it has at least half of them or three.
    * Else the first row, unless it is mostly empty beside the rows under it (a line of notes): then the first row that
      fills at least half of the widest one with names only (every cell has a letter, none is repeated)."""
    limit = min(len(rows), HEADER_WINDOW)
    if names:
        best = 0
        most = 0
        for index in range(limit):
            count = len({name_key(cell) for cell in rows[index] if cell is not None} & names)
            if count > most:
                best = index
                most = count
        if most and (most * 2 >= len(names) or most >= 3):
            return best
    filled = [sum([1 for cell in rows[index] if cell is not None]) for index in range(limit)]
    widest = max(filled) if filled else 0
    if not filled or filled[0] * 2 >= widest:
        return 0
    for index in range(1, limit):
        if filled[index] * 2 < widest:
            continue
        cells = [name_key(cell) for cell in rows[index] if cell is not None]
        if len(set(cells)) == len(cells) and all([_has_letter(cell) for cell in cells]):
            return index
    return 0


def shape_rows(raw_rows, already_text=False, names=None) -> tuple:
    """Text cells; empty rows dropped, and the notes above the header (see header_row; names: the column names to look
    for); trailing empty columns removed; every row padded to the same width.
    Returns (header, body, width); header is None when every row is empty."""
    rows = []
    for raw in raw_rows:
        row = list(raw) if already_text else [cell_text(value) for value in raw]
        last = len(row) - 1
        while last >= 0 and row[last] is None:
            last -= 1
        if last >= 0:  # else: an empty row
            del row[last + 1:]
            rows.append(row)
    if not rows:
        return None, [], 0
    first = header_row(rows, names)
    if first:
        del rows[:first]
    width = 0
    for row in rows:
        if len(row) > width:
            width = len(row)
    for row in rows:
        size = len(row)
        if size < width:
            row.extend([None] * (width - size))
    return rows[0], rows[1:], width


def build_cells(body, present, defaults, dated=()) -> list:
    """The cells of each new row: the file's values for the template columns it has ("" for an empty cell), then
    the defaults in empty cells. present: [(column id, file index)]; defaults: [(column id, text)]; dated: [(column id,
    kind)] of the date columns, whose times written with a zone are kept in local time (stored_date)."""
    result = []
    known = {}  # dates repeat: each distinct text is read once
    for values in body:
        cells = {}
        for key, index in present:
            value = values[index]
            cells[key] = value if value else ""
        for key, kind in dated:
            value = cells.get(key)
            if value:
                text = known.get((kind, value))
                if text is None:
                    text = stored_date(kind, value)
                    known[(kind, value)] = text
                cells[key] = text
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

# What a file's type column says a row is; 0: no type column, or an empty cell.
_SALE, _RETURN, _TRANSFER, _OTHER = 1, 2, 3, 4
_KINDS = {
    "order": _SALE, "orders": _SALE, "order payment": _SALE, "sale": _SALE, "sales": _SALE, "طلب": _SALE, "بيع": _SALE, "مبيعات": _SALE,
    "refund": _RETURN, "refunds": _RETURN, "refunded": _RETURN, "return": _RETURN, "returns": _RETURN, "returned": _RETURN,
    "مرتجع": _RETURN, "مرتجعات": _RETURN, "استرجاع": _RETURN, "استرداد": _RETURN, "رد الأموال": _RETURN, "استرداد الأموال": _RETURN,
    "transfer": _TRANSFER, "transfers": _TRANSFER, "payout": _TRANSFER, "disbursement": _TRANSFER, "تحويل": _TRANSFER,
}
_TO_BANK = re.compile(r"^to (your )?(bank )?account ending\b", re.I)  # how Amazon describes a transfer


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


def _kind(key, label_key, cells):
    """What the row is (see _KINDS). A transfer to the bank is also recognised by its description."""
    if label_key:
        label = cells.get(label_key)
        if isinstance(label, str) and _TO_BANK.match(label):
            return _TRANSFER
    value = cells.get(key) if key else None
    if is_blank(value):
        return 0
    return _KINDS.get(norm(value), _OTHER)


def _when(key, cells, dated):
    """The row's date and time, _LATEST without one. dated caches each distinct text: they repeat from row to row."""
    text = cells.get(key) if key else None
    if is_blank(text):
        return _LATEST
    when = dated.get(text)
    if when is None:
        try:
            when = parse_datetime(text)
        except ValueError:
            when = _LATEST
        dated[text] = when
    return when


def _match(cells, rules, indexes, matched):
    """The variants that match every rule (an empty set: none). matched caches the variants of each distinct value,
    one dict per rule."""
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
            return _EMPTY
    return _EMPTY if candidates is None else candidates


def _amounts(cells, kind, settings, parts):
    """(units, revenue, fees, cost from the file or None) of a row, or why they cannot be read: bad_quantity,
    bad_revenue or missing_cost. parts gets what each fees column took (together: the fees).

    * Fees: signed columns count as the file has them (-29.64 is taken, 6.67 is given back); otherwise every amount is
      a deduction, whatever its sign.
    * A return gives its units and its price back, whatever their signs in the file; so does a line total below zero.
    * A row without a sales amount that is not a sale (an adjustment, a storage fee) counts its fees and no units."""
    quantity_key, revenue_key, revenue_unit, fee_keys, signed, file_cost, cost_key, cost_unit = settings
    del parts[:]
    try:
        quantity = _amount(quantity_key, cells) if quantity_key else _ONE
    except (ValueError, ArithmeticError):
        return "bad_quantity"
    fees = _ZERO
    try:
        price = _amount(revenue_key, cells)
        for key in fee_keys:
            amount = _amount(key, cells) or _ZERO
            amount = -amount if signed else abs(amount)
            parts.append(amount)
            fees += amount
    except (ValueError, ArithmeticError):
        return "bad_revenue"
    if not price and (kind == _OTHER or (signed and kind != _SALE)):
        units = _ZERO
        revenue = _ZERO
    else:
        if quantity is None:
            return "bad_quantity"
        if price is None:
            return "bad_revenue"
        units = quantity
        revenue = price * quantity if revenue_unit else price
        if kind == _RETURN:
            units = -abs(units)
            revenue = -abs(revenue)
        elif not revenue_unit and revenue < 0 and units > 0:
            units = -units
    if not file_cost:
        return units, revenue, fees, None
    try:
        amount = _amount(cost_key, cells)
    except (ValueError, ArithmeticError):
        return "missing_cost"
    if not units and not revenue:
        return units, revenue, fees, amount or _ZERO
    if amount is None:
        return "missing_cost"
    if cost_unit:
        return units, revenue, fees, amount * units
    return units, revenue, fees, -abs(amount) if units < 0 else amount


def collect_sales(rows, spec, rules, indexes, product_of, settings, period, max_listed) -> dict:
    """What Calc takes from the sheet, in sheet order.
    rows: cells dicts; rules: [(column id, attribute)]; indexes: {attribute: {matching key: variant ids}}; product_of:
    {variant id: product id}; settings: the column ids and flags (quantity, revenue, revenue per unit, (fees …), fees as
    signed, cost from the file, cost, cost per unit, date, type, total, label, the column that names the item - the
    SKU); period: None for every row, or the first moment of the period and the first one after it.

    sales: ((date, number), number, product id, variant ids, units, revenue, fees, file cost or None, matched text,
      whether it is in the period) - the sales outside the period only take their units from the oldest stock;
    excluded: the first max_listed rows left out [{number, reason}], and counts: {reason: rows}: invalid_row, unmatched
    (its SKU is no product's), no_item (it has no SKU), ambiguous, no_date, or why its amounts cannot be read (_amounts);
    months: {(year, month): rows}; fees: what each fees column took from the sales of the period (below zero: gave back);
    file_total: the total column's sum for the same rows;
    unlinked: {key: [matched text, label, rows, units, revenue, fees]} of the rows that match no product;
    charges: {label: [rows, fees]} of the rows with fees but no product and no sale (advertising, storage, subscription);
    transfers: [rows, amount] sent to the bank: neither a sale nor a cost."""
    (quantity_key, revenue_key, revenue_unit, fee_keys, signed, file_cost, cost_key, cost_unit,
     date_key, type_key, total_key, label_key, item_key) = settings
    amount_settings = (quantity_key, revenue_key, revenue_unit, fee_keys, signed, file_cost, cost_key, cost_unit)
    sales = []
    excluded = []
    counts = {}
    months = {}
    fee_sums = [_ZERO for _ in fee_keys]
    file_total = _ZERO
    unlinked = {}
    charges = {}
    transfers = [0, _ZERO]
    matched = [{} for _ in rules]
    dated = {}
    parts = []
    number = 0
    for cells in rows:
        number += 1
        if cells is None:
            cells = {}
        when = _when(date_key, cells, dated)
        has_date = when is not _LATEST
        if has_date:
            month = (when.year, when.month)
            months[month] = months.get(month, 0) + 1
        inside = period is None or (has_date and period[0] <= when < period[1])
        reason = None
        if row_problems(spec, cells):
            reason = "invalid_row"
        else:
            kind = _kind(type_key, label_key, cells)
            amounts = _amounts(cells, kind, amount_settings, parts)
            if kind == _TRANSFER:
                if inside:
                    try:
                        moved = _amount(total_key, cells)
                    except (ValueError, ArithmeticError):
                        moved = None
                    if moved is None:
                        moved = _ZERO if isinstance(amounts, str) else amounts[1] - amounts[2]
                    transfers[0] += 1
                    transfers[1] += moved
                continue
            candidates = _match(cells, rules, indexes, matched)
            if not candidates:
                value = cells.get(item_key) if item_key else None
                label = cells.get(label_key) if label_key else None
                if is_blank(value) and (signed or kind == _OTHER) and not isinstance(amounts, str) and not amounts[0] and not amounts[1]:
                    if inside:  # an account charge: no product, no sale
                        text = label if not is_blank(label) else cells.get(type_key) if type_key else None
                        text = "" if is_blank(text) else text
                        entry = charges.get(text)
                        if entry is None:
                            entry = charges[text] = [0, _ZERO]
                        entry[0] += 1
                        entry[1] += amounts[2]
                    if inside or has_date:
                        continue
                    reason = "no_date"
                elif is_blank(value):
                    reason = "no_item"
                else:
                    reason = "unmatched"
                    if inside:
                        key = norm(value)
                        entry = unlinked.get(key)
                        if entry is None:
                            entry = unlinked[key] = [value, "", 0, _ZERO, _ZERO, _ZERO]
                        if not entry[1] and not is_blank(label):
                            entry[1] = label
                        entry[2] += 1
                        if not isinstance(amounts, str):
                            entry[3] += amounts[0]
                            entry[4] += amounts[1]
                            entry[5] += amounts[2]
            else:
                products = {product_of[prop] for prop in candidates}
                if len(products) > 1:
                    reason = "ambiguous"
                elif isinstance(amounts, str):
                    reason = amounts
                elif inside or has_date:
                    sales.append(((when, number), number, products.pop(), candidates, amounts[0], amounts[1], amounts[2], amounts[3],
                                  cells.get(item_key), inside))
                    if inside:
                        for index in range(len(parts)):
                            fee_sums[index] += parts[index]
                        try:
                            file_total += _amount(total_key, cells) or _ZERO
                        except (ValueError, ArithmeticError):
                            pass
                    continue
                else:
                    reason = "no_date"
        if not inside and has_date:
            continue  # left out of another month
        if not inside and reason != "invalid_row":
            reason = "no_date"  # which month it belongs to is not known
        counts[reason] = counts.get(reason, 0) + 1
        if len(excluded) < max_listed:
            excluded.append({"number": number, "reason": reason})
    return {"sales": sales, "excluded": excluded, "counts": counts, "months": months, "fees": fee_sums, "file_total": file_total,
            "unlinked": unlinked, "charges": charges, "transfers": transfers}


def _oldest(props, lots):
    """The variant whose first open stock row is the oldest, None when none of them has one."""
    oldest = None
    oldest_time = None
    for prop in props:
        queue = lots.get(prop)
        if queue:
            received = queue[0][2]
            if oldest is None or received < oldest_time:
                oldest = prop
                oldest_time = received
    return oldest


def _typed_price(props, typed, when):
    """The purchase price typed for these variants that applies at that time, when they all have the same one; else None
    (their stock rows give the cost). typed: {variant id: [(first moment it applies, price or None), ...]}, oldest first."""
    found = None
    for prop in props:
        price = None
        for start, amount in typed.get(prop, ()):
            if start > when:
                break
            price = amount
        if price is None or (found is not None and price != found):
            return None
        found = price
    return found


def cost_sales(sales, lines, lots, typed, fallback_price) -> None:
    """Adds each sale (in the order given: oldest first) to its line, by (product id, variant id), or (product id, None)
    when the row matched several variants of the product. The cost of its units is the first of:
    the file's cost; the purchase price typed for the variant (_typed_price); the variants' stock rows, oldest first.
    Units beyond the recorded stock use the last price taken for the product (else fallback_price(product id, variant
    ids)) and count as estimated. A return (negative units) uses the line's average cost so far, else the price of the
    oldest stock left. Sales outside the period (their last item is false) take their units from the stock and count
    towards that average, and are not added to the line.
    lines: makes a line per key (see accounting_calc.new_line), which also keeps the typed prices it used and how many
    units were costed without one; lots: {variant id: deque of [units left, unit price, received at]}."""
    last_price = {}
    for sale in sales:
        product_id = sale[2]
        props = sale[3]
        units = sale[4]
        cost = sale[7]
        line = lines[(product_id, next(iter(props)) if len(props) == 1 else None)]
        estimated = _ZERO
        typed_price = None
        if cost is None:
            cost = _ZERO
            typed_price = _typed_price(props, typed, sale[0][0])
            if typed_price is not None:
                cost = units * typed_price
            elif units > 0:
                left = units
                while left > 0:
                    oldest = _oldest(props, lots)
                    if oldest is None:
                        price = last_price.get(product_id) or fallback_price(product_id, props)
                        cost += left * price
                        estimated = left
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
            elif units < 0:
                if line["consumed_units"]:
                    price = line["consumed_cost"] / line["consumed_units"]
                else:
                    oldest = _oldest(props, lots)
                    price = last_price.get(product_id) or (lots[oldest][0][1] if oldest is not None else fallback_price(product_id, props))
                cost = units * price
            if units > 0:
                line["consumed_units"] += units
                line["consumed_cost"] += cost
        if not sale[9]:
            continue
        line["rows"] += 1
        line["units"] += units
        line["revenue"] += sale[5]
        line["fees"] += sale[6]
        line["cost"] += cost
        line["estimated"] += estimated
        if typed_price is not None:
            line["typed"][typed_price] = None  # a dict keeps the order they came in
        else:
            line["untyped"] += abs(units)
        line["props"].update(props)
        if not is_blank(sale[8]):
            line["values"][sale[8]] = None
