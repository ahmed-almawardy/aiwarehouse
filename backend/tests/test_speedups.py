"""The Cython-compiled kernels must behave exactly like their pure-Python sources.

When the extensions are built, `app.speedups.<name>` is the compiled module; these tests load the
`.py` source separately and compare both on the same inputs. Without a build they still verify the
pure-Python code (compiled == source trivially) so the suite passes either way.
"""
from __future__ import annotations

import importlib.util
import random
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID
from zoneinfo import ZoneInfo

from app.services.accounting_calc import new_line
from app.speedups import accounting, compiled_status, stock_aggregation, text

SPEEDUPS = Path(__file__).resolve().parents[1] / "app" / "speedups"


def _source(name: str):
    spec = importlib.util.spec_from_file_location(f"_pure_{name}", SPEEDUPS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_status_reports_every_kernel():
    assert set(compiled_status()) == {"stock_aggregation", "text", "accounting", "store_pages"}


def test_text_kernel_matches_source_and_rules():
    pure = _source("text")
    rng = random.Random(7)
    alphabet = [chr(code) for code in range(0x0600, 0x0700)] + list("abc ABC123,.#ـ۰۱۲۳۴۵۶۷۸۹")
    for _ in range(20000):
        sample = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 40)))
        assert text.normalize_command_text(sample) == pure.normalize_command_text(sample)
    assert text.normalize_command_text(None) == ""
    assert text.normalize_command_text("بيع ٣ قطع أُرسلت إلى ٢٬٥٠٠٫٥٠ ـــ") == "بيع 3 قطع ارسلت الي 2,500.50 "


def _rows(seed: int):
    rng = random.Random(seed)
    uid = lambda n: UUID(int=n)  # noqa: E731
    merchants = [(uid(900 + i), f"Merchant {i}") for i in range(4)] + [(None, None)]
    batches = [(uid(1 + p), f"Product {p}", uid(100 + p * 10 + b), b) for p in range(25) for b in range(3)]
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)

    # Same column order as the analytics queries (no SKU column since SKUs moved to prop_merchant_sku).
    def head(product_id, name, prop_id, b):
        merchant_id, merchant_name = rng.choice(merchants)
        period = start + timedelta(days=rng.randint(0, 60))
        created = None if b == 2 and rng.random() < .3 else start + timedelta(hours=b)
        return [period if rng.random() < .5 else period.date(), product_id, name, prop_id,
                ["Black", "Red", "أسود"][b], ["#000000", "#FF0000", "#111111"][b], created, merchant_id, merchant_name]

    initial = [tuple(head(*rng.choice(batches)) + [rng.choice([None, 0, -2, 1, 5, 40])]) for _ in range(300)]
    kinds = ["restock", "batch_received", "restock_new_batch", "sale", "marketplace_sale", "withdrawal", "stock_allocation", "other"]
    movements = [tuple(head(*rng.choice(batches)) + [rng.choice(kinds), rng.choice([None, 0, -7, -1, 1, 3, 12])]) for _ in range(3000)]
    return initial, movements


def test_stock_aggregation_matches_source_exactly():
    pure = _source("stock_aggregation")
    received = {"batch_received", "restock", "restock_new_batch"}
    sold = {"sale", "marketplace_sale", "withdrawal"}
    for seed in range(6):
        initial, movements = _rows(seed)
        fast = stock_aggregation.accumulate_stock_events(initial, movements, received, sold)
        slow = pure.accumulate_stock_events(initial, movements, received, sold)
        assert fast == slow
        # Insertion order decides sort ties downstream, so it must match too.
        for fast_part, slow_part in zip(fast, slow):
            assert list(fast_part) == list(slow_part)
        timeline = fast[0]
        assert all(isinstance(key, date) and not isinstance(key, datetime) for key in timeline)


def test_stock_aggregation_empty_input():
    assert stock_aggregation.accumulate_stock_events([], [], set(), set()) == ({}, {}, {}, {})


