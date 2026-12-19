"""Jumia Egypt (jumia.com.eg): the English page and its Arabic twin (/ar/…). Jumia's choices (sizes …) are the
product's "simples", each with its own SKU and price; the colour comes from the specifications."""
from __future__ import annotations

import asyncio
import re
from urllib.parse import urlparse

import httpx

from .listing import ImportedVariant, Listing, describe, unique_photos
from .web import (
    category_from, json_ld_breadcrumbs,
    page_or_empty, page_units_left,
    STORES, ImportProblem, by_class, by_id, clean_title, find_dict, get_text, has_arabic, json_after, json_ld_product, meta,
    money, stock_count, text,
)

_DOMAINS = STORES["jumia"]
_NO_BRAND = {"generic", "no brand", "other", "others", "unbranded", "جنريك", "بدون علامة تجارية"}
_IMAGE = re.compile(r"https://[a-z]{2}\.jumia\.is/unsafe/fit-in/\d+x\d+/(?:filters:[^/\"']+/)?product/[\w/.-]+?\.(?:jpg|jpeg|png|webp)(?:\?\d+)?", re.I)


def page_urls(url: str) -> tuple[str, str]:
    """The English and Arabic addresses of a product page."""
    parsed = urlparse(url)
    path = re.sub(r"^/ar(?=/)", "", parsed.path)
    if not path.endswith(".html"):
        raise ImportProblem("not_a_product", "This Jumia link is not a product page.")
    return f"https://www.jumia.com.eg{path}", f"https://www.jumia.com.eg/ar{path}"


def store_product(page: str) -> dict:
    """The product held in the page's ``window.__STORE__`` (the one with ``simples``), or {}."""
    store = json_after(page, "window.__STORE__=") or json_after(page, "window.__STORE__ =")
    return (find_dict(store, lambda item: isinstance(item.get("simples"), list)) if store is not None else None) or {}


def title(page: str, product: dict, ld: dict) -> str | None:
    heading = re.search(r"(?is)<h1\b[^>]*>(.*?)</h1>", page)
    return clean_title(product.get("name")) or clean_title(ld.get("name")) or clean_title(text(heading.group(1)) if heading else None)


def specification(page: str, *labels: str) -> str | None:
    """A "<label>: value" line of the specifications (SKU, Color …)."""
    for label in labels:
        match = re.search(rf"(?is)<span[^>]*>\s*{label}\s*</span>\s*:?\s*([^<]+)<", page)
        if match and match.group(1).strip(" :"):
            return clean_title(match.group(1).strip(" :"))
    return None


def brand(page: str, product: dict, ld: dict) -> str | None:
    found = product.get("brand") or ld.get("brand")
    name = found.get("name") if isinstance(found, dict) else found
    if not name:
        match = re.search(r"(?is)(?:Brand|العلامة التجارية)\s*:\s*<a[^>]*>([^<]+)</a>", page)
        name = match.group(1) if match else None
    name = clean_title(name)
    return None if not name or name.lower() in _NO_BRAND else name


def photos(page: str, product: dict, ld: dict) -> list[str]:
    gallery = by_id(page, "imgs") or ""
    found = _IMAGE.findall(gallery) or [image for image in (ld.get("image") if isinstance(ld.get("image"), list) else [ld.get("image")]) if image]
    if not found and product.get("image"):
        found = [product["image"]]
    large = [re.sub(r"/fit-in/\d+x\d+/", "/fit-in/680x680/", str(url)) for url in found]
    return unique_photos(large)


def description(page: str) -> str | None:
    return describe([], text(by_class(page, "markup")))


def price(page: str, product: dict, ld: dict):
    shown = re.search(r"<span\b[^>]*\bdata-price=\"[^\"]*\"[^>]*>([^<]+)<", page)
    prices = product.get("prices") if isinstance(product.get("prices"), dict) else {}
    offers = ld.get("offers") if isinstance(ld.get("offers"), dict) else {}
    return money(prices.get("rawPrice")) or (money(shown.group(1)) if shown else None) or money(offers.get("price")) or money(meta(page, "product:price:amount"))


