"""Stock-out orders ("Prepare to stock-out"): several variants of one product, sent to one merchant in one go.

Each variant's units come out of its stock rows oldest first (FIFO, by the row's ``created_at``), each row at its own unit
price; units that no stock row accounts for (stock from before the ledger) are priced at the variant's price. The same plan
is exported (PDF / Excel) and stocked out, so the file and the withdrawals agree. The caller owns the transaction.
"""
from __future__ import annotations

import io
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Product, ProductMedia, ProductMerchantStock, ProductProp, ProductPropsMerchantsSku, StockReceipt
from app.services.inventory import resolve_active_merchant
from app.services.withdrawals import withdraw_batch

MAX_LINES = 100
PHOTO_PIXELS = 160  # thumbnails in the files: small-medium, sharp at the printed size


def _uuid(value, label: str) -> UUID:
    try:
        return UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {label} identifier.") from exc


async def plan_order(db: AsyncSession, product_id, items: list[dict], merchant_id=None, *, lock: bool = False,
                     with_photos: bool = False) -> dict:
    """What each variant's quantity costs, stock row by stock row (oldest first).

    ``with_photos``: each line also gets ``photo_path``, the variant's cover photo on disk (for the exported files only).
    """
    query = select(Product).where(Product.id == _uuid(product_id, "product"))
    product = await db.scalar(query.with_for_update() if lock else query)
    if product is None:
        raise LookupError("Product not found.")
    merchant = None
    if merchant_id:
        merchant = await resolve_active_merchant(db, merchant_id)
        if merchant is None:
            raise ValueError("Select an active merchant to withdraw to.")
    if not items:
        raise ValueError("Choose at least one variant to stock out.")
    if len(items) > MAX_LINES:
        raise ValueError(f"A stock-out order holds up to {MAX_LINES} variants.")
    wanted: dict[UUID, int] = {}
    for item in items:
        prop_id, quantity = _uuid(item.get("product_prop_id"), "variant"), item.get("quantity")
        if prop_id in wanted:
            raise ValueError("Each variant can be in the order once.")
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
            raise ValueError("Withdrawal quantity must be a positive whole number.")
        wanted[prop_id] = quantity

    ids = list(wanted)
    query = select(ProductProp).where(ProductProp.product_id == product.id, ProductProp.id.in_(ids))
    props = {prop.id: prop for prop in (await db.scalars(query.with_for_update() if lock else query)).all()}
    if len(props) != len(ids):
        raise LookupError("This batch does not belong to the product.")
    allocated = dict((await db.execute(
        select(ProductMerchantStock.product_prop_id, func.coalesce(func.sum(ProductMerchantStock.quantity), 0))
        .where(ProductMerchantStock.product_prop_id.in_(ids)).group_by(ProductMerchantStock.product_prop_id)
    )).all())
    rows: dict[UUID, list[StockReceipt]] = defaultdict(list)
    for row in (await db.scalars(
        select(StockReceipt).where(StockReceipt.product_prop_id.in_(ids), StockReceipt.remaining_quantity > 0)
        .order_by(StockReceipt.created_at, StockReceipt.id)
    )).all():
        rows[row.product_prop_id].append(row)
    skus: dict[UUID, list[ProductPropsMerchantsSku]] = defaultdict(list)
    for sku in (await db.scalars(
        select(ProductPropsMerchantsSku).where(ProductPropsMerchantsSku.prop_id.in_(ids))
        .order_by(ProductPropsMerchantsSku.created_at, ProductPropsMerchantsSku.id)
    )).all():
        skus[sku.prop_id].append(sku)

    covers: dict[UUID, str] = {}
    if with_photos:
        for media in (await db.scalars(
            select(ProductMedia).where(ProductMedia.product_prop_id.in_(ids), ProductMedia.kind == "photo")
            .order_by(ProductMedia.position, ProductMedia.created_at)
        )).all():
            covers.setdefault(media.product_prop_id, media.file_path)

    lines, totals = [], defaultdict(lambda: [0, Decimal(0)])
    for prop_id, quantity in wanted.items():
        prop = props[prop_id]
        available = max(int(prop.quantity or 0) - int(allocated.get(prop_id) or 0), 0)
        if quantity > available:
            raise ValueError(f"Only {available} unit(s) of this batch are available to withdraw; {quantity} were requested.")
        parts, left = [], quantity
        for row in rows[prop_id]:
            if left <= 0:
                break
            taken = min(left, int(row.remaining_quantity))
            parts.append({"receipt_id": str(row.id), "received_at": row.created_at.isoformat() if row.created_at else None,
                          "quantity": taken, "unit_price": Decimal(row.unit_price or 0)})
            left -= taken
        if left > 0:  # units from before the stock rows were kept
            parts.append({"receipt_id": None, "received_at": None, "quantity": left, "unit_price": Decimal(prop.price or 0)})
        own = next((item for item in skus[prop_id] if merchant and item.merchant_id == merchant.id), None)
        sku = own or (skus[prop_id][0] if skus[prop_id] else None)
        total = sum((part["quantity"] * part["unit_price"] for part in parts), Decimal(0))
        totals[prop.currency][0] += quantity
        totals[prop.currency][1] += total
        lines.append({
            "product_prop_id": str(prop_id), "color_name": prop.color_name, "color_hex": prop.color_hex,
            "sku": sku.sku if sku else None, "quantity": quantity, "available": available, "currency": prop.currency,
            "parts": [{**part, "unit_price": format(part["unit_price"], ".2f"),
                       "total": format(part["unit_price"] * part["quantity"], ".2f")} for part in parts],
            "split": len(parts) > 1, "total": format(total, ".2f"),
            **({"photo_path": covers.get(prop_id) or prop.photo_path} if with_photos else {}),
        })
    return {
        "product_id": str(product.id), "product_name": product.name, "product_name_ar": product.name_ar,
        "merchant_id": str(merchant.id) if merchant else None, "merchant_name": merchant.name if merchant else None,
        "lines": lines,
        "totals": [{"currency": currency, "quantity": quantity, "amount": format(amount, ".2f")}
                   for currency, (quantity, amount) in sorted(totals.items())],
    }


