"""Stock-out orders ("Prepare to stock-out"): several variants, of one product or of several, sent to one merchant in one go.

Each variant's units come out of its stock rows oldest first (FIFO, by the row's ``created_at``), each row at its own unit
price; units that no stock row accounts for (stock from before the ledger) are priced at the variant's price. The same plan
is exported (PDF / Excel, without prices) and stocked out, so the file and the withdrawals agree. The caller owns the
transaction.
"""
from __future__ import annotations

import io
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Product, ProductBarcode, ProductMedia, ProductMerchantStock, ProductProp, StockReceipt
from app.services.barcodes import assign_variant_barcode
from app.services.inventory import resolve_active_merchant
from app.services.product_aggregates import variant_merchant_skus
from app.services.withdrawals import withdraw_batch

MAX_LINES = 100
PHOTO_PIXELS = 160  # thumbnails in the files: small-medium, sharp at the printed size
SKUS_WIDTH = 32  # the Excel column of every merchant's SKU, in letters


def _uuid(value, label: str) -> UUID:
    try:
        return UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {label} identifier.") from exc


def variant_label(prop) -> str:
    """"Black · Classic · XL · 2": the variant's colour, then its style, size and label when it has them."""
    return " · ".join(part for part in (prop.color_name, prop.style, prop.size, prop.label) if part)


async def plan_order(db: AsyncSession, product_id, items: list[dict], merchant_id=None, *, lock: bool = False,
                     for_file: bool = False) -> dict:
    """What each variant's quantity costs, stock row by stock row (oldest first).

    ``product_id``: every variant must belong to this product; None: the variants may come from several products.
    ``for_file`` (the exported files only): each line also gets ``skus``, every merchant's code for the variant ("code - merchant"),
    ``photo_path``, its cover photo on disk, and ``barcode``, its own barcode's value; a variant from before every variant got one
    is given it now, and the caller commits.
    """
    only = _uuid(product_id, "product") if product_id is not None else None
    if only is not None and await db.scalar(select(Product.id).where(Product.id == only)) is None:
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
    owners = select(ProductProp.product_id).where(ProductProp.id.in_(ids)).distinct()
    if only is not None:
        owners = owners.where(ProductProp.product_id == only)
    product_ids = sorted((await db.scalars(owners)).all())
    query = select(Product).where(Product.id.in_(product_ids)).order_by(Product.id)  # locked in one order: no deadlocks
    products = {product.id: product for product in (await db.scalars(query.with_for_update() if lock else query)).all()}
    query = select(ProductProp).where(ProductProp.id.in_(ids), ProductProp.product_id.in_(product_ids))
    props = {prop.id: prop for prop in (await db.scalars(query.with_for_update() if lock else query)).all()}
    if len(props) != len(ids):
        raise LookupError("This batch does not belong to the product." if only else "Variant not found.")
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
    skus = await variant_merchant_skus(db, ids)

    covers: dict[UUID, str] = {}
    barcodes: dict[UUID, str] = {}
    if for_file:
        barcodes = dict((await db.execute(select(ProductBarcode.product_prop_id, ProductBarcode.value)
                                          .where(ProductBarcode.product_prop_id.in_(ids)))).all())
        for prop_id in ids:
            if prop_id not in barcodes:
                barcodes[prop_id] = (await assign_variant_barcode(db, props[prop_id])).value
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
        codes = skus.get(prop_id, [])
        own = next((item for item in codes if merchant and item["merchant_id"] == str(merchant.id)), codes[0] if codes else None)
        total = sum((part["quantity"] * part["unit_price"] for part in parts), Decimal(0))
        totals[prop.currency][0] += quantity
        totals[prop.currency][1] += total
        product = products[prop.product_id]
        lines.append({
            "product_id": str(product.id), "product_name": product.name, "product_name_ar": product.name_ar,
            "product_prop_id": str(prop_id), "color_name": prop.color_name, "color_hex": prop.color_hex,
            "style": prop.style, "size": prop.size, "label": prop.label, "variant": variant_label(prop),
            "sku": own["sku"] if own else None, "quantity": quantity, "available": available, "currency": prop.currency,
            "parts": [{**part, "unit_price": format(part["unit_price"], ".2f"),
                       "total": format(part["unit_price"] * part["quantity"], ".2f")} for part in parts],
            "split": len(parts) > 1, "total": format(total, ".2f"),
            **({"photo_path": covers.get(prop_id) or prop.photo_path, "barcode": barcodes[prop_id],
                "skus": [f"{item['sku']} - {item['merchant_name']}" for item in codes]} if for_file else {}),
        })
    single = next(iter(products.values())) if len(products) == 1 else None  # one product: its names head the order
    return {
        "product_id": str(single.id) if single else None,
        "product_name": single.name if single else None, "product_name_ar": single.name_ar if single else None,
        "product_count": len(products),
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
                db, line["product_id"], line["product_prop_id"], merchant_id=plan["merchant_id"], quantity=part["quantity"],
                receipt_id=part["receipt_id"], note=note, actor_user_id=actor_user_id, unit_price=Decimal(part["unit_price"]),
            ))
    return {"plan": plan, "withdrawals": withdrawals}


