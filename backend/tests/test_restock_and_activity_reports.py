from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

import pytest

from app.core.config import settings
from app.core.permissions import can_manage_stock, can_write_products
from app.services.product_command_rules import parse_explicit_product_command
from app.services.product_activity_reports import (
    ActivityReportPeriod,
    EVENT_LABELS,
    _render_chart,
    _render_pdf,
    _render_xlsx,
    parse_activity_report_request,
)


@pytest.mark.parametrize(
    ("message", "expected_delta"),
    [
        ("restock this product with 20", 20),
        ("replenish stock by 35", 35),
        ("make the product in stock with 20", 20),
        ("mark it as in stock with 7", 7),
        ("stock the product by 10", 10),
        ("أعد تخزين المنتج بـ ٢٥ وحدة", 25),
        ("خزن 25 وحدة", 25),
        ("رجع المنتج للمخزون بمقدار 30", 30),
    ],
)
def test_restock_commands_are_parsed_as_additive_quantity_changes(message, expected_delta):
    parsed = parse_explicit_product_command(message)
    assert parsed is not None
    assert parsed["action"] == "update"
    assert parsed["quantity"] is None
    assert parsed["quantity_delta"] == expected_delta
    assert parsed.get("needs_clarification") is not True


def test_marking_in_stock_without_units_asks_for_quantity_and_does_not_guess():
    parsed = parse_explicit_product_command("mark the product as in stock")
    assert parsed is not None
    assert parsed["quantity"] is None
    assert parsed["quantity_delta"] is None
    assert parsed["needs_clarification"] is True
    assert "لم يتم تغيير المخزون" in parsed["clarification_message"]


def test_product_metadata_edit_access_and_stock_access_are_separate():
    assert can_write_products("admin")
    assert can_write_products("dev")
    assert can_write_products("moderator")
    assert not can_write_products("normal")
    assert can_manage_stock("admin")
    assert can_manage_stock("dev")
    assert not can_manage_stock("moderator")
    assert not can_manage_stock("normal")


@pytest.mark.parametrize(
    "message",
    [
        "create a PDF product activity report today",
        "create an Excel report this week",
        "product changes for 2026-11-14",
        "report for 14/11/2026",
        "report for 14 November 2026",
        "تقرير تغييرات المنتجات اليوم",
    ],
)
def test_report_request_phrases_are_detected(message):
    is_report, period = parse_activity_report_request(message)
    assert is_report is True
    assert period is not None
    assert period.timezone_name == "Africa/Cairo"
    assert period.start_at.tzinfo == timezone.utc
    assert period.end_at > period.start_at


def test_report_parser_supports_all_named_periods():
    for message, expected_period in (
        ("product activity report today", "today"),
        ("product activity report this week", "week"),
        ("product activity report this month", "month"),
        ("product activity report this year", "year"),
    ):
        is_report, period = parse_activity_report_request(message)
        assert is_report and period is not None
        assert period.period == expected_period


def test_report_request_without_period_requires_clarification():
    is_report, period = parse_activity_report_request("generate a product activity report")
    assert is_report is True
    assert period is None


def test_custom_report_day_uses_cairo_local_midnight():
    is_report, period = parse_activity_report_request("report for 2026-11-14")
    assert is_report and period is not None
    # Cairo is UTC+2 on this date, so local day boundaries map to 22:00 UTC.
    assert period.start_at == datetime(2026, 11, 13, 22, 0, tzinfo=timezone.utc)
    assert period.end_at == datetime(2026, 11, 14, 22, 0, tzinfo=timezone.utc)


def test_invalid_calendar_date_is_rejected():
    with pytest.raises(ValueError, match="date is invalid"):
        parse_activity_report_request("create product activity report for 2026-02-30")