async def stock_out_order(db: AsyncSession, product_id, *, merchant_id, items: list[dict], note: str | None = None,
                          actor_user_id=None) -> dict:
    """Withdraw the plan: one withdrawal per stock row a variant's units come from, at that row's price."""
    if not merchant_id:
        raise ValueError("Select an active merchant to withdraw to.")
    plan = await plan_order(db, product_id, items, merchant_id, lock=True)
    withdrawals = []
    for line in plan["lines"]:
        for part in line["parts"]:
            withdrawals.append(await withdraw_batch(
                db, product_id, line["product_prop_id"], merchant_id=plan["merchant_id"], quantity=part["quantity"],
                receipt_id=part["receipt_id"], note=note, actor_user_id=actor_user_id, unit_price=Decimal(part["unit_price"]),
            ))
    return {"plan": plan, "withdrawals": withdrawals}


# ------------------------------------------------------------------------------------------------------------- files
LABELS = {
    "en": {"title": "Stock-out order", "product": "Product", "merchant": "Stock out to", "date": "Date", "number": "#", "photo": "Photo",
           "variant": "Variant", "sku": "Merchant SKU", "quantity": "Quantity", "price": "Unit price", "total": "Total",
           "received": "Received on", "earlier": "Earlier stock", "continued": "(continued)", "grand": "Total",
           "split": "Some quantities come from more than one stock: the oldest stock first, then the next."},
    "ar": {"title": "تحرير الطلبية (للصرف)", "product": "المنتج", "merchant": "الصرف لـ", "date": "التاريخ", "number": "#", "photo": "الصورة",
           "variant": "النوع", "sku": "كود التاجر", "quantity": "الكمية", "price": "سعر الوحدة", "total": "الإجمالي",
           "received": "تاريخ الاستلام", "earlier": "مخزون قديم", "continued": "(تكملة)", "grand": "الإجمالي",
           "split": "فيه كميات متقسمة على أكتر من مخزون: الأقدم الأول، وبعده اللي بعده."},
}