def test_fast_json_matches_standard_encoder():
    import json
    from decimal import Decimal
    from fastapi.encoders import jsonable_encoder
    from app.core.fast_json import dumps_text, json_response

    payload = jsonable_encoder({
        "type": "command_result", "command_id": "c1",
        "result": {"name": "شاشة سامسونج 55\"", "price": Decimal("18500.50"), "ids": {1, 2}, 7: "int key",
                   "nested": [{"emoji": "✓", "none": None, "flag": True, "ratio": 0.25}]},
    })
    standard = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)  # Starlette send_json
    assert json.loads(dumps_text(payload)) == json.loads(standard)
    assert "شاشة" in dumps_text(payload)  # UTF-8 kept, not \\u-escaped
    response = json_response({"a": [1, "ب", None]})
    assert response.media_type == "application/json" and json.loads(response.body) == {"a": [1, "ب", None]}


# ---------------------------------------------------------------- accounting kernel

def _xlsx(sheet_rows: str, shared: list[str] | None = None, styles: str = "", extra: dict | None = None) -> bytes:
    """A hand-written .xlsx in Excel's own layout (shared strings, styles), so the scan is tested on what Excel saves."""
    import io
    import zipfile

    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    parts = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
        "_rels/.rels": f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="{main}" xmlns:r="{rel}"><sheets>'
        '<sheet name="Orders" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{rel}/sharedStrings" Target="sharedStrings.xml"/>'
        f'<Relationship Id="rId3" Type="{rel}/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml": styles or f'<?xml version="1.0" encoding="UTF-8"?><styleSheet xmlns="{main}">'
        '<numFmts count="1"><numFmt numFmtId="164" formatCode="dd/mm/yyyy hh:mm"/></numFmts>'
        '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
        '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="5"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="14" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
        '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/><xf numFmtId="4" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
        '<xf numFmtId="46" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs>'
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>',
        "xl/sharedStrings.xml": f'<?xml version="1.0" encoding="UTF-8"?><sst xmlns="{main}" count="{len(shared or [])}">' + "".join(shared or []) + "</sst>",
        "xl/worksheets/sheet1.xml": f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{main}" xmlns:r="{rel}" '
        'xmlns:x14ac="http://schemas.microsoft.com/office/spreadsheetml/2009/9/ac"><dimension ref="A1"/>'
        f'<sheetData>{sheet_rows}</sheetData></worksheet>',
        **(extra or {}),
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in parts.items():
            archive.writestr(name, text)
    return buffer.getvalue()


_SHARED = ["<si><t>Order Date</t></si>", "<si><t>SKU</t></si>", "<si><t xml:space=\"preserve\">  Qty  </t></si>", "<si><t>Price</t></si>",
           "<si><t>When</t></si>", "<si><t>Note</t></si>", "<si><t>OK</t></si>", "<si><t>Flag</t></si>",
           "<si><r><rPr><b/><sz val=\"11\"/></rPr><t>شاشة </t></r><r><t>سامسونج</t></r><rPh sb=\"0\" eb=\"1\"><t>ignored</t></rPh></si>",
           "<si><t>A &amp; B &lt;x&gt; &#x41;&#66; x005F_x000D_</t></si>", "<si/>", "<si><t>SKU-1</t></si>", "<si><t>line1\r\nline2</t></si>"]
