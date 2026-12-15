"""Amazon Egypt (amazon.eg): the English page and the Arabic page (/-/ar/) of the product, then the page of every
variant (colour / size) for its own price, stock and photos."""
from __future__ import annotations

import asyncio
import json
import html as html_lib
import re
from urllib.parse import urlparse

import httpx

from .listing import MAX_PHOTOS, MAX_VARIANTS, MAX_VIDEOS, ImportedVariant, Listing, describe, unique
from .web import (
    STORES, ImportProblem, arabic_word, by_class, by_id, clean_title, get_text, has_arabic, items, json_after, json_ld_product, meta, money,
    stock_count, text,
)

_ASIN = re.compile(r"/(?:dp|gp/product|gp/aw/d|d)/([A-Z0-9]{10})(?=[/?#]|$)", re.I)
_DOMAINS = STORES["amazon"]


def asin_of(url: str) -> str | None:
    match = _ASIN.search(urlparse(url).path)
    return match.group(1).upper() if match else None


def title(page: str) -> str | None:
    return clean_title(text(by_id(page, "productTitle"))) or clean_title(meta(page, "title"))


def overview(page: str, key: str) -> str | None:
    """A value of the "Product overview" table (po-brand, po-color …)."""
    row = by_class(page, key)
    lines = text(row).splitlines()
    return lines[-1].strip() if len(lines) >= 2 else None


def brand(page: str) -> str | None:
    found = overview(page, "po-brand")
    if found:
        return found
    byline = " ".join(text(by_id(page, "bylineInfo")).split())
    for pattern in (r"Visit the (.+?) Store", r"Brand:\s*(.+)", r"زيارة متجر\s*(.+)", r"العلامة التجارية:\s*(.+)"):
        match = re.search(pattern, byline)
        if match:
            return match.group(1).strip()
    return None


def bullets(page: str) -> list[str]:
    block = by_id(page, "feature-bullets") or by_id(page, "productFactsDesktopExpander")
    return [line for line in items(block) if "make sure this fits" not in line.lower()]


def description(page: str) -> str | None:
    body = text(by_id(page, "productDescription"))
    return describe(bullets(page), body)


def photos(page: str) -> list[str]:
    """The gallery of the page's own variant (ImageBlockATF ``'colorImages': {'initial': [...]}``)."""
    start = page.find("'colorImages'")
    gallery = json_after(page, "'initial'", start) if start >= 0 else None
    if isinstance(gallery, list):
        found = unique((item.get("hiRes") or item.get("large") for item in gallery if isinstance(item, dict)), MAX_PHOTOS)
        if found:
            return found
    tag = re.search(r"<img\b[^>]*\bid=[\"']landingImage[\"'][^>]*>", page)
    if tag:
        hires = re.search(r"data-old-hires=\"([^\"]+)\"", tag.group(0))
        dynamic = re.search(r"data-a-dynamic-image=\"([^\"]+)\"", tag.group(0))
        if hires and hires.group(1):
            return [hires.group(1)]
        if dynamic:
            try:
                sizes = json.loads(html_lib.unescape(dynamic.group(1)))
                return [max(sizes, key=lambda key: sizes[key][0] * sizes[key][1])]
            except (ValueError, TypeError, IndexError):
                pass
    return []


def videos(page: str, listing: Listing | None = None) -> list[str]:
    """MP4 videos of the page; Amazon's streamed videos (HLS) cannot be imported and are noted."""
    found = unique(re.findall(r'"(?:url|videoURL)"\s*:\s*"(https://[^"]+?\.mp4)"', page), MAX_VIDEOS)
    if not found and listing is not None and re.search(r'"url"\s*:\s*"https://[^"]+?\.m3u8"', page):
        listing.notes.add("videos_stream")
    return found


def price(page: str):
    match = re.search(r"<input\b[^>]*id=[\"']twister-plus-price-data-price[\"'][^>]*>", page)
    value = re.search(r"value=[\"']([^\"']+)[\"']", match.group(0)) if match else None
    if value and money(value.group(1)):
        return money(value.group(1))
    for block_id in ("corePriceDisplay_desktop_feature_div", "corePrice_feature_div", "apex_desktop", "corePrice_desktop"):
        block = by_id(page, block_id)
        offscreen = re.search(r"class=\"a-offscreen\"[^>]*>([^<]+)<", block or "")
        if offscreen and money(offscreen.group(1)):
            return money(offscreen.group(1))
    amount = re.search(r'"priceAmount"\s*:\s*([\d.]+)', page)
    return money(amount.group(1)) if amount else None