# ------------------------------------------------------------------------------------------------------------- files
LABELS = {
    "en": {"title": "Stock-out order", "product": "Product", "products": "Products", "merchant": "Stock out to", "date": "Date",
           "number": "#", "photo": "Photo", "variant": "Variant", "barcode": "Barcode", "sku": "Merchant SKU", "skus": "SKUs", "quantity": "Quantity",
           "received": "Received on", "earlier": "Earlier stock", "continued": "(continued)", "grand": "Total",
           "split": "Some quantities come from more than one stock: the oldest stock first, then the next."},
    "ar": {"title": "تحرير الطلبية (للصرف)", "product": "المنتج", "products": "المنتجات", "merchant": "الصرف لـ", "date": "التاريخ",
           "number": "#", "photo": "الصورة", "variant": "النوع", "barcode": "الباركود", "sku": "كود التاجر", "skus": "SKUs", "quantity": "الكمية",
           "received": "تاريخ الاستلام", "earlier": "مخزون قديم", "continued": "(تكملة)", "grand": "الإجمالي",
           "split": "فيه كميات متقسمة على أكتر من مخزون: الأقدم الأول، وبعده اللي بعده."},
}
PHOTO, BARCODE, SKUS = 1, 4, 6  # the columns of a row of ``_rows`` that are drawn or listed, not only written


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


def _drawable(value: str) -> bool:
    """Whether CODE-128 has every letter of this barcode; of any other (an old one typed by hand) only the value is written."""
    return value not in ("", "—") and value.isascii() and value.isprintable()


def _barcode_picture(value: str) -> io.BytesIO:
    """The bars of a barcode, for a sheet (its number is written under them)."""
    from barcode import Code128
    from barcode.writer import ImageWriter

    stream = io.BytesIO()
    Code128(value, writer=ImageWriter()).write(stream, options={
        "module_width": 0.339, "module_height": 11, "quiet_zone": 3.4, "write_text": False, "dpi": 300})  # 4 dots a bar
    stream.seek(0)
    return stream


def _name(item: dict, lang: str) -> str:
    """A product's name in the file's language (the English one when it has no Arabic one)."""
    return ((item.get("product_name_ar") if lang == "ar" else None) or item.get("product_name") or "").strip()


def _rows(plan: dict, lang: str) -> tuple[dict, list[list]]:
    """The table: one row per stock row a variant's units come from (a split variant takes two rows or more), then the
    total quantity. Column PHOTO is the variant's ``photo_path`` and column BARCODE its barcode's value, on its first row: each
    file's renderer draws them. Column SKUS is a list there: every merchant's code for the variant, one under the other. No prices: the file is for packing.
    """
    text = LABELS[lang]
    header = [text["number"], text["photo"], text["product"], text["variant"], text["barcode"], text["sku"], text["skus"],
              text["quantity"], text["received"]]
    body = []
    for number, line in enumerate(plan["lines"], 1):
        for index, part in enumerate(line["parts"]):
            first = index == 0
            received = part["received_at"][:10] if part["received_at"] else text["earlier"]
            body.append([number if first else "", (line.get("photo_path") or None) if first else None,
                         _name(line, lang) if first else "", line["variant"] if first else text["continued"], (line.get("barcode") or "—") if first else "",
                         (line["sku"] or "—") if first else "", (line.get("skus") or "—") if first else "",
                         part["quantity"], received])
    footer = ["", None, text["grand"], "", "", "", "", sum(line["quantity"] for line in plan["lines"]), ""]
    return text, [header, *body, footer]


def _title(plan: dict, lang: str) -> str:
    return _name(plan, lang)


