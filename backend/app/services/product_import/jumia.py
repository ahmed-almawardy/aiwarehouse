"""Jumia Egypt (jumia.com.eg): the English page and its Arabic twin (/ar/…). Jumia's choices (sizes …) are the
product's "simples", each with its own SKU and price; the colour comes from the specifications."""
from __future__ import annotations

import re
from urllib.parse import urlparse

import httpx

from .listing import MAX_PHOTOS, ImportedVariant, Listing, describe, unique
from .web import (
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
    return unique(large, MAX_PHOTOS)


def description(page: str) -> str | None:
    return describe([], text(by_class(page, "markup")))


def price(page: str, product: dict, ld: dict):
    shown = re.search(r"<span\b[^>]*\bdata-price=\"[^\"]*\"[^>]*>([^<]+)<", page)
    prices = product.get("prices") if isinstance(product.get("prices"), dict) else {}
    offers = ld.get("offers") if isinstance(ld.get("offers"), dict) else {}
    return money(prices.get("rawPrice")) or (money(shown.group(1)) if shown else None) or money(offers.get("price")) or money(meta(page, "product:price:amount"))


def quantity(page: str) -> int | None:
    found = re.search(r"(?is)<p\b[^>]*>\s*([^<]*(?:left|متبق|نفد|out of stock)[^<]*)</p>", page)
    return stock_count(found.group(1)) if found else None


async def scrape(url: str, http: httpx.AsyncClient) -> Listing:
    english_url, arabic_url = page_urls(url)
    _, english = await get_text(http, english_url, _DOMAINS)
    try:
        arabic = (await get_text(http, arabic_url, _DOMAINS))[1]
    except ImportProblem:
        arabic = ""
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
                quantity=simple.get("stock") if isinstance(simple.get("stock"), int) else None,
                photos=list(listing.photos),
            ))
    else:
        only = simples[0] if simples else {}
        listing.variants.append(ImportedVariant(
            sku=clean_title(only.get("sku")) or sku, color_name=listing.color_name, color_name_ar=listing.color_name_ar,
            price=shown_price, quantity=stock, photos=list(listing.photos),
        ))
    return listing
