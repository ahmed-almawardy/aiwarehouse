"""Noon (noon.com): the product's catalogue data in English and Arabic (the JSON its own pages load, else the data
embedded in the page, else its meta tags). Each colour is a product of its own; each size/storage inside it is a
variant with its own offer (price, stock)."""
from __future__ import annotations

import asyncio
import json
import re
from urllib.parse import parse_qs, urlparse

import httpx

from .listing import MAX_VARIANTS, MAX_VIDEOS, ImportedVariant, Listing, describe, unique, unique_photos
from .web import (
    json_ld_breadcrumbs,
    category_from,
    page_units_left,
    STORES, ImportProblem, arabic_word, clean_title, find_dict, get_text, has_arabic, json_after, json_ld_product, json_value, meta,
    money, stock_count, text,
)

_DOMAINS = STORES["noon"]
_COUNTRIES = {"egypt": "eg", "uae": "ae", "saudi": "sa"}
_CURRENCIES = {"eg": "EGP"}
IMAGE = "https://f.nooncdn.com/p/{key}.jpg"


def parse_url(url: str) -> tuple[str, str, str]:
    """(country code, SKU, page path after the locale) of a product link such as /egypt-en/<slug>/<SKU>/p/."""
    parts = [part for part in urlparse(url).path.split("/") if part]
    locale = parts[0] if parts and re.fullmatch(r"[a-z]+-(?:en|ar)", parts[0]) else "egypt-en"
    rest = parts[1:] if parts and parts[0] == locale else parts
    if "p" not in rest or rest.index("p") == 0:
        raise ImportProblem("not_a_product", "This Noon link is not a product page.")
    sku = rest[rest.index("p") - 1]
    return _COUNTRIES.get(locale.split("-")[0], "eg"), sku, "/".join(rest[:rest.index("p") + 1]) + "/"


def _is_product(item: dict) -> bool:
    return "product_title" in item and isinstance(item.get("product_title"), str)


def product_from_page(page: str) -> dict | None:
    """The product data embedded in a Noon page (Next.js data, or its streamed payload)."""
    data = json_after(page, 'id="__NEXT_DATA__" type="application/json">') or json_after(page, '__NEXT_DATA__" type="application/json">')
    found = find_dict(data, _is_product) if data is not None else None
    if found:
        return found
    chunks = []
    for raw in re.findall(r'self\.__next_f\.push\(\[\d+,\s*"((?:[^"\\]|\\.)*)"\]\)', page):
        try:
            chunks.append(json.loads(f'"{raw}"'))
        except ValueError:
            continue
    streamed = "".join(chunks) or page
    for match in re.finditer(r'"product_title"\s*:', streamed):
        position = match.start()
        for _ in range(60):  # the innermost object around the key is the product
            position = streamed.rfind("{", 0, position)
            if position < 0:
                break
            value = json_value(streamed, position)
            if isinstance(value, dict) and _is_product(value):
                return value
    return None


async def load_product(http: httpx.AsyncClient, path: str, language: str, country: str) -> dict | None:
    headers = {"x-locale": f"{language}-{country}", "x-platform": "web", "x-content": "desktop", "x-mp": "noon",
               "Accept": "application/json, text/plain, */*"}
    try:
        _, body = await get_text(http, f"https://www.noon.com/_svc/catalog/api/v3/u/{path}", _DOMAINS, headers)
        data = json.loads(body)
        found = find_dict(data, _is_product)
        if found:
            return _with_breadcrumbs(found, data)
    except ImportProblem as problem:
        if problem.reason == "not_captured":  # from the browser: the catalogue data first, the page only if that fails
            if language == "en":
                raise
            return None
    except ValueError:
        pass
    country_name = next((name for name, code in _COUNTRIES.items() if code == country), "egypt")
    try:
        _, page = await get_text(http, f"https://www.noon.com/{country_name}-{language}/{path}", _DOMAINS)
    except ImportProblem:
        if language == "en":
            raise
        return None
    found = product_from_page(page)
    if found is None and language == "en":
        found = _from_meta(page)
    if found is not None and not found.get("breadcrumbs"):
        found["breadcrumbs"] = json_ld_breadcrumbs(page)
    return found


def _with_breadcrumbs(product: dict, data) -> dict:
    """The catalogue answer keeps the breadcrumbs beside the product: copy them onto it (for its category)."""
    if not product.get("breadcrumbs"):
        holder = find_dict(data, lambda item: isinstance(item.get("breadcrumbs"), list) and bool(item.get("breadcrumbs")))
        if holder:
            product = {**product, "breadcrumbs": holder["breadcrumbs"]}
    return product