def quantity(page: str) -> int | None:
    return stock_count(text(by_id(page, "availability")))


def twister(page: str) -> tuple[dict[str, list[str]], list[str], dict[str, list]]:
    """Variant data: {asin: [dimension values]}, the dimension names (color_name, size_name …), {colour: gallery}."""
    start = max(page.find("twister-js-init-dpx-data"), 0)
    values = json_after(page, '"dimensionValuesDisplayData"', start)
    dimensions = json_after(page, '"dimensions"', start)
    galleries = json_after(page, '"colorImages"', start)
    if not isinstance(values, dict):
        values = {}
    values = {str(asin).upper(): [str(item) for item in (value if isinstance(value, list) else [value])] for asin, value in values.items()}
    dimensions = [str(item) for item in dimensions] if isinstance(dimensions, list) else []
    return values, dimensions, galleries if isinstance(galleries, dict) else {}


async def scrape(url: str, http: httpx.AsyncClient) -> Listing:
    asin = asin_of(url)
    host = (urlparse(url).hostname or "").lower()
    if not asin or not host.endswith("amazon.eg"):  # a short link: follow it to the product page first
        url, _ = await get_text(http, url, _DOMAINS)
        asin, host = asin_of(url), (urlparse(url).hostname or "").lower()
    if not asin:
        raise ImportProblem("not_a_product", "This Amazon link is not a product page.")
    page_url = lambda code, language: f"https://{host}/-/{language}/dp/{code}?th=1&psc=1"  # noqa: E731
    english = (await get_text(http, page_url(asin, "en"), _DOMAINS))[1]
    try:
        arabic = (await get_text(http, page_url(asin, "ar"), _DOMAINS))[1]
    except ImportProblem:
        arabic = ""
    listing = Listing(source="amazon", url=f"https://{host}/dp/{asin}")
    listing.name = title(english)
    if not listing.name:
        raise ImportProblem("not_a_product", "No product was found on this Amazon page.")
    listing.brand = brand(english)
    listing.description_en = description(english)
    listing.photos = photos(english)
    listing.videos = videos(english, listing)
    if arabic:
        name_ar, description_ar = title(arabic), description(arabic)
        listing.name_ar = name_ar if has_arabic(name_ar) else None
        listing.description_ar = description_ar if has_arabic(description_ar) else None
    if not listing.photos:
        listing.photos = unique([meta(english, "og:image"), *_ld_images(english)], MAX_PHOTOS)

    values, dimensions, galleries = twister(english)
    values_ar = twister(arabic)[0] if arabic else {}
    color_at = next((index for index, name in enumerate(dimensions) if "color" in name or "colour" in name), None)
    codes = list(values)[:MAX_VARIANTS] or [asin]
    if len(values) > MAX_VARIANTS:
        listing.notes.add("variants_limit")
    pages = {asin: english}
    limiter = asyncio.Semaphore(4)

    async def load(code: str):
        async with limiter:
            try:
                pages[code] = (await get_text(http, page_url(code, "en"), _DOMAINS))[1]
            except ImportProblem:
                pass  # a variant page that fails leaves that variant's price, stock and photos empty

    await asyncio.gather(*(load(code) for code in codes if code != asin))
    for code in codes:
        page = pages.get(code, "")
        chosen, chosen_ar = values.get(code, []), values_ar.get(code, [])
        color = chosen[color_at] if color_at is not None and color_at < len(chosen) else (overview(page, "po-color") if page else None)
        color_ar = chosen_ar[color_at] if color_at is not None and color_at < len(chosen_ar) else None
        others = [value for index, value in enumerate(chosen) if index != color_at]
        others_ar = [value for index, value in enumerate(chosen_ar) if index != color_at]
        gallery = photos(page) if page else []
        if not gallery and color and isinstance(galleries.get(color), list):
            gallery = unique((item.get("hiRes") or item.get("large") for item in galleries[color] if isinstance(item, dict)), MAX_PHOTOS)
        listing.variants.append(ImportedVariant(
            sku=code, color_name=color, color_name_ar=color_ar if arabic_word(color_ar) else None,
            options=" / ".join(others) or None, options_ar=" / ".join(others_ar) if arabic_word(" ".join(others_ar)) else None,
            price=price(page) if page else None, quantity=quantity(page) if page else None,
            photos=gallery, videos=videos(page) if page and code != asin else listing.videos,
        ))
    return listing


def _ld_images(page: str) -> list[str]:
    image = json_ld_product(page).get("image")
    return [image] if isinstance(image, str) else [item for item in image or [] if isinstance(item, str)]
