"""Import a product and its variants from an Amazon, Noon or Jumia link.

Nothing is saved here: the result fills the Add product form, and the user creates the product from there. A field the
store does not show (or that cannot be read) is left empty and listed in ``skipped``; a variant without a store SKU gets
a generated one. Photos and videos stay on the store's servers until the browser downloads them through
``fetch_photo`` / ``open_video`` (same host allow-list).
"""
from __future__ import annotations

import asyncio
import secrets
import time
from io import BytesIO
from typing import AsyncIterator

import httpx
from PIL import Image

from . import amazon, jumia, noon
from .colors import hex_from_name, hex_from_photo, is_colour_name
from app.speedups.store_pages import picture_distance  # compiled with Cython when built

from .listing import MAX_PHOTOS, ImportedVariant, Listing, photo_key, unique_photos
from . import web
from .web import HEADERS, MEDIA_HOSTS, TIMEOUT, CapturedPages, ImportProblem, client, open_stream, source_of

__all__ = ["ImportProblem", "import_listing", "import_captured", "fetch_photo", "open_video", "close_media", "MERCHANTS"]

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
#: Photos downloaded from the stores at the same time, and how long a downloaded one waits for the browser to collect it.
MEDIA_AT_ONCE = 12
KEEP_SECONDS = 300
KEEP_BYTES = 200 * 1024 * 1024
#: Photos of one import downloaded ahead, before the browser asks for them.
AHEAD = 150
#: How long the import waits for its photos to compare them (a photo not there by then is kept as it is).
SAME_PHOTO_SECONDS = 25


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
    return await finished(listing)


async def finished(listing: Listing) -> dict:
    """The import's answer. Every photo starts downloading now, 12 at a time, while the colours are named (from the
    same downloads) and the answer travels to the browser: the browser then collects photos already on their way."""
    pool = media()
    downloads = pool.ahead([url for variant in listing.variants[:50] for url in variant.photos] + listing.photos)
    colours: dict[str, str | None] = {}
    try:
        await asyncio.wait_for(swatches(listing, colours), SWATCH_SECONDS)
    except asyncio.TimeoutError:
        pass  # the colours not named in time are left for the user to pick
    await same_photos_once(listing, downloads)
    return result(listing, colours)


class Picture:
    """What a photo looks like, whatever its size: its shape, a 64-bit sketch of where it gets lighter or darker
    (a "dHash"), and a 16×16 colour copy (colour too: a black and a brown pair of leggings in one pose are two photos)."""

    __slots__ = ("colours", "pixels", "ratio", "sketch")

    def __init__(self, data: bytes) -> None:
        with Image.open(BytesIO(data)) as image:
            width, height = image.size
            image.draft("RGB", (64, 64))  # a JPEG is decoded at a small size: quick
            small = image.convert("RGB")
        grey = small.convert("L")
        self.ratio, self.pixels = width / max(height, 1), width * height
        cells = grey.resize((9, 8), Image.Resampling.BILINEAR).tobytes()
        self.sketch = sum(1 << (row * 8 + col) for row in range(8) for col in range(8)
                          if cells[row * 9 + col] > cells[row * 9 + col + 1])
        self.colours = small.resize((16, 16), Image.Resampling.BILINEAR).tobytes()

    def same_as(self, other: Picture) -> bool:
        """The same photo (at another size or quality), not just a similar one: same shape, nearly the same sketch, and
        on average at most 5 of 255 levels apart in each colour (a resized copy: about 1; a moved model, another colour: 8+)."""
        return (abs(self.ratio - other.ratio) <= 0.03 * max(self.ratio, other.ratio)
                and (self.sketch ^ other.sketch).bit_count() <= 6
                and picture_distance(self.colours, other.colours) <= 5 * len(self.colours))


def _pictures(found: dict[str, bytes]) -> dict[str, Picture]:
    pictures = {}
    for url, data in found.items():
        try:
            pictures[url] = Picture(data)
        except (OSError, ValueError):
            pass
    return pictures


async def same_photos_once(listing: Listing, downloads: dict[str, asyncio.Task]) -> None:
    """A store can list one photo under two addresses (Amazon: a big copy and a smaller one, under different image
    ids), so the addresses cannot tell. Once downloaded, the pictures are compared within each variant's photos (and
    within the product's gallery): the copies of one photo become its biggest copy, kept once, where the photo first
    appeared. Variants are never compared with each other."""
    if not downloads:
        return
    await asyncio.wait(list(downloads.values()), timeout=SAME_PHOTO_SECONDS)
    found = {url: task.result()[0] for url, task in downloads.items()
             if task.done() and not task.cancelled() and task.exception() is None}
    pictures = await asyncio.to_thread(_pictures, found)  # Pillow works outside the event loop

    def biggest_copies(urls: list[str]) -> dict[str, str]:
        groups: list[list] = []  # [biggest address, its picture, addresses]
        for url in dict.fromkeys(urls):
            picture = pictures.get(url)
            group = picture and next((group for group in groups if group[1] and group[1].same_as(picture)), None)
            if picture is None or group is None:
                groups.append([url, picture, [url]])
                continue
            group[2].append(url)
            if picture.pixels > group[1].pixels:
                group[0], group[1] = url, picture
        return {url: group[0] for group in groups for url in group[2]}

    for owner in [listing, *listing.variants]:
        biggest = biggest_copies(owner.photos)
        owner.photos = unique_photos(biggest[url] for url in owner.photos)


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
    return await finished(listing)