def _from_meta(page: str) -> dict | None:
    """The little a Noon page shows in its meta tags, in the catalogue's own field names."""
    ld = json_ld_product(page)
    title = clean_title(ld.get("name")) or clean_title(meta(page, "og:title"))
    if not title:
        return None
    images = unique_photos(re.findall(r"https://f\.nooncdn\.com/p/[^\"'\s?)]+\.(?:jpg|jpeg|png|webp)", page))
    offers = ld.get("offers") if isinstance(ld.get("offers"), dict) else {}
    price = meta(page, "product:price:amount") or offers.get("price")
    left = page_units_left(page)
    return {
        "product_title": title, "brand": (ld.get("brand") or {}).get("name") if isinstance(ld.get("brand"), dict) else ld.get("brand"),
        "long_description": ld.get("description") or meta(page, "og:description"), "image_urls": images,
        "variants": [{"sku": ld.get("sku"), "offers": [{"sale_price": price, "stock": left}]}],
    }


def images_of(product: dict) -> list[str]:
    keys = product.get("image_keys") or []
    urls = [key if str(key).startswith("http") else IMAGE.format(key=str(key).removesuffix(".jpg")) for key in keys if key]
    return unique_photos(urls + list(product.get("image_urls") or []))


def videos_of(product: dict) -> list[str]:
    return unique(re.findall(r"https://[^\"'\s]+?\.mp4", json.dumps(product)), MAX_VIDEOS)


def description_of(product: dict) -> str | None:
    bullets = [str(item) for item in product.get("feature_bullets") or [] if item]
    return describe(bullets, text(str(product.get("long_description") or "")))


def specification(product: dict, *codes: str) -> str | None:
    for item in product.get("specifications") or []:
        if isinstance(item, dict) and (str(item.get("code", "")).lower() in codes or str(item.get("name", "")).lower() in codes):
            return clean_title(item.get("value"))
    return None


def colour_options(product: dict) -> list[dict]:
    """The colour choices of a product (each a product with its own SKU), from its groups."""
    for group in product.get("groups") or []:
        if not isinstance(group, dict):
            continue
        label = f"{group.get('code', '')} {group.get('name', '')}".lower()
        if any(word in label for word in ("colour", "color", "اللون")):
            return [option for option in group.get("options") or [] if isinstance(option, dict) and option.get("sku")]
    return []


def offer_of(variant: dict, code: str | None = None) -> dict:
    """The offer the link points at (its ``?o=`` offer code), else the first one (the one Noon shows)."""
    offers = [offer for offer in variant.get("offers") or [] if isinstance(offer, dict)]
    chosen = next((offer for offer in offers if code and str(offer.get("offer_code") or "") == code), None)
    return chosen or (offers[0] if offers else {})


_STOCK_KEYS = ("stock", "stock_count", "stock_quantity", "available_quantity", "availableQuantity", "quantity")
_STOCK_TEXTS = ("stock_text", "stock_message", "low_stock_text", "stock_label", "availability")


def category_of(product: dict, name: str | None = None) -> str | None:
    """The product's category: the most specific step of its breadcrumbs, else its category name."""
    for key in ("breadcrumbs", "breadcrumb", "plp_breadcrumbs", "category_path"):
        trail = product.get(key)
        if isinstance(trail, list):
            steps = [item.get("name") or item.get("title") if isinstance(item, dict) else item for item in trail]
            found = category_from([step for step in steps if isinstance(step, str)], name)
            if found:
                return found
    for key in ("category_name", "category", "family", "product_type"):
        value = product.get(key)
        value = value.get("name") if isinstance(value, dict) else value
        if isinstance(value, str) and clean_title(value):
            return category_from([value], name)
    return None


def stock_of(offer: dict) -> int | None:
    """Units the offer has: its stock number ("Only 1 left in stock" on the page), a stock text, or 0 when it cannot be
    bought; None when Noon does not say."""
    for key in _STOCK_KEYS:
        value = offer.get(key)
        if isinstance(value, dict):
            value = next((value.get(name) for name in ("quantity", "value", "count") if value.get(name) is not None), None)
        if isinstance(value, str) and value.strip().isdigit():
            value = int(value.strip())
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
            return int(value)
    for key in _STOCK_TEXTS:
        found = stock_count(offer.get(key)) if isinstance(offer.get(key), str) else None
        if found is not None:
            return found
    return 0 if offer.get("is_buyable") is False else None