def test_report_artifacts_are_real_png_pdf_and_xlsx_files(tmp_path: Path):
    period = ActivityReportPeriod(
        period="day",
        start_at=datetime(2026, 11, 13, 22, tzinfo=timezone.utc),
        end_at=datetime(2026, 11, 14, 22, tzinfo=timezone.utc),
        timezone_name="Africa/Cairo",
        label="2026-11-14",
    )
    chart_rows = [
        {"key": key, "label": label, "count": (2 if key == "product.created" else 1 if key == "product.restocked" else 0)}
        for key, label in EVENT_LABELS.items()
    ]
    summary = {row["key"]: row["count"] for row in chart_rows}
    events = [{
        "created_at": "2026-11-14T10:00:00+02:00",
        "event_label": "Restocked / in stock",
        "product_name": "Test product",
        "sku": "TEST-01",
        "quantity_before": 0,
        "quantity_after": 25,
        "price_before": "100.00",
        "price_after": "100.00",
        "status_before": "active",
        "status_after": "active",
    }]

    chart = tmp_path / "chart.png"
    workbook = tmp_path / "report.xlsx"
    pdf = tmp_path / "report.pdf"
    _render_chart(chart, chart_rows, "Product activity · 2026-11-14")
    _render_xlsx(
        workbook,
        title="CatalogAI Product Activity",
        period=period,
        summary=summary,
        chart_rows=chart_rows,
        events=events,
        truncated=False,
    )
    _render_pdf(
        pdf,
        period=period,
        summary=summary,
        chart_rows=chart_rows,
        events=events,
        chart_path=chart,
        truncated=False,
    )

    assert chart.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert pdf.read_bytes().startswith(b"%PDF-")
    assert workbook.read_bytes().startswith(b"PK")
    with ZipFile(workbook) as archive:
        names = archive.namelist()
        assert "xl/workbook.xml" in names
        assert any(name.startswith("xl/charts/chart") for name in names)
        assert "xl/worksheets/sheet2.xml" in names


def test_audit_trigger_includes_restock_and_safe_delete_snapshot():
    migration = Path(__file__).parents[1] / "alembic" / "versions" / "20261122_0004_product_audit_triggers.py"
    source = migration.read_text(encoding="utf-8")
    assert "CREATE TRIGGER trg_catalogai_product_audit" in source
    assert "AFTER INSERT OR UPDATE OR DELETE" in source
    assert "product.restocked" in source
    assert "product.out_of_stock" in source
    assert "'product.deleted'" in source
    assert "gen_random_uuid(), NULL, OLD.name" in source
    assert "'deleted_product_id', OLD.id" in source


@pytest.mark.parametrize("dangerous", ["=HYPERLINK(\"https://evil.test\")", "+SUM(1,1)", "-42", "@SUM(A1:A2)"])
def test_excel_export_escapes_formula_like_catalog_text(dangerous):
    from app.services.product_activity_reports import _excel_safe

    assert _excel_safe(dangerous) == "'" + dangerous
    assert _excel_safe("Normal product") == "Normal product"


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _FakeReportSession:
    def __init__(self, event):
        self.event = event
        self.scalar_calls = 0
        self.scalars_calls = 0
        self.added = []
        self.commits = 0
        self.rollbacks = 0
        self.fail_commit = False

    async def scalar(self, statement):
        self.scalar_calls += 1
        return 2

    async def execute(self, statement):
        class Result:
            @staticmethod
            def all():
                return [
                    ("product.created", 1),
                    ("product.restocked", 1),
                ]
        return Result()

    async def scalars(self, statement):
        self.scalars_calls += 1
        # First scalars() call is retention cleanup; second is the period's event list.
        return _Rows([] if self.scalars_calls == 1 else [self.event])

    def add(self, value):
        self.added.append(value)

    async def delete(self, value):
        return None

    async def commit(self):
        self.commits += 1
        if self.fail_commit:
            raise RuntimeError("simulated database commit failure")

    async def rollback(self):
        self.rollbacks += 1


