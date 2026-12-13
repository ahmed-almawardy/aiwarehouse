"""Reading uploaded transaction files (CSV, XLSX) into header + rows of text, and writing the Excel downloads.

Every cell becomes text: Excel dates as 2026-12-10, date-times as 2026-12-10 14:30:00, numbers without float noise.
Downloads write typed values (numbers, dates) for valid cells, and text for the rest; text is never written as a
formula, so a cell like "=HYPERLINK(...)" from an uploaded file stays plain text.

The per-cell work is in the compiled kernel (app/speedups/accounting.py): .xlsx sheets are read by scanning their XML
(openpyxl locates the parts and reads any file the scan does not handle), and downloads are written as SpreadsheetML
directly, without building a cell object per value.
"""
from __future__ import annotations

import csv
import io
import zipfile
from datetime import datetime, timezone

from openpyxl import load_workbook
from openpyxl.packaging.manifest import Manifest
from openpyxl.reader.excel import _find_workbook_part
from openpyxl.reader.workbook import WorkbookParser
from openpyxl.styles.stylesheet import Stylesheet
from openpyxl.utils.datetime import WINDOWS_EPOCH
from openpyxl.xml.constants import SHARED_STRINGS
from openpyxl.xml.functions import fromstring

from app.services.accounting_values import MAX_CELL_LENGTH  # noqa: F401  (re-exported for callers)
from app.services.field_errors import FieldValueError
from app.speedups import accounting as kernel

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_ROWS = 50_000
MAX_COLUMNS = 200
MAX_XML_BYTES = 256 * 1024 * 1024  # a larger sheet part is streamed by openpyxl instead of read at once
_XLSX_MAGIC = b"PK\x03\x04"
cell_text = kernel.cell_text


def _file_error(message: str, reason: str) -> FieldValueError:
    return FieldValueError(message, field="file", reason=reason)


def _headers(raw: list) -> list[str]:
    names, seen = [], {}
    for index, value in enumerate(raw, start=1):
        name = (cell_text(value) or f"Column {index}")[:120]
        key = name.casefold()
        seen[key] = seen.get(key, 0) + 1
        names.append(name if seen[key] == 1 else f"{name} ({seen[key]})")
    return names


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1256"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _read_csv(data: bytes) -> list[list]:
    text = _decode(data)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return list(csv.reader(io.StringIO(text), dialect))


def _xml_part(archive: zipfile.ZipFile, path: str) -> str:
    if archive.getinfo(path).file_size > MAX_XML_BYTES:
        raise kernel.UnsupportedXlsx("large part")
    raw = archive.read(path)
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    declaration = raw[:100].split(b"?>", 1)[0].lower() if raw.startswith(b"<?xml") else b""
    if b"encoding" in declaration and b"utf-8" not in declaration:
        raise kernel.UnsupportedXlsx("not UTF-8")
    return raw.decode("utf-8")


