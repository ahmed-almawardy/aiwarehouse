"""Create owner-scoped PDF/XLSX/PNG reports from durable product audit events.

Date periods are interpreted in the configured application reporting timezone
(Africa/Cairo by default), then converted to UTC for PostgreSQL queries.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.entities import GeneratedReport, ProductAuditEvent

REPORT_TRIGGER_RE = re.compile(
    r"\b(report|reports|export|pdf|excel|xlsx|chart|charts|graph|activity)\b|"
    r"\b(product\s+(?:activity|changes?|history|log|audit)|(?:changes?|history|activity)\s+(?:to|in|of)\s+products)\b|"
    r"(تقرير|تقارير|تغييرات المنتجات|حركة المنتجات|نشاط المنتجات|سجل المنتجات|ملف اكسل|ملف excel|" 
    r"رسم بياني|مخطط)",
    re.IGNORECASE,
)
_DATE_ISO_RE = re.compile(r"(?<!\d)(20\d{2})-(\d{2})-(\d{2})(?!\d)")
_DATE_DMY_RE = re.compile(r"(?<!\d)(\d{1,2})[/.](\d{1,2})[/.](20\d{2})(?!\d)")
_DATE_NAMED_RE = re.compile(
    r"\b(\d{1,2})\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(20\d{2})\b",
    re.IGNORECASE,
)
_MONTH_NUMBERS = {name.casefold(): number for number, name in enumerate((
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
), start=1)}

EVENT_LABELS = {
    "product.created": "Created",
    "product.in_stock": "Initially in stock",
    "product.restocked": "Restocked / in stock",
    "product.out_of_stock": "Out of stock",
    "product.stock_adjusted": "Stock adjusted",
    "product.price_changed": "Price changed",
    "product.status_changed": "Status changed",
    "product.details_changed": "Product details changed",
    "product.deleted": "Deleted",
}
CHART_ORDER = tuple(EVENT_LABELS.keys())


@dataclass(frozen=True)
class ActivityReportPeriod:
    period: str
    start_at: datetime
    end_at: datetime  # exclusive
    timezone_name: str
    label: str


def _report_zone() -> ZoneInfo:
    try:
        return ZoneInfo(settings.report_timezone)
    except ZoneInfoNotFoundError as exc:
        raise RuntimeError(
            f"REPORT_TIMEZONE={settings.report_timezone!r} is not a valid IANA timezone."
        ) from exc


def parse_activity_report_request(message: str) -> tuple[bool, ActivityReportPeriod | None]:
    """Return (is_report_request, period). A missing period must be clarified."""
    text = (message or "").strip()
    if not text or not REPORT_TRIGGER_RE.search(text):
        return False, None

    zone = _report_zone()
    now_local = datetime.now(zone)
    date_match = _DATE_ISO_RE.search(text)
    explicit_day: date | None = None
    if date_match:
        try:
            explicit_day = date(int(date_match.group(1)), int(date_match.group(2)), int(date_match.group(3)))
        except ValueError:
            raise ValueError("The report date is invalid. Use YYYY-MM-DD.")
    else:
        dmy_match = _DATE_DMY_RE.search(text)
        if dmy_match:
            try:
                explicit_day = date(int(dmy_match.group(3)), int(dmy_match.group(2)), int(dmy_match.group(1)))
            except ValueError:
                raise ValueError("The report date is invalid. Use YYYY-MM-DD.")
        else:
            named_match = _DATE_NAMED_RE.search(text)
            if named_match:
                try:
                    explicit_day = date(
                        int(named_match.group(3)),
                        _MONTH_NUMBERS[named_match.group(2).casefold()],
                        int(named_match.group(1)),
                    )
                except ValueError:
                    raise ValueError("The report date is invalid. Use YYYY-MM-DD.")

    if explicit_day is not None:
        start_local = datetime.combine(explicit_day, time.min, tzinfo=zone)
        end_local = start_local + timedelta(days=1)
        period = "day"
        label = explicit_day.isoformat()
    else:
        lowered = text.casefold()
        if re.search(r"\b(today|todays|for today)\b|اليوم|النهارده|النهاردة", lowered):
            start_local = datetime.combine(now_local.date(), time.min, tzinfo=zone)
            end_local = start_local + timedelta(days=1)
            period, label = "today", now_local.date().isoformat()
        elif re.search(r"\b(this week|weekly|this week's)\b|هذا الأسبوع|هذا الاسبوع|الأسبوع الحالي|الاسبوع الحالي", lowered):
            start_date = now_local.date() - timedelta(days=now_local.weekday())
            start_local = datetime.combine(start_date, time.min, tzinfo=zone)
            end_local = start_local + timedelta(days=7)
            period, label = "week", f"Week of {start_date.isoformat()}"
        elif re.search(r"\b(this month|monthly)\b|هذا الشهر|الشهر الحالي", lowered):
            start_date = now_local.date().replace(day=1)
            start_local = datetime.combine(start_date, time.min, tzinfo=zone)
            if start_date.month == 12:
                next_month = date(start_date.year + 1, 1, 1)
            else:
                next_month = date(start_date.year, start_date.month + 1, 1)
            end_local = datetime.combine(next_month, time.min, tzinfo=zone)
            period, label = "month", start_date.strftime("%B %Y")
        elif re.search(r"\b(this year|yearly|annual)\b|هذا العام|هذه السنة|السنة الحالية|العام الحالي", lowered):
            start_date = date(now_local.year, 1, 1)
            start_local = datetime.combine(start_date, time.min, tzinfo=zone)
            end_local = datetime.combine(date(now_local.year + 1, 1, 1), time.min, tzinfo=zone)
            period, label = "year", str(now_local.year)
        else:
            return True, None

    return True, ActivityReportPeriod(
        period=period,
        start_at=start_local.astimezone(timezone.utc),
        end_at=end_local.astimezone(timezone.utc),
        timezone_name=settings.report_timezone,
        label=label,
    )


def _shape_text(value: Any) -> str:
    text_value = str(value if value is not None else "")
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
        return get_display(arabic_reshaper.reshape(text_value))
    except Exception:
        return text_value


def _font_path() -> str | None:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    ]
    return next((item for item in candidates if Path(item).is_file()), None)


def _render_chart(path: Path, chart_rows: list[dict[str, Any]], title: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    labels = [str(row["label"]) for row in chart_rows]
    values = [int(row["count"]) for row in chart_rows]
    fig, ax = plt.subplots(figsize=(10, 4.8), constrained_layout=True)
    bars = ax.bar(labels or ["No events"], values or [0])
    ax.set_title(title)
    ax.set_ylabel("Events")
    ax.grid(axis="y", alpha=0.22)
    ax.set_axisbelow(True)
    ax.tick_params(axis="x", labelrotation=25, labelsize=8)
    for bar, value in zip(bars, values or [0]):
        ax.annotate(str(value), (bar.get_x() + bar.get_width() / 2, bar.get_height()),
                    ha="center", va="bottom", fontsize=8, xytext=(0, 3), textcoords="offset points")
    fig.savefig(path, dpi=170, bbox_inches="tight")
    plt.close(fig)


def _excel_safe(value: Any) -> Any:
    """Prevent user-controlled catalog text from becoming an Excel formula."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _render_xlsx(path: Path, *, title: str, period: ActivityReportPeriod,
                 summary: dict[str, int], chart_rows: list[dict[str, Any]],
                 events: list[dict[str, Any]], truncated: bool) -> None:
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    overview = workbook.active
    overview.title = "Summary"
    overview.append(["CatalogAI Product Activity Report"])
    overview.merge_cells("A1:B1")
    overview["A1"].font = Font(bold=True, size=16, color="FFFFFF")
    overview["A1"].fill = PatternFill("solid", fgColor="172A45")
    overview["A1"].alignment = Alignment(vertical="center")
    overview.row_dimensions[1].height = 28
    overview.append(["Period", period.label])
    overview.append(["Timezone", period.timezone_name])
    overview.append(["From (inclusive, UTC)", period.start_at.isoformat()])
    overview.append(["To (exclusive, UTC)", period.end_at.isoformat()])
    overview.append(["Total events", sum(summary.values())])
    overview.append([])
    overview.append(["Event type", "Count"])
    for row in chart_rows:
        overview.append([row["label"], row["count"]])
    for cell in overview[8]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="476EF0")
    overview.column_dimensions["A"].width = 31
    overview.column_dimensions["B"].width = 34
    overview.freeze_panes = "A9"

    chart = BarChart()
    chart.type = "bar"
    chart.style = 10
    chart.title = "Product activity by event type"
    chart.y_axis.title = "Event type"
    chart.x_axis.title = "Count"
    chart.height = 8
    chart.width = 17
    if chart_rows:
        data = Reference(overview, min_col=2, min_row=8, max_row=8 + len(chart_rows))
        cats = Reference(overview, min_col=1, min_row=9, max_row=8 + len(chart_rows))
        chart.add_data(data, titles_from_data=True)
        chart.set_categories(cats)
        overview.add_chart(chart, "D2")

    sheet = workbook.create_sheet("Product Events")
    headers = ["Timestamp (UTC)", "Event", "Product", "SKU", "Quantity before", "Quantity after",
               "Price before", "Price after", "Status before", "Status after"]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="172A45")
    for event in events:
        sheet.append([
            _excel_safe(event["created_at"]), _excel_safe(event["event_label"]),
            _excel_safe(event["product_name"]), _excel_safe(event["sku"]),
            event["quantity_before"], event["quantity_after"],
            _excel_safe(event["price_before"]), _excel_safe(event["price_after"]),
            _excel_safe(event["status_before"]), _excel_safe(event["status_after"]),
        ])
    widths = [25, 25, 34, 18, 17, 17, 17, 17, 16, 16]
    for idx, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(idx)].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    if truncated:
        overview.append(["Note", "Event detail rows are capped at 10,000; summary counts include all events."])
    workbook.save(path)