@pytest.mark.asyncio
async def test_report_generation_queries_events_persists_row_and_creates_all_downloads(tmp_path, monkeypatch):
    from uuid import uuid4

    from app.models.entities import ProductAuditEvent, GeneratedReport
    from app.services.product_activity_reports import generate_product_activity_report

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    owner_id = uuid4()
    event = ProductAuditEvent(
        id=uuid4(),
        product_id=uuid4(),
        product_name="Catalog test product",
        sku="CAT-42",
        event_type="product.restocked",
        quantity_before=0,
        quantity_after=42,
        price_before=Decimal("100.00"),
        price_after=Decimal("100.00"),
        status_before="active",
        status_after="active",
        details={"units_added": 42},
        created_at=datetime(2026, 11, 14, 10, 0, tzinfo=timezone.utc),
    )
    session = _FakeReportSession(event)
    period = ActivityReportPeriod(
        period="day",
        start_at=datetime(2026, 11, 13, 22, 0, tzinfo=timezone.utc),
        end_at=datetime(2026, 11, 14, 22, 0, tzinfo=timezone.utc),
        timezone_name="Africa/Cairo",
        label="2026-11-14",
    )

    result = await generate_product_activity_report(
        session,
        owner_user_id=owner_id,
        period=period,
    )

    assert result["type"] == "product_activity_report"
    assert result["period_label"] == "2026-11-14"
    assert result["event_count"] == 2
    assert result["summary"]["product.created"] == 1
    assert result["summary"]["product.restocked"] == 1
    assert session.commits == 1
    assert len(session.added) == 1
    report = session.added[0]
    assert isinstance(report, GeneratedReport)
    assert report.owner_user_id == owner_id
    assert Path(report.pdf_path).is_file()
    assert Path(report.xlsx_path).is_file()
    assert Path(report.chart_path).is_file()
    assert result["downloads"]["pdf"].endswith("/download/pdf")
    assert result["downloads"]["excel"].endswith("/download/xlsx")
    assert result["downloads"]["chart"].endswith("/download/png")


@pytest.mark.asyncio
async def test_report_generation_removes_artifacts_when_report_row_commit_fails(tmp_path, monkeypatch):
    from uuid import uuid4

    from app.models.entities import ProductAuditEvent
    from app.services.product_activity_reports import generate_product_activity_report

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    owner_id = uuid4()
    event = ProductAuditEvent(
        id=uuid4(), product_id=uuid4(), product_name="Commit failure product",
        sku="FAIL-01", event_type="product.created", quantity_before=None,
        quantity_after=1, price_before=None, price_after=Decimal("10.00"),
        status_before=None, status_after="active", details={},
        created_at=datetime(2026, 11, 14, 10, 0, tzinfo=timezone.utc),
    )
    session = _FakeReportSession(event)
    session.fail_commit = True
    period = ActivityReportPeriod(
        period="day", start_at=datetime(2026, 11, 13, 22, tzinfo=timezone.utc),
        end_at=datetime(2026, 11, 14, 22, tzinfo=timezone.utc),
        timezone_name="Africa/Cairo", label="2026-11-14",
    )

    with pytest.raises(RuntimeError, match="simulated database commit failure"):
        await generate_product_activity_report(session, owner_user_id=owner_id, period=period)

    report_files = list((tmp_path / "reports" / str(owner_id)).glob("*"))
    assert report_files == []
    assert session.commits == 1
    assert session.rollbacks == 1


@pytest.mark.parametrize(
    "message",
    [
        "restock SKU-100 by 20 units",
        "increase stock by 20",
        "set quantity to 25",
        "increase price with 50",
        "أعد تخزين المنتج بـ ٢٠ وحدة",
        "زود المخزون بمقدار ٢٠",
        "حدّث الكمية إلى 25",
    ],
)
def test_text_only_product_mutations_are_recognized_for_database_mode_routing(message):
    from app.services.product_command_rules import is_explicit_product_update_request

    assert is_explicit_product_update_request(message) is True


@pytest.mark.parametrize(
    "message",
    [
        "what is the current stock?",
        "how much does this product cost?",
        "create this product with price 100 and quantity 4",
        "the new product price is 100 and quantity is 4",
    ],
)
def test_questions_and_pending_product_values_are_not_misrouted_as_catalog_updates(message):
    from app.services.product_command_rules import is_explicit_product_update_request

    assert is_explicit_product_update_request(message) is False