_ROWS = (
    '<row r="1" spans="1:8" x14ac:dyDescent="0.25"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="C1" t="s"><v>2</v></c>'
    '<c r="D1" t="s"><v>3</v></c><c r="E1" t="s"><v>4</v></c><c r="F1" t="s"><v>5</v></c><c r="G1" t="s"><v>6</v></c><c r="H1" t="s"><v>7</v></c></row>'
    '<row r="2"><c r="A2" s="1"><v>46366</v></c><c r="B2" t="s"><v>11</v></c><c r="C2"><v>3</v></c><c r="D2" s="3"><v>1599.5</v></c>'
    '<c r="E2" s="2"><v>46366.604166666664</v></c><c r="F2" t="s"><v>8</v></c><c r="G2" t="b"><v>1</v></c><c r="H2" t="e"><v>#N/A</v></c></row>'
    '<row r="3"><c r="A3" s="1"><v>10</v></c><c r="B3" t="inlineStr"><is><t>Inline &quot;q&quot;</t></is></c><c r="C3"><f>1+2</f><v>-0</v></c>'
    '<c r="D3"><v>1E-05</v></c><c r="E3" s="4"><v>1.25</v></c><c r="F3" t="s"><v>9</v></c><c r="G3" t="str"><f>"x"</f><v>formula text</v></c></row>'
    '<row r="5"><c r="B5" t="s"><v>10</v></c><c r="D5"><v>0.1</v></c><c r="F5" t="s"><v>12</v></c></row>'
    '<row r="6"><c r="A6" s="1"/><c r="C6"><v>007</v></c><c r="D6"><v>123456789012345678</v></c><c t="s"><v>11</v></c><c><v>2.50</v></c></row>'
    "<row r=\"7\"><c r='A7' s='1'><v>59.5</v></c><c r=\"B7\" s=\"2\"><v>0.75</v></c><c r=\"C7\" s=\"1\"><v>99999999</v></c><c r=\"J7\"><v>5</v></c></row>"
)


def test_accounting_xlsx_scan_matches_openpyxl():
    """Shared strings, rich text, phonetic runs, entities, dates, date-times, times, booleans, errors, cached formula
    values, sparse and unnumbered cells: the compiled scan reads exactly what openpyxl reads."""
    import warnings

    from app.services import accounting_files as files

    data = _xlsx(_ROWS, _SHARED)
    assert files._scan_xlsx(data)  # the fast path handles this file (no fallback)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # openpyxl warns about C7, a date serial past the year 9999 (read as #VALUE!)
        header, body, width = accounting.shape_rows(files._openpyxl_rows(data), False)
    expected = (files._headers(header), body)
    assert files.read_table("orders.xlsx", data) == expected
    names, rows = expected
    assert names == ["Order Date", "SKU", "Qty", "Price", "When", "Note", "OK", "Flag", "Column 9", "Column 10"]
    assert rows[0][:8] == ["2026-12-10", "SKU-1", "3", "1599.5", "2026-12-10 14:30:00", "شاشة سامسونج", "true", "#N/A"]
    assert rows[1][5] == "A & B <x> AB x000D_" and rows[1][3] == "0.00001" and rows[1][2] == "0"
    assert rows[2][5] == "line1\nline2" and rows[3][3] == "123456789012345678" and rows[3][4] == "SKU-1"
    assert rows[4] == ["1900-02-28 12:00:00", "18:00:00", "#VALUE!", None, None, None, None, None, None, "5"]
    pure = _source("accounting")
    for module in (accounting, pure):
        assert module.xlsx_sheet_rows(f'<worksheet><sheetData>{_ROWS}</sheetData></worksheet>', module.xlsx_shared_strings(
            "<sst>" + "".join(_SHARED) + "</sst>"), frozenset({1, 2, 4}), frozenset({4}), None, 100) == \
            accounting.xlsx_sheet_rows(f'<worksheet><sheetData>{_ROWS}</sheetData></worksheet>', accounting.xlsx_shared_strings(
                "<sst>" + "".join(_SHARED) + "</sst>"), frozenset({1, 2, 4}), frozenset({4}), None, 100)


def test_accounting_xlsx_unusual_files_fall_back_to_openpyxl():
    from app.services import accounting_files as files

    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    prefixed = _xlsx("", extra={"xl/worksheets/sheet1.xml": f'<x:worksheet xmlns:x="{main}"><x:sheetData><x:row r="1"><x:c r="A1" t="inlineStr">'
                                                         '<x:is><x:t>Name</x:t></x:is></x:c></x:row><x:row r="2"><x:c r="A2"><x:v>5</x:v></x:c></x:row>'
                                                         '</x:sheetData></x:worksheet>'})
    cdata = _xlsx('<row r="1"><c r="A1" t="inlineStr"><is><t><![CDATA[Name]]></t></is></c></row><row r="2"><c r="A2"><v>5</v></c></row>')
    for data in (prefixed, cdata):
        try:
            files._scan_xlsx(data)
            raise AssertionError("the scan should not take this file")
        except accounting.UnsupportedXlsx:
            pass
        assert files.read_table("x.xlsx", data) == (["Name"], [["5"]])  # read by openpyxl instead


