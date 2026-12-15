"""Import a product and its variants from an Amazon, Noon or Jumia link.

Nothing is saved here: the result fills the Add product form, and the user creates the product from there. A field the
store does not show (or that cannot be read) is left empty and listed in ``skipped``; a variant without a store SKU gets
a generated one. Photos and videos stay on the store's servers until the browser downloads them through
``fetch_photo`` / ``open_video`` (same host allow-list).
"""
from __future__ import annotations

import asyncio
import secrets
from io import BytesIO
from typing import AsyncIterator

import httpx
from PIL import Image

from . import amazon, jumia, noon
from .colors import hex_from_name, hex_from_photo
from .listing import MAX_PHOTOS, ImportedVariant, Listing
from .web import MEDIA_HOSTS, CapturedPages, ImportProblem, client, open_stream, source_of

__all__ = ["ImportProblem", "import_listing", "import_captured", "fetch_photo", "open_video", "MERCHANTS"]

SCRAPERS = {"amazon": amazon.scrape, "noon": noon.scrape, "jumia": jumia.scrape}
#: The dealer each store is saved under (merchant type "dealer").
MERCHANTS = {"amazon": "Amazon", "noon": "Noon", "jumia": "Jumia"}
SKU_PREFIX = {"amazon": "AMZ", "noon": "NOON", "jumia": "JUM"}
#: Reading the store, then naming the colours, stay inside the proxy's 120 s for an API call.
TOTAL_SECONDS = 80
SWATCH_SECONDS = 20
PHOTO_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_PHOTO_BYTES = 15 * 1024 * 1024
VIDEO_TYPES = {"video/mp4", "video/webm", "video/quicktime"}


async def import_listing(url: str) -> dict:
    url = (url or "").strip()
    source = source_of(url)
    if not source:
        raise ImportProblem("unsupported_url", "Paste a product link from Amazon, Noon or Jumia.")
    async with client() as http:
        try:
            listing = await asyncio.wait_for(SCRAPERS[source](url, http), TOTAL_SECONDS)
        except asyncio.TimeoutError as error:
            raise ImportProblem("fetch_failed", "The store took too long to answer.", 504) from error
        complete(listing)
        colours: dict[str, str | None] = {}
        try:
            await asyncio.wait_for(swatches(listing, http, colours), SWATCH_SECONDS)
        except asyncio.TimeoutError:
            pass  # the colours not named in time are left for the user to pick
    return result(listing, colours)


#: Pages one round asks the browser for (Amazon: the product's variants, up to 50).
MAX_NEED = 60


async def import_captured(url: str, pages: dict[str, dict]) -> dict:
    """Import from pages the person's browser fetched ("Send to AI Warehouse"). The same store readers run on them:
    while a page they need is missing, the answer is ``{"need": [...]}`` (what the browser should fetch next); then the
    result is the same as ``import_listing``'s. Photos and the colour swatches still come from the stores' image hosts."""
    url = (url or "").strip()
    source = source_of(url)
    if not source:
        raise ImportProblem("unsupported_url", "Paste a product link from Amazon, Noon or Jumia.")
    captured = CapturedPages(pages)
    try:
        listing = await asyncio.wait_for(SCRAPERS[source](url, captured), TOTAL_SECONDS)
    except ImportProblem as problem:
        if captured.missing:
            return {"need": list(captured.missing.values())[:MAX_NEED]}
        if problem.reason == "store_blocked":  # even the person's own browser, with their cookies, got the robot check
            raise ImportProblem("browser_blocked", "The store asked the browser to confirm that a person is visiting.", 422) from problem
        raise
    if captured.missing:
        return {"need": list(captured.missing.values())[:MAX_NEED]}
    complete(listing)
    colours: dict[str, str | None] = {}
    async with client() as http:
        try:
            await asyncio.wait_for(swatches(listing, http, colours), SWATCH_SECONDS)
        except asyncio.TimeoutError:
            pass
    return result(listing, colours)


def complete(listing: Listing) -> None:
    """Every product has at least one variant; a variant without its own colour or photos uses the product's."""
    if not listing.variants:
        listing.variants.append(ImportedVariant(photos=list(listing.photos)))
    if not listing.photos:
        listing.photos = next((list(variant.photos) for variant in listing.variants if variant.photos), [])
    for variant in listing.variants:
        variant.color_name = variant.color_name or listing.color_name
        variant.color_name_ar = variant.color_name_ar or (listing.color_name_ar if variant.color_name == listing.color_name else None)
        variant.photos = (variant.photos or list(listing.photos))[:MAX_PHOTOS]


async def swatches(listing: Listing, http: httpx.AsyncClient, found: dict[str, str | None]) -> None:
    """Fill ``found`` {colour name: swatch}: from the name, else from the colour's first photo (one download per colour)."""

    async def swatch(variant: ImportedVariant) -> None:
        key = variant.color_name or variant.color_name_ar
        if not key or key in found:
            return
        found[key] = hex_from_name(variant.color_name) or hex_from_name(variant.color_name_ar)
        if found[key] is None and variant.photos:
            try:
                data, _ = await fetch_photo(variant.photos[0], http)
                found[key] = hex_from_photo(data)
            except ImportProblem:
                pass

    for variant in listing.variants:  # one at a time: variants of one colour share the first answer
        await swatch(variant)


