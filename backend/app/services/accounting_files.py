"""Reading uploaded transaction files (CSV, XLSX) into header + rows of text, and writing the Excel downloads.

Every cell becomes text: Excel dates as 2026-12-10, date-times as 2026-12-10 14:30:00, numbers without float noise.
Downloads write typed values (numbers, dates) for valid cells, and text for the rest; text is never written as a
formula, so a cell like "=HYPERLINK(...)" from an uploaded file stays plain text.

Reports can start with notes above their header (Amazon's transactions report has eight lines of them): they are
skipped, see header_row in the kernel.

The per-cell work is in the compiled kernel (app/speedups/accounting.py): .xlsx sheets are read by scanning their XML
(openpyxl locates the parts and reads any file the scan does not handle), and downloads are written as SpreadsheetML
directly, without building a cell object per value.
"""
from __future__ import annotations

import csv
import io
import zipfile
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from itertools import islice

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
_READ_ROWS = MAX_ROWS + 1 + kernel.HEADER_WINDOW  # the rows, their header and the notes above it: enough to tell a file is too long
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


def _csv_rows(text: str, delimiter: str):
    return csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, skipinitialspace=True)


def _delimiter(text: str) -> str:
    """The separator of a CSV file: the one that splits most of its first lines into the same number of columns (the
    quotes are always the standard ones, so a title like 12"" Stand, foldable never moves the columns after it)."""
    best, best_score = ",", 0
    for delimiter in ",;\t|":
        for width, count in Counter(len(row) for row in islice(_csv_rows(text[:65536], delimiter), 200)).items():
            if (width - 1) * count > best_score:
                best, best_score = delimiter, (width - 1) * count
    return best


def _read_csv(data: bytes) -> list[list]:
    text = _decode(data)
    try:
        return list(_csv_rows(text, _delimiter(text)))
    except csv.Error as exc:
        raise _file_error("This file could not be read. Save it as .xlsx or .csv and try again.", "file_unreadable") from exc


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
        return kernel.xlsx_sheet_rows(_xml_part(archive, sheet_path), shared, date_styles, timedelta_styles, None, _READ_ROWS)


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
            if len(rows) > _READ_ROWS:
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


def read_table(filename: str, data: bytes, names=()) -> tuple[list[str], list[list[str | None]]]:
    """Header names and data rows (text cells) of an uploaded .csv, .txt, .tsv or .xlsx file. The header is its first row
    that is not empty, or the first one under a report's notes. names: the column names the sheet knows, to find it by them."""
    if len(data) > MAX_FILE_BYTES:
        raise _file_error("The file is larger than 10 MB.", "file_too_large")
    name = (filename or "").casefold()
    if name.endswith(".xlsx") or data[:4] == _XLSX_MAGIC:
        raw_rows, as_text = _read_xlsx(data)
    elif name.endswith((".csv", ".txt", ".tsv")):
        raw_rows, as_text = _read_csv(data), False
    else:
        raise _file_error("Upload an .xlsx or .csv file.", "file_type")
    header, body, width = kernel.shape_rows(raw_rows, as_text, frozenset(kernel.name_key(known) for known in names))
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
# Cell styles (cellXfs order): 0 plain, 1 header (bold, grey), 2 problem (red fill), 3 date, 4 date and time, 5 bold,
# 6 money (1,234.50), 7 money in bold, 8 a loss (money, red and bold), 9 percentage, 10 percentage in bold
HEADER, PROBLEM, DATE, DATETIME, BOLD, MONEY, MONEY_BOLD, LOSS, PERCENT, PERCENT_BOLD = range(1, 11)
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
    '<cellXfs count="11"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
    '<xf numFmtId="0" fontId="0" fillId="3" borderId="0" xfId="0" applyFill="1"/>'
    '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
    '<xf numFmtId="4" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="4" fontId="1" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1"/>'
    '<xf numFmtId="4" fontId="2" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1"/>'
    '<xf numFmtId="10" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="10" fontId="1" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1"/></cellXfs>'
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


# The columns of the result, in the order of the monthly sheet it replaces: what was sold, for how much, what it cost,
# the fees, and what is left after them, the commission and the tax. kind: how the number is written.
_CALC_COLUMNS = (
    ("units", "plain", 11), ("revenue", "money", 14), ("unit_cost", "money", 16), ("cost", "money", 16), ("fees", "money", 14),
    ("net_sales", "money", 14), ("commission", "money", 14), ("tax", "money", 14), ("net_after", "money", 18), ("profit", "money", 14),
    ("profit_rate", "percent", 14), ("margin", "percent", 12), ("estimated_units", "plain", 14),
)


def _amount_cells(entry: dict, bold: bool = False) -> list[tuple]:
    """The amounts of a product, a variant or the totals as (value, style) cells; a loss is red."""
    cells = []
    for key, kind, _ in _CALC_COLUMNS:
        value = entry[key]
        if kind == "plain" or value is None:
            cells.append((value, BOLD if bold else 0))
        elif kind == "percent":
            cells.append((Decimal(value) / 100, PERCENT_BOLD if bold else PERCENT))
        else:
            cells.append((Decimal(value), LOSS if key == "profit" and Decimal(value) < 0 else MONEY_BOLD if bold else MONEY))
    return cells