def _source_in_zone(zone):
    """The accounting source with the same local time zone as the compiled module (accounting_values sets it once)."""
    pure = _source("accounting")
    for module in (accounting, pure):
        module.set_zone(zone)
    return pure


def test_accounting_values_match_source():
    pure = _source_in_zone(ZoneInfo("Africa/Cairo"))
    rng = random.Random(5)
    pieces = ["0", "1", "9", "12", "2026", ".", ",", "-", "+", " ", " ", "(", ")", "EGP", "١٢", "٫", "٬", "/", ":", "T", "Z", "pm", "Dec", "e",
              "yes", "نعم", "x", "2026-12-10", "10/12/2026", "31/02/2026", "14:30", "1,599.00", " UTC", " PDT", "31 Oct 2026", " 10:02:03 PM", "أكتوبر", "+02:00"]
    for _ in range(20000):
        sample = "".join(rng.choice(pieces) for _ in range(rng.randint(0, 5)))
        for kind in (3, 4):
            assert accounting.stored_date(kind, sample) == pure.stored_date(kind, sample), sample
        for name in ("parse_decimal", "parse_integer", "parse_date", "parse_datetime", "parse_boolean"):
            results = []
            for module in (accounting, pure):
                try:
                    results.append(("ok", getattr(module, name)(sample)))
                except (ValueError, ArithmeticError) as exc:
                    results.append(("error", type(exc).__name__))
            assert results[0] == results[1], (name, sample)
    assert accounting.parse_decimal("EGP 1,599.50") == Decimal("1599.50") and accounting.parse_decimal("(15)") == Decimal(-15)
    assert accounting.parse_integer("١٢") == 12 and accounting.parse_date("10/12/2026") == date(2026, 12, 10)
    assert accounting.parse_datetime("10/12/2026 2:30 pm") == datetime(2026, 12, 10, 14, 30)


def test_accounting_rules_upload_and_writer_match_source():
    from types import SimpleNamespace

    pure = _source("accounting")
    rng = random.Random(9)
    columns = [SimpleNamespace(id=f"c{i}", data_type=kind, required=i % 2 == 0, nullable=i % 3 != 0, name=f"Col {i}")
               for i, kind in enumerate(["string", "integer", "decimal", "date", "datetime", "boolean", "decimal", "integer"])]
    values = ["", " ", "12", "-3", "1.5", "1,599.00", "x", "2026-12-10", "10/12/2026", "2026-12-10 14:30:00", "yes", "لا", "007",
              "0.00001", "١٢", "=HYPERLINK(\"x\")", "a<b>&\"c\"", " pad ", "1234567890123456", None]
    rows = []
    for _ in range(3000):
        cells = {column.id: rng.choice(values) for column in columns if rng.random() > .1}
        rows.append({key: value for key, value in cells.items() if value is not None})
    spec, pure_spec = accounting.compile_columns(columns), pure.compile_columns(columns)
    assert spec == pure_spec
    problems = accounting.validate_rows(spec, rows)
    assert problems == pure.validate_rows(pure_spec, rows)
    assert accounting.sheet_rows_xml(spec, rows, problems[0], 2, (2, 3, 4)) == pure.sheet_rows_xml(pure_spec, rows, problems[0], 2, (2, 3, 4))
    raw = [[rng.choice([None, "", "  a ", 3, 2.5, 1e-05, True, date(2026, 1, 2), datetime(2026, 1, 2, 3, 4, 5), "x\x00y"])
            for _ in range(rng.randint(0, 6))] for _ in range(500)]
    assert accounting.shape_rows([list(row) for row in raw]) == pure.shape_rows([list(row) for row in raw])
    # The header under a report's notes: by the names the sheet knows, else the first row that looks like one.
    pieces = [None, None, "Note", "sku", "Qty ", "5", "A long note", "Date"]
    for _ in range(3000):
        table = [[rng.choice(pieces) for _ in range(rng.randint(1, 6))] for _ in range(rng.randint(1, 8))]
        names = frozenset(rng.sample(["sku", "qty", "date", "price"], rng.randint(0, 4)))
        assert accounting.shape_rows([list(row) for row in table], True, names) == pure.shape_rows([list(row) for row in table], True, names)
    header, body, width = accounting.shape_rows(raw)
    present, defaults, dated = [("a", 0), ("b", 1), ("c", 2)], [("b", "2026-12-10"), ("z", "now")], [("a", 3), ("c", 4)]
    cells = accounting.build_cells(body, present, defaults, dated)
    assert cells == pure.build_cells(body, present, defaults, dated)
    assert accounting.json_objects(cells) == pure.json_objects(cells)
    import json
    assert [json.loads(text) for text in accounting.json_objects(cells)] == cells
    ids = accounting.random_ids(1000)
    assert len(set(ids)) == 1000 and all(UUID(item).version == 4 for item in ids)


