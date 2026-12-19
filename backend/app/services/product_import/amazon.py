"""Amazon Egypt (amazon.eg): the English page and the Arabic page (/-/ar/) of the product, then the page of every
variant (colour / size) for its own price, stock and photos."""
from __future__ import annotations

import asyncio
import json
import html as html_lib
import re
from urllib.parse import urlparse

import httpx

from .colors import is_colour_name
from .listing import MAX_VARIANTS, MAX_VIDEOS, ImportedVariant, Listing, describe, unique, unique_photos
from .web import (
    category_from, json_ld_breadcrumbs, json_value, page_or_empty,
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
    """A value of the "Product overview" table (po-brand, po-color …): the row's last cell ("Colour" | "White"), or its
    last line when the row is not made of cells."""
    row = by_class(page, key)
    cells = [text(cell) for cell in re.findall(r"(?is)<t[dh]\b[^>]*>(.*?)</t[dh]>", row or "")]
    if len(cells) >= 2:
        return _clean(cells[-1])
    lines = text(row).splitlines()
    return lines[-1].strip() if len(lines) >= 2 else None


_MARKS = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]")  # the direction marks Amazon puts around values


def _clean(value: str | None) -> str | None:
    return " ".join(_MARKS.sub("", value or "").split()) or None


_DETAIL_BLOCKS = ("productOverview_feature_div", "productDetails_techSpec_section_1", "productDetails_detailBullets_sections1",
                  "detailBullets_feature_div", "prodDetails", "tech")


def detail(page: str, *names: str) -> str | None:
    """A value of the page's product details by its name ("Colour", "Color", "اللون"): the overview table, the
    technical details tables, else the detail bullets ("Colour : White")."""
    wanted = {name.casefold() for name in names}

    def named(label: str) -> bool:
        return (_clean(label.replace(":", " ")) or "").casefold() in wanted

    for block_id in _DETAIL_BLOCKS:
        block = by_id(page, block_id)
        if not block:
            continue
        for row in re.findall(r"(?is)<tr\b[^>]*>(.*?)</tr>", block):
            cells = [text(cell) for cell in re.findall(r"(?is)<t[dh]\b[^>]*>(.*?)</t[dh]>", row)]
            if len(cells) >= 2 and named(cells[0]):
                return _clean(cells[-1])
        for line in items(block):
            label, colon, value = (_clean(line) or "").partition(":")
            if colon and named(label) and value.strip():
                return _clean(value)
    return None


_COLOUR_NAMES = ("Colour", "Color", "Colour Name", "Color Name", "اللون", "لون")


def colour_of(page: str) -> str | None:
    """The colour a variant's page states in its details (when it is a colour's name)."""
    found = overview(page, "po-color") or detail(page, *_COLOUR_NAMES)
    return found if is_colour_name(found) else None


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


_GALLERY = re.compile(r"""(['"])colorImages\1\s*:\s*\{\s*(['"])initial\2\s*:\s*""")


def _galleries(page: str):
    """The matches of ``_GALLERY`` in order, as ``finditer`` gives them: the pattern is tried only where "colorImages"
    appears (it starts with a quote, so the regex itself would try every character of a megabyte page)."""
    at = page.find("colorImages", 1)
    while at > 0:
        found = _GALLERY.match(page, at - 1)
        if found:
            yield found
        at = page.find("colorImages", at + 1)


def photos(page: str) -> list[str]:
    """Every photo of the page's own variant: its gallery (``colorImages: {initial: [...]}``, single or double quotes),
    else every large photo of the page's image block, else the one main photo."""
    for found in _galleries(page or ""):
        gallery = json_value(page, found.end())
        if isinstance(gallery, list):
            urls = unique_photos(item.get("hiRes") or item.get("large") for item in gallery if isinstance(item, dict))
            if urls:
                return urls
    block_start = (page or "").find("ImageBlockATF")
    if block_start >= 0:
        block = page[block_start:page.find("</script>", block_start)]
        # Each photo is listed here twice, as "hiRes" and as "large" (often under another image id): the big ones, else
        # the large ones; a repeat left is found by comparing the pictures after download.
        photo = r'"%s"\s*:\s*"(https://m\.media-amazon\.com/images/I/[^"]+)"'
        urls = unique_photos(re.findall(photo % "hiRes", block)) or unique_photos(re.findall(photo % "large", block))
        if urls:
            return urls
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