def _thumbnail(path: str | None) -> io.BytesIO | None:
    """The variant's photo, shrunk to PHOTO_PIXELS (PNG, transparency on white); None when it is missing or unreadable."""
    if not path:
        return None
    try:
        from PIL import Image

        with Image.open(path) as image:
            image.thumbnail((PHOTO_PIXELS, PHOTO_PIXELS))
            flat = Image.new("RGB", image.size, "white")
            rgba = image.convert("RGBA")
            flat.paste(rgba, mask=rgba.getchannel("A"))
        stream = io.BytesIO()
        flat.save(stream, "PNG")
        stream.seek(0)
        return stream
    except Exception:  # a missing or broken file: the row simply has no photo
        return None


def _rows(plan: dict, lang: str) -> tuple[dict, list[list], list[str]]:
    """The table: one row per stock row a variant's units come from (a split variant takes two rows or more).

    Column 1 is the photo: the variant's ``photo_path`` on its first row, filled in by each file's renderer.
    """
    text = LABELS[lang]
    header = [text["number"], text["photo"], text["variant"], text["sku"], text["quantity"], text["price"], text["total"], text["received"]]
    body = []
    for number, line in enumerate(plan["lines"], 1):
        for index, part in enumerate(line["parts"]):
            received = part["received_at"][:10] if part["received_at"] else text["earlier"]
            body.append([number if index == 0 else "", (line.get("photo_path") or None) if index == 0 else None,
                         line["color_name"] if index == 0 else text["continued"],
                         (line["sku"] or "—") if index == 0 else "", part["quantity"], Decimal(part["unit_price"]),
                         Decimal(part["total"]), received])
    footer = [["", None, text["grand"], "", total["quantity"], "", Decimal(total["amount"]), total["currency"]] for total in plan["totals"]]
    return text, [header, *body, *footer], [line["currency"] for line in plan["lines"]]


def _title(plan: dict, lang: str) -> str:
    return (plan["product_name_ar"] if lang == "ar" and plan["product_name_ar"] else plan["product_name"]) or ""


def order_xlsx(plan: dict, lang: str = "en") -> bytes:
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as SheetImage
    from openpyxl.styles import Alignment, Font, PatternFill

    text, table, _ = _rows(plan, lang)
    book = Workbook()
    sheet = book.active
    sheet.title = text["title"][:31]
    sheet.sheet_view.rightToLeft = lang == "ar"
    sheet.append([text["title"]])
    sheet["A1"].font = Font(bold=True, size=14)
    # One cell each ("Product: …"): the text runs over the empty cells beside it, column A stays narrow for "#".
    sheet.append([f"{text['product']}: {_title(plan, lang)}"])
    if plan["merchant_name"]:
        sheet.append([f"{text['merchant']}: {plan['merchant_name']}"])
    sheet.append([f"{text['date']}: {datetime.now(timezone.utc).strftime('%Y-%m-%d')}"])
    start = sheet.max_row + 2  # a blank row, then the table (an appended empty row does not count)
    for offset, row in enumerate(table):
        number = start + offset
        photo = _thumbnail(row[1]) if offset else None
        for column, cell in enumerate(row if not offset else [row[0], None, *row[2:]], 1):
            sheet.cell(row=number, column=column, value=float(cell) if isinstance(cell, Decimal) else cell)
        if photo:  # 56 px in a 48 pt row: small-medium, like a list thumbnail
            picture = SheetImage(photo)
            scale = 56 / max(picture.width, picture.height)
            picture.width, picture.height = round(picture.width * scale), round(picture.height * scale)
            sheet.add_image(picture, f"B{number}")
            sheet.row_dimensions[number].height = 48
    for cell in sheet[start]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="172A45")
    for row in sheet.iter_rows(min_row=start + 1, max_row=sheet.max_row):
        for cell in row[5:7]:
            cell.number_format = "#,##0.00"
    for row in sheet.iter_rows(min_row=sheet.max_row - len(plan["totals"]) + 1, max_row=sheet.max_row):
        for cell in row:
            cell.font = Font(bold=True)
    for column, width in zip("ABCDEFGH", (5, 10, 26, 22, 11, 13, 15, 20)):
        sheet.column_dimensions[column].width = width
    for row in sheet.iter_rows(min_row=start):
        for cell in row:
            cell.alignment = Alignment(horizontal="right" if lang == "ar" else "left", vertical="center")
    if any(line["split"] for line in plan["lines"]):
        sheet.cell(row=sheet.max_row + 2, column=1, value=text["split"])
    stream = io.BytesIO()
    book.save(stream)
    return stream.getvalue()


