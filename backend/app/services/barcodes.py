import secrets
from pathlib import Path

import zxingcpp
from barcode import Code128
from barcode.writer import SVGWriter
from PIL import Image

from app.core.config import settings


def new_internal_barcode() -> str:
    # Internal Code 128 identifier, not a GS1 GTIN.
    return "AW" + secrets.token_hex(5).upper()


def write_code128_svg(value: str, product_id: str) -> Path:
    settings.barcodes_dir.mkdir(parents=True, exist_ok=True)
    target = settings.barcodes_dir / f"{product_id}.svg"
    svg = Code128(value, writer=SVGWriter())
    with target.open("wb") as stream:
        svg.write(stream, options={"module_width": 0.25, "module_height": 18, "quiet_zone": 5, "font_size": 11})
    return target


def decode_barcodes(image_path: Path) -> list[dict]:
    with Image.open(image_path) as image:
        decoded = zxingcpp.read_barcodes(image.convert("RGB"))
    return [{"value": item.text.strip(), "format": str(item.format)} for item in decoded if item.text]


async def assign_variant_barcode(db, prop) -> "ProductBarcode":
    """Give a variant its own internal CODE-128 barcode (every new variant gets one; the SVG is drawn on first request)."""
    from sqlalchemy import select

    from app.models.entities import ProductBarcode

    value = new_internal_barcode()
    while await db.scalar(select(ProductBarcode.id).where(ProductBarcode.value == value)):
        value = new_internal_barcode()
    barcode = ProductBarcode(
        product_id=prop.product_id, product_prop_id=prop.id, value=value,
        symbology="CODE_128", source="internal", is_primary=False,
    )
    db.add(barcode)
    await db.flush()
    return barcode