def _add_table(book: _Book, title: str, header: list[str], rows: list[list], widths) -> None:
    cells = [[(name, HEADER) for name in header], *rows]
    book.add(title, kernel.rows_xml(cells, 1), row_count=len(cells), column_count=len(header), freeze=True, widths=widths)


def calc_workbook(result: dict, labels: dict[str, str], right_to_left: bool = False) -> bytes:
    """The Calc result as an .xlsx file: a summary, what each product made (one row per product, like the monthly
    sheet, with the totals under them), the same for every SKU, the SKUs no product has, and the rows left out."""
    book = _Book(right_to_left)
    totals, month = result["totals"], result["month"] or labels["all_months"]
    rates = {"commission": result["commission_rate"], "tax": result["tax_rate"]}
    names = {key: f"{labels[key]} ({rates[key]:g}%)" if rates.get(key) else labels[key] for key, _, _ in _CALC_COLUMNS}

    def money(name: str, value: str, bold: bool = False) -> list[tuple]:
        return [(name, BOLD if bold else 0), (Decimal(value), MONEY_BOLD if bold else MONEY)]

    def profit(name: str, value: str) -> list[tuple]:
        return [(name, BOLD), (Decimal(value), LOSS if Decimal(value) < 0 else MONEY_BOLD)]

    def share(key: str) -> list[tuple]:
        return [(labels[key], BOLD), (Decimal(totals[key]) / 100 if totals[key] is not None else None, PERCENT)]

    summary = [
        [(labels["template"], BOLD), (result["template"], 0)], [(labels["merchant"], BOLD), (result["merchant"], 0)],
        [(labels["month"], BOLD), (month, 0)], [(labels["cost_source"], BOLD), (result["cost_source"], 0)],
        [(labels["generated_at"], BOLD), (kernel.parse_datetime(result["generated_at"]).replace(microsecond=0), DATETIME)], [],  # local time
        [(labels["rows_used"], BOLD), (totals["rows_used"], 0)], [(labels["units"], BOLD), (totals["units"], 0)],
        money(labels["revenue"], totals["revenue"], True),
        *(money(f"  {item['name']}", item["amount"]) for item in result["fee_columns"]),
        *(money(names[key], totals[key], True) for key in ("fees", "net_sales", "commission", "tax", "net_after", "cost")),
        profit(labels["profit"], totals["profit"]), share("profit_rate"), share("margin"), [],
    ]
    if result["charges"]:
        summary += [*(money(f"  {item['label'] or labels['no_label']}", item["amount"]) for item in result["charges"]),
                    money(labels["charges"], result["charges_total"], True), profit(labels["profit_after_charges"], result["profit_after_charges"]), []]
    if result["file_total"]:
        summary += [money(labels["file_total"].format(name=result["file_total"]["name"]), result["file_total"]["amount"]),
                    money(labels["file_difference"], result["file_total"]["difference"])]
    if result["transfers"]["rows"]:
        summary.append(money(labels["transfers"], result["transfers"]["amount"]))
    summary += [[(labels[key], 0), (result["excluded"][key], 0)]
                for key in ("invalid_rows", "unmatched_rows", "empty_rows", "ambiguous_rows", "undated_rows", "other_rows")]
    book.add(labels["summary"], kernel.rows_xml(summary, 1), row_count=len(summary), column_count=2, widths=(44, 26))

    amounts, widths = [names[key] for key, _, _ in _CALC_COLUMNS], [width for _, _, width in _CALC_COLUMNS]
    products = [[(month, 0), (_name(item, right_to_left), 0), (item["category"] or "", 0), (", ".join(item["skus"]), 0), *_amount_cells(item)]
                for item in result["products"]]
    if products:
        products.append([(labels["total"], BOLD), ("", 0), ("", 0), ("", 0), *_amount_cells({**totals, "unit_cost": None}, True)])
    _add_table(book, labels["by_product"], [labels["month"], labels["product"], labels["category"], labels["skus"], *amounts], products,
               (12, 40, 20, 34, *widths))
    lines = [[(_name(item, right_to_left), 0), (line["variant"], 0), (", ".join(line["skus"]), 0), *_amount_cells(line)]
             for item in result["products"] for line in item["lines"]]
    _add_table(book, labels["by_sku"], [labels["product"], labels["variant"], labels["skus"], *amounts], lines, (40, 26, 34, *widths))
    if result["unlinked"]:
        _add_table(book, labels["unlinked"], [labels[key] for key in ("skus", "label", "rows", "units", "revenue", "fees", "net_sales")], [
            [(item["sku"], 0), (item["label"], 0), (item["rows"], 0), (item["units"], 0), *((Decimal(item[key]), MONEY) for key in ("revenue", "fees", "net_sales"))]
            for item in result["unlinked"]], (30, 50, 8, 10, 14, 14, 14))
    _add_table(book, labels["excluded"], [labels["row"], labels["reason"]],
               [[(item["number"], 0), (labels.get(item["reason"], item["reason"]), 0)] for item in result["excluded"]["rows"]], (10, 60))
    return book.save()


def _name(item: dict, arabic: bool) -> str:
    return item["name_ar"] or item["name"] if arabic else item["name"]