def category(page: str, name: str | None = None) -> str | None:
    """The most specific step of the page's breadcrumb ("Electronics › Accessories › Cable Protectors")."""
    trail = by_id(page, "wayfinding-breadcrumbs_feature_div") or by_id(page, "wayfinding-breadcrumbs_container")
    steps = [text(item) for item in re.findall(r"(?is)<a\b[^>]*>(.*?)</a>", trail or "")]
    return category_from(steps, name) or category_from(json_ld_breadcrumbs(page), name)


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
    """Units in stock: the availability line ("Only 1 left in stock" -> 1, "Currently unavailable" -> 0); when it only
    says "In Stock", the largest choice of the Quantity list (Amazon offers up to what it can sell, at most its limit)."""
    availability = text(by_id(page, "availability")) or text(by_id(page, "mobileAvailability"))
    found = stock_count(availability)
    if found is not None:
        return found
    return quantity_choices(page)


def quantity_choices(page: str) -> int | None:
    """The largest number of the product's Quantity list (``<select name="quantity">``), None when there is none."""
    select = re.search(r"""(?is)<select\b[^>]*\b(?:name|id)\s*=\s*["']quantity["'][^>]*>(.*?)</select>""", page or "")
    values = [int(value) for value in re.findall(r"""<option\b[^>]*\bvalue\s*=\s*["'](\d{1,5})["']""", select.group(1))] if select else []
    if not values:
        found = re.search(r'"maxQuantity"\s*:\s*"?(\d{1,5})', page or "")
        return int(found.group(1)) if found else None
    return max(values)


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


def shown_order(page: str, codes: list[str], values: dict[str, list[str]], color_at: int | None) -> list[str]:
    """The variants in the order the page shows their swatches (Amazon's variant data lists them in no set order, so
    the first tab could be another colour than the first swatch): by where each ASIN first appears in the swatches
    (``data-asin`` / ``data-defaultasin``), else by the colour's place in ``variationValues``, else as listed."""
    start = max(page.find("twister"), 0)
    shown: dict[str, int] = {}
    for found in re.finditer(r'data-(?:default)?asin="([A-Z0-9]{10})"', page[start:]):
        shown.setdefault(found.group(1).upper(), len(shown))
    colours = json_after(page, '"variationValues"', start)
    colour_names = next((names for key, names in colours.items() if "color" in key or "colour" in key), []) if isinstance(colours, dict) else []
    colour_place = {str(name): index for index, name in enumerate(colour_names if isinstance(colour_names, list) else [])}
    def place(item: tuple[int, str]) -> tuple[int, int, int]:
        index, code = item
        chosen = values.get(code, [])
        colour = chosen[color_at] if color_at is not None and color_at < len(chosen) else None
        return (shown.get(code, len(shown)), colour_place.get(colour, len(colour_place)), index)
    return [code for _, code in sorted(enumerate(codes), key=place)]


async def scrape(url: str, http: httpx.AsyncClient) -> Listing:
    asin = asin_of(url)
    host = (urlparse(url).hostname or "").lower()
    if not asin or not host.endswith("amazon.eg"):  # a short link: follow it to the product page first
        url, _ = await get_text(http, url, _DOMAINS)
        asin, host = asin_of(url), (urlparse(url).hostname or "").lower()
    if not asin:
        raise ImportProblem("not_a_product", "This Amazon link is not a product page.")
    page_url = lambda code, language: f"https://{host}/-/{language}/dp/{code}?th=1&psc=1"  # noqa: E731
    # The Arabic page loads at the same time as the English one, and then alongside the variants' pages.
    arabic_page = asyncio.ensure_future(page_or_empty(http, page_url(asin, "ar"), _DOMAINS))
    try:
        return await _read(asin, host, page_url, http, arabic_page)
    finally:
        arabic_page.cancel()  # only when the English page failed: otherwise it has already been read