def category(page: str, name: str | None = None) -> str | None:
    """The most specific step of the breadcrumb (Home › Home & Office › … › Ornament Hooks)."""
    steps = [text(item) for item in re.findall(r"""(?is)<a\b[^>]*\bclass=["'][^"']*\bcbs\b[^"']*["'][^>]*>(.*?)</a>""", page or "")]
    return category_from(steps, name) or category_from(json_ld_breadcrumbs(page), name)


def quantity(page: str) -> int | None:
    """Units left as the page shows them ("4 units left", even with an icon inside the line), "out of stock" -> 0."""
    for line in re.findall(r"(?is)<p\b[^>]*>(.*?)</p>", page or ""):
        words = text(line)
        if re.search(r"left|متبق|نفد|out of stock", words, re.I):
            found = stock_count(words)
            if found is not None:
                return found
    return page_units_left(page)


def simple_stock(simple: dict) -> int | None:
    """A Jumia variant's stock number when its data has one (0 when it cannot be bought), else None."""
    for key in ("stock", "quantity", "qty", "stockQuantity"):
        value = simple.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
    return 0 if simple.get("isBuyable") is False else None


async def scrape(url: str, http: httpx.AsyncClient) -> Listing:
    english_url, arabic_url = page_urls(url)
    arabic_page = asyncio.ensure_future(page_or_empty(http, arabic_url, _DOMAINS))  # both languages at the same time
    try:
        _, english = await get_text(http, english_url, _DOMAINS)
        arabic = await arabic_page
    finally:
        arabic_page.cancel()
    product, ld = store_product(english), json_ld_product(english)
    listing = Listing(source="jumia", url=english_url)
    listing.name = title(english, product, ld)
    if not listing.name:
        raise ImportProblem("not_a_product", "No product was found on this Jumia page.")
    if arabic:
        name_ar = title(arabic, store_product(arabic), json_ld_product(arabic))
        listing.name_ar = name_ar if has_arabic(name_ar) else None
        description_ar = description(arabic)
        listing.description_ar = description_ar if has_arabic(description_ar) else None
    listing.brand = brand(english, product, ld)
    listing.category = category(english, listing.name)
    listing.description_en = description(english) or clean_title(ld.get("description"))
    listing.photos = photos(english, product, ld)
    listing.color_name = specification(english, "Colou?r", "Main Colou?r", "Colou?r Family")
    colour_ar = specification(arabic, "اللون", "اللون الرئيسي") if arabic else None
    listing.color_name_ar = colour_ar if colour_ar and re.search(r"[؀-ۿ]", colour_ar) else None

    shown_price, stock = price(english, product, ld), quantity(english)
    simples = [item for item in product.get("simples") or [] if isinstance(item, dict) and item.get("sku")]
    sku = clean_title(product.get("sku")) or clean_title(ld.get("sku")) or specification(english, "SKU")
    if len(simples) > 1:
        for simple in simples:
            prices = simple.get("prices") if isinstance(simple.get("prices"), dict) else {}
            listing.variants.append(ImportedVariant(
                sku=clean_title(simple.get("sku")), color_name=listing.color_name, color_name_ar=listing.color_name_ar,
                options=clean_title(simple.get("name") or simple.get("variation")),
                price=money(prices.get("rawPrice")) or shown_price,
                quantity=simple_stock(simple),
                photos=list(listing.photos),
            ))
    else:
        only = simples[0] if simples else {}
        listing.variants.append(ImportedVariant(
            sku=clean_title(only.get("sku")) or sku, color_name=listing.color_name, color_name_ar=listing.color_name_ar,
            price=shown_price, quantity=stock if stock is not None else simple_stock(only), photos=list(listing.photos),
        ))
    return listing