def complete(listing: Listing) -> None:
    """Colour names are colours' only (``colours_only``). Every product has at least one variant; a variant without its
    own colour uses the product's. A variant without photos (its page failed) takes those of a variant of its colour
    (another size), or the product's when they are of its colour (a single variant, no colours, or the linked page's
    colour); never another colour's: it stays empty and is flagged for the user."""
    colours_only(listing)
    if not listing.variants:
        listing.variants.append(ImportedVariant(photos=list(listing.photos)))
    if not listing.photos:
        listing.photos = next((list(variant.photos) for variant in listing.variants if variant.photos), [])
    for variant in listing.variants:
        variant.color_name = variant.color_name or listing.color_name
        variant.color_name_ar = variant.color_name_ar or (listing.color_name_ar if variant.color_name == listing.color_name else None)
    colour = lambda variant: (variant.color_name or variant.color_name_ar or "").casefold()
    by_colour: dict[str, list[str]] = {}
    for variant in listing.variants:
        if variant.photos:
            by_colour.setdefault(colour(variant), variant.photos)
    product_keys = {photo_key(url) for url in listing.photos}
    linked = {colour(variant) for variant in listing.variants if product_keys & {photo_key(url) for url in variant.photos}}
    linked |= {listing.color_name.casefold()} if listing.color_name else set()
    for variant in listing.variants:
        if not variant.photos:
            own = colour(variant)
            product_fits = len(listing.variants) == 1 or not own or own in linked
            variant.photos = list(by_colour.get(own) or (listing.photos if product_fits else []))
        variant.photos = variant.photos[:MAX_PHOTOS]


async def swatches(listing: Listing, found: dict[str, str | None]) -> None:
    """Fill ``found`` {colour name: swatch}: from the name, else from the colour's first photo. Every colour at the
    same time; variants of one colour share the first one's answer."""
    first: dict[str, ImportedVariant] = {}
    for variant in listing.variants:
        key = variant.color_name or variant.color_name_ar
        if key and key not in first:
            first[key] = variant
            found[key] = hex_from_name(variant.color_name) or hex_from_name(variant.color_name_ar)

    async def swatch(key: str, variant: ImportedVariant) -> None:
        try:
            data, _ = await fetch_photo(variant.photos[0])
            found[key] = await asyncio.to_thread(hex_from_photo, data)
        except ImportProblem:
            pass

    await asyncio.gather(*(swatch(key, variant) for key, variant in first.items() if found[key] is None and variant.photos))


def _cut(value: str | None, limit: int) -> str | None:
    value = (value or "").strip()
    return value[:limit].rstrip() or None


def colours_only(listing: Listing) -> None:
    """A colour name is a colour's ("White", "أبيض"): a choice a store shows where the colour goes ("1", "2") is the
    variant's label instead, never its colour."""
    for owner in [listing, *listing.variants]:
        for field, label in (("color_name", "options"), ("color_name_ar", "options_ar")):
            value = getattr(owner, field)
            if value and not is_colour_name(value):
                setattr(owner, field, None)
                if hasattr(owner, label):
                    setattr(owner, label, " / ".join(part for part in (value, getattr(owner, label)) if part))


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
            "options": _cut(variant.options, 80), "options_ar": _cut(variant.options_ar, 80),
            "label": _cut(variant.options or variant.options_ar, 80), "size": _cut(variant.size, 40), "style": _cut(variant.style, 80),
            "price": f"{variant.price:.2f}" if variant.price is not None else None,
            "quantity": variant.quantity, "photos": unique_photos(variant.photos), "videos": variant.videos,
            "url": variant.url or listing.url,
        })
    data = {
        "source": listing.source, "merchant_name": MERCHANTS[listing.source], "url": listing.url,
        "name": _cut(listing.name, 255), "name_ar": _cut(listing.name_ar, 255), "brand": _cut(listing.brand, 160),
        "category": _cut(listing.category, 80),
        "description_en": _cut(listing.description_en, 5000), "description_ar": _cut(listing.description_ar, 5000),
        "photos": unique_photos(listing.photos), "videos": listing.videos, "variants": variants, "notes": sorted(listing.notes),
    }
    skipped = [field for field in ("name", "name_ar", "brand", "category", "description_en", "description_ar", "photos") if not data[field]]
    for field, check in (("price", "price"), ("quantity", "quantity"), ("color", "color_hex"), ("photos", "photos")):
        if any(item[check] in (None, []) for item in variants) and field not in skipped:
            skipped.append(field)
    if any(item["sku_generated"] for item in variants):
        data["notes"] = sorted({*data["notes"], "sku_generated"})
    data["skipped"] = skipped
    return data