def test_accounting_calc_matches_source():
    from collections import defaultdict, deque

    pure = _source("accounting")
    rng = random.Random(3)
    props = [UUID(int=index) for index in range(1, 13)]
    product_of = {prop: UUID(int=100 + index // 3) for index, prop in enumerate(props)}
    index = {"merchant_sku": defaultdict(set), "brand": defaultdict(set)}
    for number, prop in enumerate(props):
        index["merchant_sku"][f"sku-{number}"].add(prop)
        index["brand"][["samsung", "lg"][number % 2]].add(prop)
    columns = [SimpleNamespace(id=key, data_type=kind, required=True, nullable=True, name=key)
               for key, kind in (("sku", "string"), ("brand", "string"), ("qty", "integer"), ("price", "decimal"), ("fees", "decimal"),
                                 ("cost", "decimal"), ("date", "datetime"), ("type", "string"), ("total", "decimal"), ("title", "string"))]
    rows = [{"sku": rng.choice([f"SKU-{n}" for n in range(14)] + [" sku-1 ", ""]), "brand": rng.choice(["Samsung", "LG", "x"]),
             "qty": rng.choice(["1", "2", "-1", "0", "x", ""]), "price": rng.choice(["100", "99.5", "1,000", "-100", "", "x"]),
             "fees": rng.choice(["", "5", "-2.5"]), "more": rng.choice(["", "0", "-1.25", "4"]), "cost": rng.choice(["50", "", "40.25"]),
             "type": rng.choice(["Order", "order ", "Refund", "Service Fee", "Transfer", "", "طلب"]), "total": rng.choice(["", "12.5", "-3", "x"]),
             "title": rng.choice(["", "A cable", "To your account ending with: 123", "Storage"]),
             "date": rng.choice(["2026-01-0" + str(d) for d in range(1, 10)] + ["2026-02-03", "", "10/01/2026 2:30 pm", "bad"])} for _ in range(4000)]
    columns.append(SimpleNamespace(id="more", data_type="decimal", required=True, nullable=True, name="more"))
    rules = [("sku", "merchant_sku"), ("brand", "brand")]
    january = (datetime(2026, 1, 1), datetime(2026, 2, 1))
    seen_reasons = set()
    for settings, period in (
        (("qty", "price", True, ("fees",), False, False, None, True, "date", None, None, None, "sku"), None),
        ((None, "price", False, ("fees",), False, True, "cost", True, None, None, None, None, "sku"), None),
        (("qty", "price", False, ("fees", "more"), True, False, None, True, "date", "type", "total", "title", "sku"), None),
        (("qty", "price", False, ("fees", "more"), True, False, None, True, "date", "type", "total", "title", "sku"), january),
        (("qty", "price", False, (), False, True, "cost", False, "date", "type", None, None, "sku"), january),
    ):
        results = []
        for module in (accounting, pure):
            found = module.collect_sales(rows, module.compile_columns(columns), rules, index, product_of, settings, period, 50)
            sales = found["sales"]
            sales.sort(key=lambda sale: sale[0])
            lots = defaultdict(deque)
            for number, prop in enumerate(props):
                for lot in range(3):
                    lots[prop].append([Decimal(random.Random(number * 10 + lot).randint(1, 9)), Decimal(80 + lot), datetime(2026, 1, 1 + lot, number)])
            typed = {props[0]: [(datetime(2026, 1, 1), Decimal(30)), (datetime(2026, 1, 5), Decimal(35)), (datetime(2026, 1, 8), None)],
                     props[4]: [(datetime.min, Decimal(12))]}
            lines = defaultdict(new_line)
            module.cost_sales(sales, lines, lots, typed, lambda product_id, variants: Decimal(70))
            results.append((found, {key: dict(value) for key, value in lines.items()}))
        assert results[0] == results[1]
        found, lines = results[0]
        assert [list(line["values"]) for line in lines.values()] == [list(line["values"]) for line in results[1][1].values()]
        seen_reasons |= set(found["counts"])
        # Every row is a sale, a charge, a transfer, or left out with a reason; with a month, the dated rest is another month's.
        accounted = sum(found["counts"].values()) + len(found["sales"]) + found["transfers"][0] + sum(charge[0] for charge in found["charges"].values())
        assert accounted <= len(rows) if period else accounted == len(rows)
        inside = [sale for sale in found["sales"] if sale[9]]
        assert sum(found["fees"]) == sum(sale[6] for sale in inside) == sum(line["fees"] for line in lines.values())
        assert sum(line["revenue"] for line in lines.values()) == sum(sale[5] for sale in inside)
        if period:
            assert all(period[0] <= sale[0][0] < period[1] for sale in inside) and len(inside) < len(found["sales"])
    assert seen_reasons == {"invalid_row", "unmatched", "no_item", "bad_quantity", "bad_revenue", "missing_cost", "no_date"}


def test_store_pages_kernel_matches_source():
    """The importer's page scans (end of a JSON blob, photo addresses without repeats) and photo comparison behave the
    same compiled."""
    from app.speedups import store_pages

    pure = _source("store_pages")
    page = 'x = {"a": "}\\" ]", "b": [1, {"c": "{"}]} tail [1, [2]] {"open": '
    for module in (store_pages, pure):
        assert module.json_end(page, 4, 10_000) == page.index(" tail")
        assert module.json_end(page, page.index("[1, [2]]"), 10_000) == page.index(" {\"open")
        assert module.json_end(page, page.index('{"open'), 10_000) == -1  # never closes
        assert module.json_end(page, 0, 10_000) == -1  # does not open a blob
        assert module.json_end(page, 4, 5) == -1  # past the limit
        assert module.unique_values(["a", "", "b", "a", None, "c"], -1) == ["a", "b", "c"]
        assert module.unique_values(["a", "b", "c"], 2) == ["a", "b"]
        assert module.picture_distance(bytes([0, 10, 255]), bytes([5, 0, 250])) == 20  # how far apart two small pictures are
        assert module.picture_distance(bytes(768), bytes([255]) * 768) == 255 * 768
        # A word in a page, the case of ASCII letters ignored (other letters exactly).
        assert module.find_ci('<DIV ID="ProductTitle">', "producttitle", 0) == 9
        assert module.find_ci("aXb axb", "xB", 2) == 5 and module.find_ci("abc", "zz", 0) == -1
        assert module.find_ci("ÉÉ é", "é", 0) == 3  # not an ASCII letter: compared exactly
        assert module.find_ci("abc", "", 1) == 1 and module.find_ci("abc", "c", -5) == 2 and module.find_ci("ab", "abc", 0) == -1
    big = "[" + ",".join(f'{{"hiRes": "https://m.media-amazon.com/images/I/{n}.jpg"}}' for n in range(3000)) + "]"
    assert store_pages.json_end(big, 0, len(big)) == pure.json_end(big, 0, len(big)) == len(big)
    import random
    rnd = random.Random(7)
    for _ in range(300):  # the compiled loop and the source's regex agree everywhere
        text_ = "".join(rnd.choice("aAbB<>é ") for _ in range(rnd.randint(0, 40)))
        needle = "".join(rnd.choice("abAB") for _ in range(rnd.randint(1, 3)))
        start = rnd.randint(-2, 42)
        assert store_pages.find_ci(text_, needle, start) == pure.find_ci(text_, needle, start), (text_, needle, start)