def _option_path(option: dict, code: str) -> str:
    """A colour option's page path, without the locale ("iphone-17/N70386261V/p/")."""
    path = str(option.get("url") or f"{code}/p/").strip("/").split("?")[0]
    return re.sub(r"^[a-z]+-(?:en|ar)/", "", path) + "/"


async def scrape(url: str, http: httpx.AsyncClient) -> Listing:
    country, sku, path = parse_url(url)
    offer_code = (parse_qs(urlparse(url).query).get("o") or [None])[0]  # the seller's offer the link shows
    # The Arabic product loads at the same time as the English one, and then alongside the other colours.
    arabic_product = asyncio.ensure_future(load_product(http, path, "ar", country))
    try:
        return await _read(url, country, sku, path, offer_code, http, arabic_product)
    finally:
        arabic_product.cancel()  # only when the English product failed: otherwise it has already been read


async def _read(url: str, country: str, sku: str, path: str, offer_code: str | None, http: httpx.AsyncClient,
                arabic_product: asyncio.Future) -> Listing:
    english = await load_product(http, path, "en", country)
    if not english:
        raise ImportProblem("not_a_product", "No product was found on this Noon page.")
    site = f"https://www.noon.com/{next(k for k, v in _COUNTRIES.items() if v == country)}-en/"
    listing = Listing(source="noon", url=f"{site}{path}")
    listing.name = clean_title(english.get("product_title"))
    brand = english.get("brand")
    listing.brand = clean_title(brand.get("name") if isinstance(brand, dict) else brand)
    listing.category = category_of(english, listing.name)
    listing.description_en = description_of(english)
    listing.photos, listing.videos = images_of(english), videos_of(english)
    listing.color_name = specification(english, "colour_name", "color_name", "colour", "color")
    currency_ok = _CURRENCIES.get(country) == "EGP"
    if not currency_ok:
        listing.notes.add("price_currency")

    options = colour_options(english) or [{"sku": english.get("sku") or sku, "name": listing.color_name}]
    products: dict[str, dict] = {sku: english, str(english.get("sku") or sku): english}
    limiter = asyncio.Semaphore(6)

    async def load(option: dict):
        code = str(option["sku"])
        if code in products:
            return
        async with limiter:
            option_path = _option_path(option, code)
            try:
                found = await load_product(http, option_path, "en", country)
            except ImportProblem:
                found = None
            if found:
                products[code] = found

    await asyncio.gather(*(load(option) for option in options))
    arabic = await arabic_product or {}
    listing.name_ar = clean_title(arabic.get("product_title")) if has_arabic(arabic.get("product_title")) else None
    description_ar = description_of(arabic) if arabic else None
    listing.description_ar = description_ar if has_arabic(description_ar) else None
    colour_ar = specification(arabic, "colour_name", "color_name", "اللون") if arabic else None
    listing.color_name_ar = colour_ar if arabic_word(colour_ar) else None
    names_ar = {str(option.get("sku")): option.get("name") for option in colour_options(arabic)}
    for option in options:
        code = str(option["sku"])
        product = products.get(code) or {}
        colour = clean_title(option.get("name")) or specification(product, "colour_name", "color_name", "colour", "color")
        colour_ar = names_ar.get(code) if arabic_word(names_ar.get(code)) else (listing.color_name_ar if len(options) == 1 else None)
        sizes = [item for item in product.get("variants") or [] if isinstance(item, dict)] or [{"sku": code}]
        gallery = images_of(product) or ([IMAGE.format(key=option["image_key"])] if option.get("image_key") else [])
        own_page = listing.url if products.get(code) is english else f"{site}{_option_path(option, code)}"
        for size in sizes:
            if len(listing.variants) >= MAX_VARIANTS:
                listing.notes.add("variants_limit")
                break
            offer = offer_of(size, offer_code)
            listing.variants.append(ImportedVariant(
                sku=clean_title(size.get("sku")) or code, color_name=colour, color_name_ar=colour_ar,
                options=clean_title(size.get("variant")) if len(sizes) > 1 else None,
                price=money(offer.get("sale_price") or offer.get("price")) if currency_ok else None,
                quantity=stock_of(offer), photos=gallery, videos=videos_of(product), url=own_page,
            ))
    return listing