def _facts(plan: dict, lang: str) -> list[tuple[str, str]]:
    """The lines under the title: the product (or how many products), the merchant, the date."""
    text = LABELS[lang]
    facts = [(text["product"], _title(plan, lang)) if plan.get("product_name") else (text["products"], str(plan.get("product_count") or 0))]
    if plan["merchant_name"]:
        facts.append((text["merchant"], plan["merchant_name"]))
    facts.append((text["date"], datetime.now(timezone.utc).strftime("%Y-%m-%d")))
    return facts


def order_xlsx(plan: dict, lang: str = "en") -> bytes:
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as SheetImage
    from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, OneCellAnchor
    from openpyxl.drawing.xdr import XDRPositiveSize2D
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils.units import pixels_to_EMU

    text, table = _rows(plan, lang)
    book = Workbook()
    sheet = book.active
    sheet.title = text["title"][:31]
    sheet.sheet_view.rightToLeft = lang == "ar"
    sheet.page_setup.orientation, sheet.page_setup.paperSize = "landscape", sheet.PAPERSIZE_A4
    sheet.sheet_properties.pageSetUpPr.fitToPage, sheet.page_setup.fitToHeight = True, 0  # printed: every column on the page
    sheet.append([text["title"]])
    sheet["A1"].font = Font(bold=True, size=14)
    # One cell each ("Product: …"): the text runs over the empty cells beside it, column A stays narrow for "#".
    for label, value in _facts(plan, lang):
        sheet.append([f"{label}: {value}"])
    start = sheet.max_row + 2  # a blank row, then the table (an appended empty row does not count)
    for offset, row in enumerate(table):
        number = start + offset
        photo = _thumbnail(row[PHOTO]) if offset else None
        bars = _barcode_picture(row[BARCODE]) if offset and _drawable(row[BARCODE]) else None
        listed = row[SKUS] if isinstance(row[SKUS], list) else []
        for column, cell in enumerate(row):
            sheet.cell(row=number, column=column + 1, value=None if offset and column == PHOTO else
                       "\n".join(f"• {item}" for item in cell) if column == SKUS and listed else cell)
        lines = sum(-(-(len(item) + 2) // SKUS_WIDTH) for item in listed)  # a long one takes two lines
        height = max(48 if photo or bars else 0, min(15 * lines + 4, 409) if lines > 1 else 0)  # in points; 409 is Excel's limit
        if height:
            sheet.row_dimensions[number].height = height
        spare = round(height * 96 / 72) - 64  # pixels a long list of SKUs adds to the row

        def place(picture, column: int, left: int, top: int) -> None:
            picture.anchor = OneCellAnchor(
                _from=AnchorMarker(col=column, colOff=pixels_to_EMU(left), row=number - 1, rowOff=pixels_to_EMU(top)),
                ext=XDRPositiveSize2D(pixels_to_EMU(picture.width), pixels_to_EMU(picture.height)))
            sheet.add_image(picture)

        if photo:  # 56 px in a 48 pt row: small-medium, like a list thumbnail
            picture = SheetImage(photo)
            scale = 56 / max(picture.width, picture.height)
            picture.width, picture.height = round(picture.width * scale), round(picture.height * scale)
            place(picture, PHOTO, 4, 4 + spare // 2)
        if bars:  # over the number, centred in the 262 px wide column, with wide bars: printed, the sheet shrinks to the page
            picture = SheetImage(bars)
            picture.width, picture.height = min(round(picture.width * 96 / 300), 254), 38
            place(picture, BARCODE, max(0, (262 - picture.width) // 2), 4 + spare)
    for cell in sheet[start]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="172A45")
    for cell in sheet[sheet.max_row]:  # the total
        cell.font = Font(bold=True)
    for column, width in zip("ABCDEFGHI", (5, 10, 30, 24, 36.7, 20, SKUS_WIDTH, 11, 18)):
        sheet.column_dimensions[column].width = width
    for row in sheet.iter_rows(min_row=start):
        for cell in row:
            cell.alignment = Alignment(horizontal="right" if lang == "ar" else "left", vertical="center")
        row[BARCODE].alignment = Alignment(horizontal="center", vertical="bottom" if row[0].row > start else "center")
        row[SKUS].alignment = Alignment(horizontal="left", vertical="center", wrap_text=True, readingOrder=1, indent=1)  # codes read left to right
    if any(line["split"] for line in plan["lines"]):
        sheet.cell(row=sheet.max_row + 2, column=1, value=text["split"])
    stream = io.BytesIO()
    book.save(stream)
    return stream.getvalue()


def order_pdf(plan: dict, lang: str = "en") -> bytes:
    from xml.sax.saxutils import escape

    from reportlab.graphics.barcode.code128 import Code128
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.lib.utils import simpleSplit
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
    list_style = ParagraphStyle("OrderList", parent=cell_style, alignment=TA_LEFT, leftIndent=10, bulletFontName=font, bulletFontSize=8.5)
    code_style = ParagraphStyle("OrderBarcode", parent=cell_style, fontSize=8, leading=10, alignment=TA_CENTER)

    text, table = _rows(plan, lang)
    data = []
    def photo(path: str | None):
        stream = _thumbnail(path)
        if stream is None:
            return ""
        picture = Image(stream)
        scale = 13 * mm / max(picture.imageWidth, picture.imageHeight)  # 13 mm: small-medium on A4
        picture.drawWidth, picture.drawHeight = picture.imageWidth * scale, picture.imageHeight * scale
        return picture

    def barcode(value: str):
        """The bars with the number under them, as wide as the column holds (at most 0.33 mm a bar)."""
        number = Paragraph(escape(say(value)), code_style)
        if not _drawable(value):
            return number
        bar = min(0.33 * mm, 58 * mm / Code128(value, barWidth=1, quiet=True).width)
        code = Code128(value, barWidth=bar, barHeight=9 * mm, quiet=True, barFillColor=colors.black, barStrokeColor=colors.black)
        code.hAlign = "CENTER"
        return [code, number]

    def written(value, style, width):
        """A cell's text. Its lines are broken before Arabic is shaped for drawing: afterwards the last words would come first."""
        lines = simpleSplit(str(value if value is not None else ""), font, style.fontSize, width - 12)  # 6 pt of padding a side
        return Paragraph("<br/>".join(escape(say(line)) for line in lines), style)

    def listed(items: list[str]) -> list[list]:
        """One under the other, each with its bullet, in parts that fit a page (a table row cannot go on over the page).
        A code reads left to right in both languages, whatever its merchant's name is."""
        room = widths[SKUS] - 12
        parts, height = [[]], 0
        for item in items:
            lines = simpleSplit(item, font, list_style.fontSize, room - list_style.leftIndent)
            entry = Paragraph("<br/>".join(escape(say(f"\u200e{line}").replace("\u200e", "")) for line in lines), list_style, bulletText="•")
            height += entry.wrap(room, 1000)[1]
            if height > 380 and parts[-1]:
                parts.append([])
                height = entry.height
            parts[-1].append(entry)
        return parts

    widths = [width * mm for width in (9, 17, 37, 28, 62, 26, 48, 18, 24)]  # 269 mm: the text width of A4 on its side
    for index, row in enumerate(table):
        style = head_style if index == 0 else cell_style
        parts = listed(row[SKUS]) if isinstance(row[SKUS], list) else [written(row[SKUS], ParagraphStyle("OrderCodes", parent=style, alignment=TA_LEFT), widths[SKUS])]
        cells = [photo(cell) if index and column == PHOTO else barcode(cell) if index and column == BARCODE
                 else parts[0] if column == SKUS else written(cell, style, widths[column]) for column, cell in enumerate(row)]
        for more in [cells, *([""] * SKUS + [part] + [""] * (len(row) - SKUS - 1) for part in parts[1:])]:
            data.append(list(reversed(more)) if rtl else more)
    grid = Table(data, colWidths=list(reversed(widths)) if rtl else widths, repeatRows=1)
    footer_rows = 1
    grid.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#172A45")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1 - footer_rows), [colors.white, colors.HexColor("#F4F6FA")]),
        ("BACKGROUND", (0, -footer_rows), (-1, -1), colors.HexColor("#E8EDF5")),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#D5DCE8")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    facts = _facts(plan, lang)
    story = [Paragraph(escape(say(text["title"])), title_style), Spacer(1, 4 * mm)]
    story += [Paragraph(escape(f"{say(value)} :{say(label)}" if rtl else f"{label}: {say(value)}"), body_style) for label, value in facts]
    story += [Spacer(1, 5 * mm), grid]
    if any(line["split"] for line in plan["lines"]):
        story += [Spacer(1, 4 * mm), Paragraph(escape(say(text["split"])), body_style)]
    stream = io.BytesIO()
    SimpleDocTemplate(stream, pagesize=landscape(A4), leftMargin=14 * mm, rightMargin=14 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                      title=_title(plan, lang) or text["title"]).build(story)
    return stream.getvalue()
