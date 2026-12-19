"""Barcode labels ("Download barcodes"): a printable A4 PDF, one strip per selected variant.

Each strip is cut in two after printing: on the left the variant's CODE-128 barcode, printed large (bars at least 0.33 mm
wide, 28 mm tall) so scanners read it from the physical product it is stuck on; on the right the variant's main photo,
only to tell the labels apart while cutting. Dashed lines mark where to cut. The layout is the same in both languages:
it is a physical label, not a page to read.
"""
from __future__ import annotations

import io
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Product, ProductBarcode, ProductMedia, ProductProp
from app.services.barcodes import assign_variant_barcode
from app.services.stock_out_orders import variant_label

MAX_LABELS = 200
PHOTO_PIXELS = 600  # sharp when printed at 42 mm


def _uuid(value) -> UUID:
    try:
        return UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError("Invalid variant identifier.") from exc


async def label_rows(db: AsyncSession, prop_ids: list) -> list[dict]:
    """Each selected variant, in the given order: its barcode value (given one now if it never had one), names and photo.

    The caller commits: a variant from before barcodes were given to every variant gets its own barcode here.
    """
    ids = list(dict.fromkeys(_uuid(value) for value in prop_ids))
    if not ids:
        raise ValueError("Choose at least one variant.")
    if len(ids) > MAX_LABELS:
        raise ValueError(f"Barcodes can be downloaded for up to {MAX_LABELS} variants at a time.")
    props = {prop.id: prop for prop in (await db.scalars(select(ProductProp).where(ProductProp.id.in_(ids)))).all()}
    if len(props) != len(ids):
        raise LookupError("Variant not found.")
    products = {product.id: product for product in (await db.scalars(
        select(Product).where(Product.id.in_({prop.product_id for prop in props.values()}))
    )).all()}
    barcodes = {row.product_prop_id: row for row in (await db.scalars(
        select(ProductBarcode).where(ProductBarcode.product_prop_id.in_(ids))
    )).all()}
    covers: dict[UUID, str] = {}
    for media in (await db.scalars(
        select(ProductMedia).where(ProductMedia.product_prop_id.in_(ids), ProductMedia.kind == "photo")
        .order_by(ProductMedia.position, ProductMedia.created_at)
    )).all():
        covers.setdefault(media.product_prop_id, media.file_path)
    rows = []
    for prop_id in ids:
        prop = props[prop_id]
        barcode = barcodes.get(prop_id) or await assign_variant_barcode(db, prop)
        product = products[prop.product_id]
        rows.append({
            "barcode": barcode.value, "product_name": product.name, "product_name_ar": product.name_ar,
            "variant": variant_label(prop), "photo_path": covers.get(prop_id) or prop.photo_path,
        })
    return rows


def _photo(path: str | None):
    """The photo flattened on white and shrunk to PHOTO_PIXELS, for reportlab; None when missing or unreadable."""
    if not path:
        return None
    try:
        from PIL import Image
        from reportlab.lib.utils import ImageReader

        with Image.open(path) as image:
            image.thumbnail((PHOTO_PIXELS, PHOTO_PIXELS))
            flat = Image.new("RGB", image.size, "white")
            rgba = image.convert("RGBA")
            flat.paste(rgba, mask=rgba.getchannel("A"))
        stream = io.BytesIO()
        flat.save(stream, "JPEG", quality=90)
        stream.seek(0)
        return ImageReader(stream), flat.size
    except Exception:  # a missing or broken file: the strip has no photo
        return None


def labels_pdf(rows: list[dict], lang: str = "en") -> bytes:
    from reportlab.graphics.barcode.code128 import Code128
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen.canvas import Canvas

    from app.services.product_activity_reports import _font_path, _shape_text

    font = "Helvetica"
    if path := _font_path():
        try:
            pdfmetrics.registerFont(TTFont("AIWarehouseLabel", path))
            font = "AIWarehouseLabel"
        except Exception:  # pragma: no cover - a broken font file
            pass
    width, height = A4
    margin, strip = 10 * mm, 52 * mm  # five strips a page
    cut_x = margin + 136 * mm  # the barcode part on the left, the photo part on the right
    per_page = int((height - 2 * margin) // strip)
    stream = io.BytesIO()
    canvas = Canvas(stream, pagesize=A4, pageCompression=1)
    canvas.setTitle("Barcodes")

    def cut_line(x1, y1, x2, y2):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor("#9AA5B5"))
        canvas.setDash(3, 3)
        canvas.setLineWidth(0.5)
        canvas.line(x1, y1, x2, y2)
        canvas.restoreState()

    for index, row in enumerate(rows):
        slot = index % per_page
        if index and slot == 0:
            canvas.showPage()
        top = height - margin - slot * strip
        bottom = top - strip
        if slot == 0:
            cut_line(margin, top, width - margin, top)
        cut_line(margin, bottom, width - margin, bottom)
        cut_line(cut_x, bottom + 2 * mm, cut_x, top - 2 * mm)

        # The barcode: as wide as fits (up to 120 mm), never thinner than 0.33 mm a bar, so it scans when printed.
        probe = Code128(row["barcode"], barWidth=1, barHeight=28 * mm, humanReadable=True, fontSize=13, quiet=True)
        room = cut_x - margin
        bar = max(0.33 * mm, min(0.9 * mm, 120 * mm / probe.width))
        bar = min(bar, (room - 4 * mm) / probe.width)  # a long (external) code: thinner bars, never past the cut line
        code = Code128(row["barcode"], barWidth=bar, barHeight=28 * mm, humanReadable=True, fontSize=13, quiet=True,
                       barFillColor=colors.black, barStrokeColor=colors.black, textColor=colors.black)  # pure black scans best
        canvas.setFillColor(colors.black)
        code.drawOn(canvas, margin + max(0.0, (room - code.width) / 2), bottom + 14 * mm)
        name = ((row["product_name_ar"] if lang == "ar" else None) or row["product_name"] or "").strip()
        caption = " · ".join(part for part in (name, row["variant"]) if part)
        while len(caption) > 1 and pdfmetrics.stringWidth(_shape_text(caption), font, 9) > room - 6 * mm:
            caption = caption[:-2].rstrip() + "…"  # cut the end of the text (before Arabic is shaped for drawing)
        canvas.setFont(font, 9)
        canvas.setFillColor(colors.HexColor("#28354A"))
        canvas.drawCentredString(margin + room / 2, bottom + 6 * mm, _shape_text(caption))

        # The main photo, centred in the right part (cut off and thrown away after cutting).
        if photo := _photo(row["photo_path"]):
            reader, (pixels_w, pixels_h) = photo
            box = 42 * mm
            scale = box / max(pixels_w, pixels_h)
            draw_w, draw_h = pixels_w * scale, pixels_h * scale
            left = cut_x + (width - margin - cut_x - draw_w) / 2
            canvas.drawImage(reader, left, bottom + (strip - draw_h) / 2, draw_w, draw_h)
    canvas.save()
    return stream.getvalue()