def order_pdf(plan: dict, lang: str = "en") -> bytes:
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from app.services.product_activity_reports import _font_path, _shape_text

    font = "Helvetica"
    if path := _font_path():
        try:
            pdfmetrics.registerFont(TTFont("AIWarehouseOrder", path))
            font = "AIWarehouseOrder"
        except Exception:  # pragma: no cover - a broken font file
            pass
    rtl = lang == "ar"
    say = _shape_text  # Arabic words read right in either language
    align = TA_RIGHT if rtl else TA_LEFT
    title_style = ParagraphStyle("OrderTitle", fontName=font, fontSize=17, leading=22, alignment=align, textColor=colors.HexColor("#172A45"))
    body_style = ParagraphStyle("OrderBody", fontName=font, fontSize=9, leading=12, alignment=align, textColor=colors.HexColor("#28354A"))
    cell_style = ParagraphStyle("OrderCell", parent=body_style, fontSize=8.5, leading=11)
    head_style = ParagraphStyle("OrderHead", parent=cell_style, textColor=colors.white)

    text, table, _ = _rows(plan, lang)
    money = lambda value: f"{value:,.2f}" if isinstance(value, Decimal) else str(value)  # noqa: E731
    data = []
    def photo(path: str | None):
        stream = _thumbnail(path)
        if stream is None:
            return ""
        picture = Image(stream)
        scale = 13 * mm / max(picture.imageWidth, picture.imageHeight)  # 13 mm: small-medium on A4
        picture.drawWidth, picture.drawHeight = picture.imageWidth * scale, picture.imageHeight * scale
        return picture

    for index, row in enumerate(table):
        style = head_style if index == 0 else cell_style
        cells = [photo(cell) if index and column == 1 else Paragraph(escape(say(money(cell if cell is not None else ""))), style)
                 for column, cell in enumerate(row)]
        data.append(list(reversed(cells)) if rtl else cells)
    widths = [8 * mm, 17 * mm, 27 * mm, 37 * mm, 18 * mm, 20 * mm, 22 * mm, 25 * mm]
    grid = Table(data, colWidths=list(reversed(widths)) if rtl else widths, repeatRows=1)
    footer_rows = len(plan["totals"])
    grid.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#172A45")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1 - footer_rows), [colors.white, colors.HexColor("#F4F6FA")]),
        ("BACKGROUND", (0, -footer_rows), (-1, -1), colors.HexColor("#E8EDF5")),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#D5DCE8")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    facts = [(text["product"], _title(plan, lang))]
    if plan["merchant_name"]:
        facts.append((text["merchant"], plan["merchant_name"]))
    facts.append((text["date"], datetime.now(timezone.utc).strftime("%Y-%m-%d")))
    story = [Paragraph(escape(say(text["title"])), title_style), Spacer(1, 4 * mm)]
    story += [Paragraph(escape(f"{say(value)} :{say(label)}" if rtl else f"{label}: {say(value)}"), body_style) for label, value in facts]
    story += [Spacer(1, 5 * mm), grid]
    if any(line["split"] for line in plan["lines"]):
        story += [Spacer(1, 4 * mm), Paragraph(escape(say(text["split"])), body_style)]
    stream = io.BytesIO()
    SimpleDocTemplate(stream, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                      title=_title(plan, lang)).build(story)
    return stream.getvalue()