def _render_pdf(path: Path, *, period: ActivityReportPeriod, summary: dict[str, int],
                chart_rows: list[dict[str, Any]], events: list[dict[str, Any]],
                chart_path: Path, truncated: bool) -> None:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image, KeepTogether
    from xml.sax.saxutils import escape

    font_path = _font_path()
    if font_path:
        try:
            pdfmetrics.registerFont(TTFont("CatalogAI", font_path))
            base_font = "CatalogAI"
        except Exception:
            base_font = "Helvetica"
    else:
        base_font = "Helvetica"

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("CatalogTitle", parent=styles["Title"], fontName=base_font,
                                 fontSize=19, leading=24, textColor=colors.HexColor("#172A45"), alignment=TA_LEFT)
    body_style = ParagraphStyle("CatalogBody", parent=styles["BodyText"], fontName=base_font,
                                fontSize=8, leading=11, textColor=colors.HexColor("#40506A"))
    small_style = ParagraphStyle("CatalogSmall", parent=body_style, fontSize=7, leading=9)
    header_style = ParagraphStyle("CatalogHeader", parent=body_style, fontSize=7, textColor=colors.white)

    def para(value: Any, style=body_style) -> Paragraph:
        clean = escape(_shape_text(value))
        return Paragraph(clean or "—", style)

    doc = SimpleDocTemplate(str(path), pagesize=landscape(A4), rightMargin=14*mm,
                            leftMargin=14*mm, topMargin=13*mm, bottomMargin=13*mm)
    story: list[Any] = [
        Paragraph("CatalogAI · Product Activity Report", title_style),
        Spacer(1, 3*mm),
        para(f"Period: {period.label} · Timezone: {period.timezone_name}"),
        para(f"Range (UTC): {period.start_at.isoformat()} to {period.end_at.isoformat()} (end exclusive)", small_style),
        Spacer(1, 4*mm),
    ]

    summary_data = [[para("Event type", header_style), para("Count", header_style)]]
    for row in chart_rows:
        summary_data.append([para(row["label"]), para(row["count"])])
    summary_table = Table(summary_data, colWidths=[65*mm, 22*mm], repeatRows=1)
    summary_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#172A45")),
        ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#F5F7FB")),
        ("GRID", (0, 0), (-1, -1), .35, colors.HexColor("#DDE4EF")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(KeepTogether([summary_table, Spacer(1, 4*mm), Image(str(chart_path), width=175*mm, height=82*mm)]))
    story.extend([Spacer(1, 5*mm), Paragraph("Product events", styles["Heading2"])])
    event_data = [[para(item, header_style) for item in ["Timestamp (UTC)", "Event", "Product", "SKU", "Qty before", "Qty after", "Price before", "Price after"]]]
    for event in events:
        event_data.append([
            para(event["created_at"], small_style), para(event["event_label"], small_style),
            para(event["product_name"], small_style), para(event["sku"], small_style),
            para(event["quantity_before"], small_style), para(event["quantity_after"], small_style),
            para(event["price_before"], small_style), para(event["price_after"], small_style),
        ])
    if len(event_data) == 1:
        event_data.append([para("No product changes were recorded for this period.", small_style)] + [""] * 7)
    event_table = Table(event_data, colWidths=[34*mm, 32*mm, 48*mm, 25*mm, 19*mm, 19*mm, 23*mm, 23*mm], repeatRows=1)
    event_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#172A45")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F6F8FB")]),
        ("GRID", (0, 0), (-1, -1), .25, colors.HexColor("#DDE4EF")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(event_table)
    if truncated:
        story.extend([Spacer(1, 3*mm), para("Note: event detail rows are capped at 10,000; summary counts include all matching events.", small_style)])
    doc.build(story)


async def _remove_expired_report_artifacts(db: AsyncSession) -> None:
    """Remove expired report rows and files, keeping artifacts short-lived."""
    from sqlalchemy import delete

    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.report_artifact_ttl_days)
    expired = (await db.scalars(
        select(GeneratedReport).where(GeneratedReport.created_at < cutoff)
    )).all()
    root = settings.reports_dir.resolve()
    for report in expired:
        for raw_path in (report.pdf_path, report.xlsx_path, report.chart_path):
            try:
                artifact = Path(raw_path).resolve()
                if root in artifact.parents:
                    artifact.unlink(missing_ok=True)
            except (OSError, RuntimeError, TypeError):
                # A malformed stale path must not break generation or escape the reports directory.
                continue
        await db.delete(report)


async def generate_product_activity_report(
    db: AsyncSession,
    *,
    owner_user_id: UUID,
    period: ActivityReportPeriod,
) -> dict[str, Any]:
    """Query audit events, render all artifacts, and persist their ownership."""
    await _remove_expired_report_artifacts(db)
    base_filter = (
        ProductAuditEvent.created_at >= period.start_at,
        ProductAuditEvent.created_at < period.end_at,
    )
    total_events = int(await db.scalar(
        select(func.count(ProductAuditEvent.id)).where(*base_filter)
    ) or 0)
    count_rows = (await db.execute(
        select(ProductAuditEvent.event_type, func.count(ProductAuditEvent.id))
        .where(*base_filter)
        .group_by(ProductAuditEvent.event_type)
    )).all()
    counts = {str(event_type): int(count) for event_type, count in count_rows}
    summary = {event_type: counts.get(event_type, 0) for event_type in CHART_ORDER}
    chart_rows = [
        {"key": event_type, "label": EVENT_LABELS[event_type], "count": summary[event_type]}
        for event_type in CHART_ORDER
    ]
    event_rows = (await db.scalars(
        select(ProductAuditEvent)
        .where(*base_filter)
        .order_by(ProductAuditEvent.created_at.desc(), ProductAuditEvent.id.desc())
        .limit(10000)
    )).all()
    zone = _report_zone()
    events: list[dict[str, Any]] = []
    for item in event_rows:
        created = item.created_at
        if created and created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        local_created = created.astimezone(zone) if created else None
        events.append({
            "id": str(item.id),
            "product_id": str(item.product_id) if item.product_id else None,
            "product_name": item.product_name,
            "sku": item.sku,
            "event_type": item.event_type,
            "event_label": EVENT_LABELS.get(item.event_type, item.event_type),
            "quantity_before": item.quantity_before,
            "quantity_after": item.quantity_after,
            "price_before": format(item.price_before, ".2f") if item.price_before is not None else None,
            "price_after": format(item.price_after, ".2f") if item.price_after is not None else None,
            "status_before": item.status_before,
            "status_after": item.status_after,
            "created_at": local_created.isoformat() if local_created else None,
        })

    report_id = uuid4()
    report_dir = settings.reports_dir / str(owner_user_id)
    report_dir.mkdir(parents=True, exist_ok=True)
    chart_path = report_dir / f"{report_id}.png"
    xlsx_path = report_dir / f"{report_id}.xlsx"
    pdf_path = report_dir / f"{report_id}.pdf"
    try:
        await asyncio.to_thread(_render_chart, chart_path, chart_rows, f"Product activity · {period.label}")
        await asyncio.to_thread(
            _render_xlsx, xlsx_path, title=f"CatalogAI Product Activity · {period.label}",
            period=period, summary=summary, chart_rows=chart_rows, events=events,
            truncated=total_events > len(events),
        )
        await asyncio.to_thread(
            _render_pdf, pdf_path, period=period, summary=summary,
            chart_rows=chart_rows, events=events, chart_path=chart_path,
            truncated=total_events > len(events),
        )
    except Exception:
        for output in (chart_path, xlsx_path, pdf_path):
            output.unlink(missing_ok=True)
        raise

    report = GeneratedReport(
        id=report_id,
        owner_user_id=owner_user_id,
        period=period.period,
        start_at=period.start_at,
        end_at=period.end_at,
        event_count=total_events,
        pdf_path=str(pdf_path),
        xlsx_path=str(xlsx_path),
        chart_path=str(chart_path),
    )
    db.add(report)
    try:
        await db.commit()
    except Exception:
        # Do not leave downloadable files without a committed owner/report row.
        # A rollback also releases the transaction if the database rejected the insert.
        await db.rollback()
        for output in (chart_path, xlsx_path, pdf_path):
            output.unlink(missing_ok=True)
        raise
    return {
        "type": "product_activity_report",
        "report_id": str(report_id),
        "period": period.period,
        "period_label": period.label,
        "timezone": period.timezone_name,
        "start_at": period.start_at.isoformat(),
        "end_at": period.end_at.isoformat(),
        "event_count": total_events,
        "truncated": total_events > len(events),
        "summary": summary,
        "chart_data": chart_rows,
        "events_preview": events[:8],
        "downloads": {
            "pdf": f"/api/v1/admin/reports/{report_id}/download/pdf",
            "excel": f"/api/v1/admin/reports/{report_id}/download/xlsx",
            "chart": f"/api/v1/admin/reports/{report_id}/download/png",
        },
    }