# ---- media (downloaded by the browser through the API) --------------------------------------------------------------

class MediaPool:
    """The stores' image hosts, kept connected (one TLS handshake per host, not per photo), and the photos downloading
    or downloaded in the last minutes: an import, its colour swatches and the browser's requests share one download.
    One per event loop."""

    def __init__(self) -> None:
        self.loop, self.transport = asyncio.get_running_loop(), web.TRANSPORT
        self.http = httpx.AsyncClient(timeout=TIMEOUT, headers=HEADERS, follow_redirects=False, transport=self.transport,
                                      limits=httpx.Limits(max_connections=MEDIA_AT_ONCE + 8, max_keepalive_connections=MEDIA_AT_ONCE))
        self.limit = asyncio.Semaphore(MEDIA_AT_ONCE)
        self.photos: dict[str, tuple[float, asyncio.Task]] = {}

    def task(self, url: str) -> asyncio.Task:
        self.forget()
        kept = self.photos.get(url)
        if kept is None:
            task = asyncio.ensure_future(self.download(url))
            task.add_done_callback(lambda done, url=url: self._done(url, done))
            kept = self.photos[url] = (time.monotonic(), task)
        return kept[1]

    def ahead(self, urls: list[str]) -> dict[str, asyncio.Task]:
        """Start downloading these photos (at most AHEAD); their downloads by address."""
        started = {}
        for url in list(dict.fromkeys(url for url in urls if url))[:AHEAD]:
            try:
                web._allowed(url, MEDIA_HOSTS)
            except ImportProblem:
                continue
            started[url] = self.task(url)
        return started

    def _done(self, url: str, task: asyncio.Task) -> None:
        failed = task.cancelled() or task.exception() is not None
        if failed and self.photos.get(url, (0, None))[1] is task:  # a failed download is tried again when asked for
            del self.photos[url]

    def forget(self) -> None:
        """Drop photos kept longer than KEEP_SECONDS, then the oldest while more than KEEP_BYTES are kept."""
        now, size = time.monotonic(), 0
        for url, (started, task) in sorted(self.photos.items(), key=lambda item: item[1][0], reverse=True):
            if task.done() and not task.cancelled() and task.exception() is None:
                size += len(task.result()[0])
                if now - started > KEEP_SECONDS or size > KEEP_BYTES:
                    del self.photos[url]

    async def download(self, url: str) -> tuple[bytes, str]:
        async with self.limit:
            response = await open_stream(self.http, url, MEDIA_HOSTS)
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
        return await asyncio.to_thread(checked_photo, bytes(body), content_type)  # Pillow works outside the event loop


_pool: MediaPool | None = None


def media() -> MediaPool:
    global _pool
    if _pool is None or _pool.loop is not asyncio.get_running_loop() or _pool.transport is not web.TRANSPORT:
        _pool = MediaPool()
    return _pool


async def close_media() -> None:
    """On shutdown: stop the downloads ahead and close the connections to the image hosts."""
    global _pool
    pool, _pool = _pool, None
    if pool is not None and pool.loop is asyncio.get_running_loop():
        for _, task in pool.photos.values():
            task.cancel()
        await pool.http.aclose()


async def fetch_photo(url: str) -> tuple[bytes, str]:
    """A store photo as (bytes, type); one Pillow cannot read is refused, one in another format becomes a JPEG.
    A photo already downloading (or downloaded) for this import is shared, not downloaded again."""
    web._allowed(url, MEDIA_HOSTS)
    return await asyncio.shield(media().task(url))  # a browser that stops waiting does not stop the shared download


def checked_photo(body: bytes, content_type: str) -> tuple[bytes, str]:
    try:
        with Image.open(BytesIO(body)) as image:
            image.verify()
        if content_type in PHOTO_TYPES:
            return body, content_type
        with Image.open(BytesIO(body)) as image:
            output = BytesIO()
            image.convert("RGB").save(output, "JPEG", quality=90)
            return output.getvalue(), "image/jpeg"
    except ImportProblem:
        raise
    except Exception as error:
        raise ImportProblem("media_failed", "The store sent something that is not a photo.", 502) from error


async def open_video(url: str, limit: int) -> tuple[str, AsyncIterator[bytes]]:
    """(type, chunks) of a store video, checked to be an MP4/MOV/WebM no larger than ``limit`` bytes."""
    response = await open_stream(media().http, url, MEDIA_HOSTS)  # the kept-open connections; only the response is closed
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

    return content_type, chunks()
