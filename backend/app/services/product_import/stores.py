"""Store pages ("Add store"): the product links on one page of a seller's store, and the next page's address.

* Amazon Egypt: a seller's results (``amazon.eg/s?me=<seller>``), or any results page (``/s?k=…``). Each result is a
  ``data-component-type="s-search-result"`` element with its ASIN; the next page is the "Next" link of the pager.
* Noon: a seller's store (``noon.com/egypt-en/p-86264/``), or a category / search page. Read from the catalogue data
  its own pages load (``/_svc/catalog/api/v3/u/<path>?page=N``: its ``hits`` and ``nbPages``), else the product links
  in the page.

Pages are fetched with ``get_text``, so they come from our server or, when the store refuses it, from the person's
browser (``CapturedPages``) exactly like a product's pages.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

from .web import STORES, ImportProblem, attr, get_text, host_in

#: At most this many pages of one store, and this many products in one import.
MAX_STORE_PAGES = 40
MAX_STORE_PRODUCTS = 500

_ASIN = re.compile(r"^[A-Z0-9]{10}$")
_RESULT_TAG = re.compile(r"<div\b[^>]*>", re.I)
_DP_LINK = re.compile(r"/(?:dp|gp/product)/([A-Z0-9]{10})(?=[/?\"'#])", re.I)
_NOON_LOCALE = re.compile(r"^[a-z]+-(?:en|ar)$")
_NOON_PRODUCT = re.compile(r"/((?:[a-z]+-(?:en|ar))/)?([\w%.-]+)/([A-Z0-9]{8,})/p/?(?=[\"'?#]|$)")
_NOON_HEADERS = {"x-platform": "web", "x-content": "desktop", "x-mp": "noon", "Accept": "application/json, text/plain, */*"}


@dataclass
class StorePage:
    """One store page: its products (links the product importer reads) and the next page, if any."""
    links: list[str] = field(default_factory=list)
    next_url: str | None = None


def store_kind(url: str) -> str | None:
    """"amazon" / "noon" for a store page these readers can list, else None (a product page is not a store)."""
    try:
        parsed = urlparse((url or "").strip())
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    if host_in(parsed.hostname, STORES["amazon"]):
        return "amazon" if parsed.path.rstrip("/").endswith("/s") or parsed.path == "/s" else None
    if host_in(parsed.hostname, STORES["noon"]):
        parts = [part for part in parsed.path.split("/") if part]
        if not parts or "p" in parts or parts[0].startswith("_svc"):
            return None  # a product page (…/<SKU>/p/) or the catalogue itself
        return "noon"
    return None


async def read_store_page(http, url: str) -> StorePage:
    kind = store_kind(url)
    if kind == "amazon":
        return await _amazon(http, url)
    if kind == "noon":
        return await _noon(http, url)
    raise ImportProblem("unsupported_store", "Paste a store page from Amazon (a seller's results) or Noon (a store or category).")


# ---- Amazon ---------------------------------------------------------------------------------------------------------

def amazon_results(page: str) -> list[str]:
    """The ASINs of a results page, in order: its search results, else every product link on it."""
    asins: list[str] = []
    for tag in _RESULT_TAG.findall(page or ""):
        if (attr(tag, "data-component-type") or "") != "s-search-result":
            continue
        asin = (attr(tag, "data-asin") or "").upper()
        if _ASIN.match(asin) and asin not in asins:
            asins.append(asin)
    if not asins:
        for asin in _DP_LINK.findall(page or ""):
            if asin.upper() not in asins:
                asins.append(asin.upper())
    return asins


def amazon_next(page: str, url: str) -> str | None:
    """The pager's "Next" link (not when it is disabled on the last page)."""
    for tag in re.findall(r"<a\b[^>]*>", page or "", re.I):
        classes = attr(tag, "class") or ""
        if "s-pagination-next" in classes and "s-pagination-disabled" not in classes and attr(tag, "href"):
            return urljoin(url, attr(tag, "href"))
    return None


async def _amazon(http, url: str) -> StorePage:
    final, page = await get_text(http, url, STORES["amazon"])
    origin = f"{urlparse(final).scheme}://{urlparse(final).netloc}"
    return StorePage([f"{origin}/dp/{asin}" for asin in amazon_results(page)], amazon_next(page, final))


# ---- Noon -----------------------------------------------------------------------------------------------------------

def _noon_parts(url: str) -> tuple[str, str, int, dict]:
    """(locale, path after the locale, page number, the rest of the query) of a Noon store link."""
    parsed = urlparse(url)
    parts = [part for part in parsed.path.split("/") if part]
    locale = parts[0] if parts and _NOON_LOCALE.match(parts[0]) else "egypt-en"
    rest = parts[1:] if parts and parts[0] == locale else parts
    query = {key: values[-1] for key, values in parse_qs(parsed.query).items()}
    page = int(query.pop("page", "1") or 1) if str(query.get("page", "1")).isdigit() else 1
    return locale, "/".join(rest) + "/", max(page, 1), query


def noon_hits(data) -> tuple[list[tuple[str, str]], int]:
    """((slug, SKU) of each product, number of pages) of the catalogue's answer for a listing."""
    hits = data.get("hits") if isinstance(data, dict) else None
    found = []
    for hit in hits if isinstance(hits, list) else []:
        if isinstance(hit, dict) and isinstance(hit.get("sku"), str) and hit["sku"].strip():
            found.append((str(hit.get("url") or "item").strip("/") or "item", hit["sku"].strip()))
    pages = data.get("nbPages") if isinstance(data, dict) else None
    return found, int(pages) if isinstance(pages, int) and pages > 0 else 1


async def _noon(http, url: str) -> StorePage:
    locale, path, page, query = _noon_parts(url)
    country = {"egypt": "eg", "uae": "ae", "saudi": "sa"}.get(locale.split("-")[0], "eg")
    language = locale.split("-")[1]
    headers = {**_NOON_HEADERS, "x-locale": f"{language}-{country}"}
    api = f"https://www.noon.com/_svc/catalog/api/v3/u/{path}?{urlencode({**query, 'page': page, 'limit': 50})}"
    links: list[str] = []
    pages = 1
    try:
        _, body = await get_text(http, api, STORES["noon"], headers)
        hits, pages = noon_hits(json.loads(body))
        links = [f"https://www.noon.com/{locale}/{slug}/{sku}/p/" for slug, sku in hits]
    except ImportProblem as problem:
        if problem.reason == "not_captured":  # from the browser: the catalogue data first, the page only if that fails
            raise
    except ValueError:
        pass
    if not links:  # the store's own page: its product links
        _, html = await get_text(http, f"https://www.noon.com/{locale}/{path}?{urlencode({**query, 'page': page})}", STORES["noon"])
        seen = set()
        for _, slug, sku in _NOON_PRODUCT.findall(html):
            if sku not in seen:
                seen.add(sku)
                links.append(f"https://www.noon.com/{locale}/{slug}/{sku}/p/")
        pages = page + 1 if links else page  # no page count here: try the next page until one is empty
    next_url = None
    if links and page < pages:
        next_url = f"https://www.noon.com/{locale}/{path}?{urlencode({**query, 'page': page + 1})}"
    return StorePage(links, next_url)