def _cut(value: str | None, limit: int) -> str | None:
    value = (value or "").strip()
    return value[:limit].rstrip() or None


def result(listing: Listing, swatch: dict[str, str | None]) -> dict:
    used: set[str] = set()
    variants = []
    for variant in listing.variants:
        sku, generated = (variant.sku or "").strip()[:100], False
        if not sku or sku.lower() in used:
            sku, generated = f"{SKU_PREFIX[listing.source]}-{secrets.token_hex(4).upper()}", True
        used.add(sku.lower())
        variants.append({
            "sku": sku, "sku_generated": generated,
            "color_name": _cut(variant.color_name, 60), "color_name_ar": _cut(variant.color_name_ar, 60),
            "color_hex": swatch.get(variant.color_name or variant.color_name_ar or ""),
            "options": _cut(variant.options, 40), "options_ar": _cut(variant.options_ar, 40),
            "price": f"{variant.price:.2f}" if variant.price is not None else None,
            "quantity": variant.quantity, "photos": variant.photos, "videos": variant.videos,
        })
    data = {
        "source": listing.source, "merchant_name": MERCHANTS[listing.source], "url": listing.url,
        "name": _cut(listing.name, 255), "name_ar": _cut(listing.name_ar, 255), "brand": _cut(listing.brand, 160),
        "description_en": _cut(listing.description_en, 5000), "description_ar": _cut(listing.description_ar, 5000),
        "photos": listing.photos, "videos": listing.videos, "variants": variants, "notes": sorted(listing.notes),
    }
    skipped = [field for field in ("name", "name_ar", "brand", "description_en", "description_ar", "photos") if not data[field]]
    for field, check in (("price", "price"), ("quantity", "quantity"), ("color", "color_hex"), ("photos", "photos")):
        if any(item[check] in (None, []) for item in variants) and field not in skipped:
            skipped.append(field)
    if any(item["sku_generated"] for item in variants):
        data["notes"] = sorted({*data["notes"], "sku_generated"})
    data["skipped"] = skipped
    return data


# ---- media (downloaded by the browser through the API) --------------------------------------------------------------

async def fetch_photo(url: str, http: httpx.AsyncClient | None = None) -> tuple[bytes, str]:
    """A store photo as (bytes, type); one Pillow cannot read is refused, one in another format becomes a JPEG."""
    own = http is None
    http = http or client()
    try:
        response = await open_stream(http, url, MEDIA_HOSTS)
        try:
            if response.status_code != 200:
                raise ImportProblem("media_failed", f"The photo could not be downloaded ({response.status_code}).", 502)
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > MAX_PHOTO_BYTES:
                    raise ImportProblem("media_too_large", "The photo is larger than 15 MB.", 413)
            content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
        finally:
            await response.aclose()
    finally:
        if own:
            await http.aclose()
    try:
        with Image.open(BytesIO(bytes(body))) as image:
            image.verify()
        if content_type in PHOTO_TYPES:
            return bytes(body), content_type
        with Image.open(BytesIO(bytes(body))) as image:
            output = BytesIO()
            image.convert("RGB").save(output, "JPEG", quality=90)
            return output.getvalue(), "image/jpeg"
    except ImportProblem:
        raise
    except Exception as error:
        raise ImportProblem("media_failed", "The store sent something that is not a photo.", 502) from error


async def open_video(url: str, limit: int) -> tuple[str, AsyncIterator[bytes]]:
    """(type, chunks) of a store video, checked to be an MP4/MOV/WebM no larger than ``limit`` bytes."""
    http = client()
    response = await open_stream(http, url, MEDIA_HOSTS)
    content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type in ("", "application/octet-stream", "binary/octet-stream") and url.split("?")[0].lower().endswith(".mp4"):
        content_type = "video/mp4"
    size = int(response.headers.get("content-length") or 0)
    problem = None
    if response.status_code != 200:
        problem = ImportProblem("media_failed", f"The video could not be downloaded ({response.status_code}).", 502)
    elif content_type not in VIDEO_TYPES:
        problem = ImportProblem("media_failed", "The store sent something that is not an MP4, MOV or WebM video.", 502)
    elif size > limit:
        problem = ImportProblem("media_too_large", "The video is larger than the upload limit.", 413)
    if problem:
        await response.aclose()
        await http.aclose()
        raise problem

    async def chunks() -> AsyncIterator[bytes]:
        sent = 0
        try:
            async for chunk in response.aiter_bytes(1024 * 1024):
                sent += len(chunk)
                if sent > limit:  # abort the response: the browser's download fails and the video is skipped
                    raise ImportProblem("media_too_large", "The video is larger than the upload limit.", 413)
                yield chunk
        finally:
            await response.aclose()
            await http.aclose()

    return content_type, chunks()