def _scan_xlsx(data: bytes) -> list[list]:
    """The first worksheet's rows as text, read by the compiled XML scan. Parts are located as openpyxl does."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        manifest = Manifest.from_tree(fromstring(archive.read("[Content_Types].xml")))
        workbook = WorkbookParser(archive, _find_workbook_part(manifest).PartName[1:], keep_links=False)
        workbook.parse()
        if workbook.wb.epoch != WINDOWS_EPOCH:
            raise kernel.UnsupportedXlsx("1904 dates")
        files = set(archive.namelist())
        sheet_path = next((rel.target for _, rel in workbook.find_sheets()
                           if rel.target in files and "chartsheet" not in rel.Type), None)
        if sheet_path is None:
            raise kernel.UnsupportedXlsx("no worksheet")
        strings = manifest.find(SHARED_STRINGS)
        shared = kernel.xlsx_shared_strings(_xml_part(archive, strings.PartName[1:])) if strings is not None else []
        date_styles = timedelta_styles = frozenset()
        if "xl/styles.xml" in files:
            stylesheet = Stylesheet.from_tree(fromstring(archive.read("xl/styles.xml")))
            date_styles, timedelta_styles = frozenset(stylesheet.date_formats), frozenset(stylesheet.timedelta_formats)
        return kernel.xlsx_sheet_rows(_xml_part(archive, sheet_path), shared, date_styles, timedelta_styles, None, MAX_ROWS + 1)


def _openpyxl_rows(data: bytes) -> list[list]:
    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise _file_error("This Excel file could not be read. Save it as .xlsx or .csv and try again.", "file_unreadable") from exc
    try:
        sheet = book.worksheets[0]
        sheet.reset_dimensions()  # read every cell, even past a stale <dimension> (as the scan does)
        rows = []
        for row in sheet.iter_rows(values_only=True):
            rows.append(list(row))
            if len(rows) > MAX_ROWS + 1:
                break
        return rows
    finally:
        book.close()


def _read_xlsx(data: bytes) -> tuple[list[list], bool]:
    """Rows of the first worksheet and whether they are text already (the compiled scan) or cell values (openpyxl)."""
    try:
        return _scan_xlsx(data), True
    except Exception:  # anything the scan does not handle: openpyxl reads it (or reports it unreadable)
        return _openpyxl_rows(data), False


def read_table(filename: str, data: bytes) -> tuple[list[str], list[list[str | None]]]:
    """Header names and data rows (text cells) of an uploaded .csv or .xlsx file; its first non-empty row is the header."""
    if len(data) > MAX_FILE_BYTES:
        raise _file_error("The file is larger than 10 MB.", "file_too_large")
    name = (filename or "").casefold()
    if name.endswith(".xlsx") or data[:4] == _XLSX_MAGIC:
        raw_rows, as_text = _read_xlsx(data)
    elif name.endswith((".csv", ".txt")):
        raw_rows, as_text = _read_csv(data), False
    else:
        raise _file_error("Upload an .xlsx or .csv file.", "file_type")
    header, body, width = kernel.shape_rows(raw_rows, as_text)
    if header is None:
        raise _file_error("The file has no rows.", "file_empty")
    if width > MAX_COLUMNS:
        raise _file_error(f"The file has more than {MAX_COLUMNS} columns.", "file_too_wide")
    if len(body) > MAX_ROWS:
        raise _file_error(f"The file has more than {MAX_ROWS:,} rows.", "file_too_long")
    return _headers(header), body


# ---------------------------------------------------------------- downloads

_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
# Cell styles (cellXfs order): 0 plain, 1 header (bold, grey), 2 problem (red fill), 3 date, 4 date and time, 5 bold, 6 loss (red bold)
HEADER, PROBLEM, DATE, DATETIME, BOLD, LOSS = 1, 2, 3, 4, 5, 6
_STYLES = (
    _XML + f'<styleSheet xmlns="{_MAIN}">'
    '<numFmts count="2"><numFmt numFmtId="164" formatCode="yyyy-mm-dd"/><numFmt numFmtId="165" formatCode="yyyy-mm-dd hh:mm:ss"/></numFmts>'
    '<fonts count="3"><font><sz val="11"/><name val="Calibri"/><family val="2"/></font>'
    '<font><b/><sz val="11"/><name val="Calibri"/><family val="2"/></font>'
    '<font><b/><sz val="11"/><color rgb="00C5221F"/><name val="Calibri"/><family val="2"/></font></fonts>'
    '<fills count="4"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
    '<fill><patternFill patternType="solid"><fgColor rgb="00E8EAED"/><bgColor indexed="64"/></patternFill></fill>'
    '<fill><patternFill patternType="solid"><fgColor rgb="00FDE2E1"/><bgColor indexed="64"/></patternFill></fill></fills>'
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="7"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
    '<xf numFmtId="0" fontId="0" fillId="3" borderId="0" xfId="0" applyFill="1"/>'
    '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
    '<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'
)
_UNSAFE_TITLE = str.maketrans("[]:*?/\\", "       ")


def _sheet_title(title: str, used: set) -> str:
    name = ((title or "Sheet").translate(_UNSAFE_TITLE)[:31].strip(" '")) or "Sheet"
    base, count = name, 1
    while name.casefold() in used:
        count += 1
        name = f"{base[:31 - len(str(count)) - 1]} {count}"
    used.add(name.casefold())
    return name


class _Book:
    """A small .xlsx writer: sheets whose rows XML comes from the compiled kernel, column widths, a frozen header
    row, and cell notes. Every part is written as text in one pass."""

    def __init__(self, right_to_left: bool = False) -> None:
        self.sheets: list[dict] = []
        self._titles: set = set()
        self.right_to_left = right_to_left  # Arabic downloads open right to left

    def add(self, title: str, rows: str, *, row_count: int, column_count: int, widths=(), freeze: bool = False,
            notes: tuple[str, str] | None = None) -> None:
        self.sheets.append({"title": _sheet_title(title, self._titles), "rows": rows, "row_count": row_count,
                            "column_count": column_count, "widths": widths, "freeze": freeze, "notes": notes})

    def _worksheet(self, sheet: dict, first: bool) -> str:
        size = f"A1:{kernel.column_letter(max(sheet['column_count'], 1) - 1)}{max(sheet['row_count'], 1)}"
        pane = ('<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
                '<selection pane="bottomLeft" activeCell="A2" sqref="A2"/>') if sheet["freeze"] else ""
        cols = "".join(f'<col min="{index}" max="{index}" width="{width}" customWidth="1"/>'
                       for index, width in enumerate(sheet["widths"], start=1))
        selected = (' tabSelected="1"' if first else "") + (' rightToLeft="1"' if self.right_to_left else "")
        drawing = '<legacyDrawing r:id="rId2"/>' if sheet["notes"] else ""
        return (f'{_XML}<worksheet xmlns="{_MAIN}" xmlns:r="{_REL}"><dimension ref="{size}"/>'
                f'<sheetViews><sheetView{selected} workbookViewId="0">{pane}</sheetView></sheetViews>'
                f'<sheetFormatPr defaultRowHeight="15"/>{f"<cols>{cols}</cols>" if cols else ""}<sheetData>{sheet["rows"]}</sheetData>'
                f'<pageMargins left="0.75" right="0.75" top="1" bottom="1" header="0.5" footer="0.5"/>{drawing}</worksheet>')

    def save(self) -> bytes:
        overrides = [('/xl/workbook.xml', "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"),
                     ('/xl/styles.xml', "application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"),
                     ('/docProps/core.xml', "application/vnd.openxmlformats-package.core-properties+xml")]
        parts: list[tuple[str, str]] = []
        sheets_xml, workbook_rels = [], []
        for number, sheet in enumerate(self.sheets, start=1):
            parts.append((f"xl/worksheets/sheet{number}.xml", self._worksheet(sheet, number == 1)))
            overrides.append((f"/xl/worksheets/sheet{number}.xml", "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"))
            sheets_xml.append(f'<sheet name="{kernel.xml_escape(sheet["title"])}" sheetId="{number}" r:id="rId{number}"/>')
            workbook_rels.append(f'<Relationship Id="rId{number}" Type="{_REL}/worksheet" Target="worksheets/sheet{number}.xml"/>')
            if sheet["notes"]:
                comments, drawing = sheet["notes"]
                parts.append((f"xl/comments{number}.xml", comments))
                parts.append((f"xl/drawings/commentsDrawing{number}.vml", drawing))
                overrides.append((f"/xl/comments{number}.xml", "application/vnd.openxmlformats-officedocument.spreadsheetml.comments+xml"))
                parts.append((f"xl/worksheets/_rels/sheet{number}.xml.rels",
                              f'{_XML}<Relationships xmlns="{_PACKAGE_REL}">'
                              f'<Relationship Id="rId1" Type="{_REL}/comments" Target="../comments{number}.xml"/>'
                              f'<Relationship Id="rId2" Type="{_REL}/vmlDrawing" Target="../drawings/commentsDrawing{number}.vml"/>'
                              '</Relationships>'))
        workbook_rels.append(f'<Relationship Id="rId{len(self.sheets) + 1}" Type="{_REL}/styles" Target="styles.xml"/>')
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        parts += [
            ("xl/workbook.xml", f'{_XML}<workbook xmlns="{_MAIN}" xmlns:r="{_REL}"><bookViews><workbookView activeTab="0"/></bookViews>'
                                f'<sheets>{"".join(sheets_xml)}</sheets></workbook>'),
            ("xl/_rels/workbook.xml.rels", f'{_XML}<Relationships xmlns="{_PACKAGE_REL}">{"".join(workbook_rels)}</Relationships>'),
            ("xl/styles.xml", _STYLES),
            ("_rels/.rels", f'{_XML}<Relationships xmlns="{_PACKAGE_REL}">'
                            f'<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="xl/workbook.xml"/>'
                            f'<Relationship Id="rId2" Type="{_PACKAGE_REL}/metadata/core-properties" Target="docProps/core.xml"/>'
                            '</Relationships>'),
            ("docProps/core.xml", f'{_XML}<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                                  'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
                                  'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><dc:creator>AI Warehouse</dc:creator>'
                                  f'<dcterms:created xsi:type="dcterms:W3CDTF">{stamp}</dcterms:created>'
                                  f'<dcterms:modified xsi:type="dcterms:W3CDTF">{stamp}</dcterms:modified></cp:coreProperties>'),
        ]
        content_types = (f'{_XML}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                         '<Default Extension="xml" ContentType="application/xml"/>'
                         '<Default Extension="vml" ContentType="application/vnd.openxmlformats-officedocument.vmlDrawing"/>'
                         + "".join(f'<Override PartName="{name}" ContentType="{kind}"/>' for name, kind in overrides) + "</Types>")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as archive:
            archive.writestr("[Content_Types].xml", content_types)
            for name, text in parts:
                archive.writestr(name, text.encode("utf-8"))
        return buffer.getvalue()


def sheet_workbook(template_name: str, columns, rows, problem_labels: dict[str, str], right_to_left: bool = False) -> bytes:
    """The template's rows (cells dicts, sheet order) as an .xlsx file: valid cells typed, cells that break a rule
    shaded red with a note."""
    spec = kernel.compile_columns(columns)
    problems, _ = kernel.validate_rows(spec, rows)
    header = kernel.rows_xml([[(column.name, HEADER) for column in columns]], 1)
    body, notes = kernel.sheet_rows_xml(spec, rows, problems, 2, (PROBLEM, DATE, DATETIME))
    book = _Book(right_to_left)
    book.add(template_name, header + body, row_count=len(rows) + 1, column_count=len(columns), freeze=True,
             widths=[max(20 if column.data_type == "datetime" else 12, min(40, len(column.name) + 4)) for column in columns],
             notes=kernel.notes_xml(notes, problem_labels, "AI Warehouse") if notes else None)
    return book.save()


def calc_workbook(result: dict, labels: dict[str, str], right_to_left: bool = False) -> bytes:
    """The Calc result as an .xlsx file: a summary, profit or loss per product, and the rows left out."""
    book = _Book(right_to_left)
    totals = result["totals"]
    summary = [[(labels[key], BOLD), (str(result[key]), 0)] for key in ("template", "merchant", "cost_source", "generated_at")]
    summary.append([])
    for key in ("rows_used", "units", "revenue", "cost", "fees", "profit", "margin"):
        value = float(totals[key]) if totals[key] is not None else None
        summary.append([(labels[key], BOLD), (value, LOSS if key == "profit" and value < 0 else 0)])
    summary.append([])
    summary += [[(labels[key], BOLD), (result["excluded"][key], 0)] for key in ("invalid_rows", "unmatched_rows", "ambiguous_rows")]
    book.add(labels["summary"], kernel.rows_xml(summary, 1), row_count=len(summary), column_count=2, widths=(34, 22))

    keys = ("product", "brand", "variants", "rows", "units", "revenue", "cost", "fees", "profit", "margin", "estimated_units")
    products = [[(labels[key], HEADER) for key in keys]]
    for item in result["products"]:
        values = [item["name"], item["brand"] or "", ", ".join(item["variants"]), item["rows"], item["units"],
                  float(item["revenue"]), float(item["cost"]), float(item["fees"]), float(item["profit"]),
                  float(item["margin"]) if item["margin"] is not None else None, item["estimated_units"]]
        products.append([(value, LOSS if key == "profit" and value < 0 else 0) for key, value in zip(keys, values)])
    book.add(labels["by_product"], kernel.rows_xml(products, 1), row_count=len(products), column_count=len(keys), freeze=True,
             widths=(34, 18, 26, 8, 10, 14, 14, 12, 14, 10, 14))

    excluded = [[(labels["row"], HEADER), (labels["reason"], HEADER)]]
    excluded += [[(item["number"], 0), (labels.get(item["reason"], item["reason"]), 0)] for item in result["excluded"]["rows"]]
    book.add(labels["excluded"], kernel.rows_xml(excluded, 1), row_count=len(excluded), column_count=2, widths=(10, 60))
    return book.save()