async def _read(asin: str, host: str, page_url, http: httpx.AsyncClient, arabic_page: asyncio.Future) -> Listing:
    english = (await get_text(http, page_url(asin, "en"), _DOMAINS))[1]
    listing = Listing(source="amazon", url=f"https://{host}/dp/{asin}")
    listing.name = title(english)
    if not listing.name:
        raise ImportProblem("not_a_product", "No product was found on this Amazon page.")
    listing.brand = brand(english)
    listing.category = category(english, listing.name)
    listing.description_en = description(english)
    listing.photos = photos(english)
    listing.videos = videos(english, listing)
    if not listing.photos:
        listing.photos = unique_photos([meta(english, "og:image"), *_ld_images(english)])

    values, dimensions, galleries = twister(english)
    color_at = next((index for index, name in enumerate(dimensions) if "color" in name or "colour" in name), None)
    size_at = next((index for index, name in enumerate(dimensions) if name.startswith("size")), None)
    style_at = next((index for index, name in enumerate(dimensions) if name.startswith("style")), None)
    codes = shown_order(english, list(values), values, color_at)[:MAX_VARIANTS] or [asin]
    if len(values) > MAX_VARIANTS:
        listing.notes.add("variants_limit")
    pages = {asin: english}
    limiter = asyncio.Semaphore(6)

    async def load(code: str):
        async with limiter:
            try:
                pages[code] = (await get_text(http, page_url(code, "en"), _DOMAINS))[1]
            except ImportProblem:
                pass  # a variant page that fails leaves that variant's price, stock and photos empty

    await asyncio.gather(*(load(code) for code in codes if code != asin))
    arabic = await arabic_page
    if arabic:
        name_ar, description_ar = title(arabic), description(arabic)
        listing.name_ar = name_ar if has_arabic(name_ar) else None
        listing.description_ar = description_ar if has_arabic(description_ar) else None
    values_ar = twister(arabic)[0] if arabic else {}
    pick = lambda chosen, at: chosen[at] if at is not None and at < len(chosen) else None
    for code in codes:
        page = pages.get(code, "")
        chosen, chosen_ar = values.get(code, []), values_ar.get(code, [])
        # The colour: the variant's colour choice when it is a colour's name, else what its page's details say
        # ("Colour: White"). A choice that is not a colour ("1", "2" of "Number of Items") is the variant's label.
        color, color_ar = pick(chosen, color_at), pick(chosen_ar, color_at)
        labels = [value for index, value in enumerate(chosen) if index not in (color_at, size_at, style_at)]
        labels_ar = [value for index, value in enumerate(chosen_ar) if index not in (color_at, size_at, style_at)]
        if color is not None and not is_colour_name(color):
            labels.insert(0, color)
            if color_ar:
                labels_ar.insert(0, color_ar)
            color, color_ar = None, None
        color = color or (colour_of(page) if page else None)
        if not color_ar and code == asin and arabic:  # the Arabic page is the linked variant's
            color_ar = colour_of(arabic)
        gallery = photos(page) if page else []
        if not gallery and color and isinstance(galleries.get(color), list):
            gallery = unique_photos(item.get("hiRes") or item.get("large") for item in galleries[color] if isinstance(item, dict))
        listing.variants.append(ImportedVariant(
            sku=code, color_name=color, color_name_ar=color_ar if arabic_word(color_ar) else None,
            options=" / ".join(labels) or None, options_ar=" / ".join(labels_ar) if arabic_word(" ".join(labels_ar)) else None,
            size=pick(chosen, size_at), style=pick(chosen, style_at),
            price=price(page) if page else None, quantity=quantity(page) if page else None,
            photos=gallery, videos=videos(page) if page and code != asin else listing.videos,
            url=f"https://{host}/dp/{code}",
        ))
    return listing


def _ld_images(page: str) -> list[str]:
    image = json_ld_product(page).get("image")
    return [image] if isinstance(image, str) else [item for item in image or [] if isinstance(item, str)]
