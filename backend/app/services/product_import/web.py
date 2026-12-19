"""Fetching store pages and reading them: allow-listed HTTPS only, small HTML/JSON helpers (no HTML parser dependency).

Only the three stores (and their image/video hosts for media) can be reached, on every redirect hop, so a pasted link
cannot make the server call anything else.

Store pages are fetched like Chrome fetches them (curl_cffi: Chrome's TLS and HTTP/2 fingerprint and headers). The stores'
bot protection stalls or drops plain Python clients, so without it an import usually fails with "could not reach the
store". Media files come from the stores' image hosts with httpx. Every failure says exactly what happened (host, HTTP
status or network error) and is logged.
"""
from __future__ import annotations

import html as html_lib
import json
import logging
import re
from collections import OrderedDict
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Iterable
from urllib.parse import urljoin, urlparse

import httpx

# Compiled with Cython when built.
from app.speedups.store_pages import find_ci, json_end

try:  # Chrome's fingerprint for store pages (see above); without it, plain httpx.
    from curl_cffi.requests import AsyncSession as BrowserSession
except ImportError:  # pragma: no cover - the package is in requirements.txt
    BrowserSession = None

logger = logging.getLogger("app.product_import")
if BrowserSession is None:  # pragma: no cover - says loudly why imports fail on a server built without it
    logger.warning(
        "product import: curl_cffi is not installed, so store pages are fetched with plain httpx, which Amazon and Noon "
        "usually block or stall. Rebuild the API image so requirements.txt is installed (docker compose build api).")
STORES = {"amazon": ("amazon.eg", "amzn.eu", "amzn.to", "amzn.eg"), "noon": ("noon.com",), "jumia": ("jumia.com.eg",)}
MEDIA_HOSTS = ("media-amazon.com", "ssl-images-amazon.com", "nooncdn.com", "jumia.is")
PAGE_LIMIT = 8 * 1024 * 1024
TIMEOUT = httpx.Timeout(25.0, connect=10.0)
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,ar;q=0.8",
    "Accept-Encoding": "gzip, deflate",
}
# Tests swap in an httpx.MockTransport.
TRANSPORT: httpx.AsyncBaseTransport | None = None


class ImportProblem(Exception):
    """Why a link could not be imported: ``reason`` is a code the frontend translates."""

    def __init__(self, reason: str, message: str, status: int = 422):
        super().__init__(message)
        self.reason, self.message, self.status = reason, message, status


def host_in(host: str | None, domains: Iterable[str]) -> bool:
    host = (host or "").lower().rstrip(".")
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def source_of(url: str) -> str | None:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return None
    return next((name for name, domains in STORES.items() if host_in(parsed.hostname, domains)), None)


class StoreClient(httpx.AsyncClient):
    """httpx for media, plus a Chrome-like session for store pages (one per import, so cookies carry between pages)."""

    browser: Any = None

    async def __aexit__(self, *args):
        await self.close_browser()
        return await super().__aexit__(*args)

    async def aclose(self):
        await self.close_browser()
        await super().aclose()

    async def close_browser(self):
        if self.browser is not None:
            browser, self.browser = self.browser, None
            await browser.close()


def client() -> StoreClient:
    http = StoreClient(timeout=TIMEOUT, headers=HEADERS, follow_redirects=False, transport=TRANSPORT)
    if BrowserSession is not None and TRANSPORT is None:  # tests answer through httpx.MockTransport
        http.browser = BrowserSession(impersonate="chrome", timeout=30)
    return http


def _allowed(url: str, domains: tuple[str, ...]) -> str:
    """The URL to request (http upgraded to https), or ImportProblem when it leaves the allowed hosts."""
    parsed = urlparse(url)
    if parsed.scheme == "http" and host_in(parsed.hostname, domains):
        return parsed._replace(scheme="https").geturl()
    if parsed.scheme != "https" or not host_in(parsed.hostname, domains):
        raise ImportProblem("unsupported_url", "This link leads outside Amazon, Noon and Jumia.")
    return url


def _unreachable(url: str, error: Exception) -> ImportProblem:
    host = urlparse(url).hostname
    detail = str(error).strip().splitlines()[0][:200] if str(error).strip() else ""
    logger.warning("product import: %s did not answer: %s: %s", url, type(error).__name__, detail)
    return ImportProblem("fetch_failed", f"{host} did not answer ({type(error).__name__}{': ' + detail if detail else ''}).", 502)


def _page_problem(url: str, status: int, text: str) -> ImportProblem | None:
    """Why a store's answer is not a usable page, or None."""
    host = urlparse(url).hostname
    if status in (403, 429, 503) or is_captcha(text):
        logger.warning("product import: %s refused the request (HTTP %s, captcha=%s)", url, status, is_captcha(text))
        return ImportProblem("store_blocked", f"{host} refused the request (HTTP {status}{', captcha' if is_captcha(text) else ''}).", 502)
    if status in (404, 410):
        return ImportProblem("not_a_product", f"{host} says this product does not exist (HTTP {status}).", 422)
    if status >= 400:
        logger.warning("product import: %s answered HTTP %s", url, status)
        return ImportProblem("fetch_failed", f"{host} answered HTTP {status}.", 502)
    return None


async def _browser_get(http: StoreClient, url: str, domains: tuple[str, ...], headers: dict | None) -> tuple[str, str]:
    extra = {"Accept-Language": HEADERS["Accept-Language"], **(headers or {})}
    for _ in range(6):
        url = _allowed(url, domains)
        try:
            response = await http.browser.get(url, headers=extra, allow_redirects=False)
        except Exception as error:  # curl_cffi.requests.RequestsError: DNS, connect, TLS, timeout …
            raise _unreachable(url, error) from error
        location = response.headers.get("location")
        if response.status_code in (301, 302, 303, 307, 308) and location:
            url = urljoin(url, location)
            continue
        text = response.content[:PAGE_LIMIT].decode(response.encoding or "utf-8", errors="replace")
        problem = _page_problem(url, response.status_code, text)
        if problem:
            raise problem
        return url, text
    raise ImportProblem("fetch_failed", f"{urlparse(url).hostname} redirected too many times.", 502)


async def open_stream(http: httpx.AsyncClient, url: str, domains: Iterable[str], headers: dict | None = None) -> httpx.Response:
    """GET ``url`` following up to 5 redirects, each one HTTPS on an allowed host. The caller closes the response."""
    domains = tuple(domains)
    for _ in range(6):
        url = _allowed(url, domains)
        try:
            response = await http.send(http.build_request("GET", url, headers=headers), stream=True)
        except httpx.HTTPError as error:
            raise _unreachable(url, error) from error
        if response.is_redirect and response.headers.get("location"):
            await response.aclose()
            url = urljoin(url, response.headers["location"])
            continue
        return response
    raise ImportProblem("fetch_failed", f"{urlparse(url).hostname} redirected too many times.", 502)


class CapturedPages:
    """Pages the person's own browser fetched for this import ("Send to AI Warehouse", used when a store refuses our
    server). The store readers ask for pages exactly as when the server fetches them: one this browser sent is answered
    from it, and every one not sent yet is listed in ``missing`` for the browser to fetch, after which the import runs
    again. The browser fetches without the person's store cookies first (their store account is left untouched); a page
    the store refused that way is asked for once more with them."""

    browser = None

    def __init__(self, pages: dict[str, dict] | None = None):
        self.pages = pages or {}
        self.missing: dict[str, dict] = {}

    @staticmethod
    def key(url: str, headers: dict | None = None) -> str:
        """One page: its address, plus the language header Noon's catalogue answers by."""
        locale = (headers or {}).get("x-locale")
        return f"{url}|{locale}" if locale else url

    def get(self, url: str, domains: tuple[str, ...], headers: dict | None) -> tuple[str, str]:
        url = _allowed(url, domains)
        key = self.key(url, headers)
        page = self.pages.get(key)
        if page is None:
            return self._ask(key, url, headers, cookies=False)
        status, text = int(page.get("status") or 0), str(page.get("text") or "")
        problem = (ImportProblem("fetch_failed", f"{urlparse(url).hostname} could not be opened in the browser.", 502)
                   if status == 0 else _page_problem(url, status, text))
        if problem and problem.reason in ("store_blocked", "fetch_failed") and not page.get("cookies"):
            return self._ask(key, url, headers, cookies=True)
        if problem:
            raise problem
        return url, text

    def _ask(self, key: str, url: str, headers: dict | None, cookies: bool):
        self.missing[key] = {"key": key, "url": url, "headers": dict(headers or {}), "cookies": cookies}
        raise ImportProblem("not_captured", f"{url} is not in the pages the browser sent yet.", 424)


async def page_or_empty(http: httpx.AsyncClient, url: str, domains: Iterable[str]) -> str:
    """A page the import can do without (the Arabic one): its text, or "" when the store does not give it."""
    try:
        return (await get_text(http, url, domains))[1]
    except ImportProblem:
        return ""


async def get_text(http: httpx.AsyncClient, url: str, domains: Iterable[str], headers: dict | None = None) -> tuple[str, str]:
    """(final url, body text) of a page; a store's error page raises ImportProblem."""
    if isinstance(http, CapturedPages):
        return http.get(url, tuple(domains), headers)
    if getattr(http, "browser", None) is not None:
        return await _browser_get(http, url, tuple(domains), headers)
    response = await open_stream(http, url, domains, headers)
    try:
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body += chunk
            if len(body) > PAGE_LIMIT:
                break
        text = bytes(body).decode(response.encoding or "utf-8", errors="replace")
        problem = _page_problem(str(response.url), response.status_code, text)
        if problem:
            raise problem
        return str(response.url), text
    finally:
        await response.aclose()


def is_captcha(text: str) -> bool:
    head = text[:200_000]
    return any(marker in head for marker in ("validateCaptcha", "api-services-support@amazon.com", "Type the characters you see", "captcha-delivery.com"))


# ---- reading HTML ---------------------------------------------------------------------------------------------------

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


#: Lower-cased copies of the pages being read (a page is read by a dozen lookups; it is lowered once).
_LOWERED: OrderedDict[int, tuple[str, str | None]] = OrderedDict()
_LOWERED_KEEP = 8


def _lowered(html: str) -> str | None:
    """``html`` with its letters lower-cased, kept for the next lookups on the same page; None when lowering changes
    its length (a rare letter such as "İ" becomes two), so a position in the copy is not the same in the page."""
    kept = _LOWERED.get(id(html))
    if kept is not None and kept[0] is html:
        return kept[1]
    lowered = html.lower()
    copy = lowered if len(lowered) == len(html) else None
    _LOWERED[id(html)] = (html, copy)
    while len(_LOWERED) > _LOWERED_KEEP:
        try:
            _LOWERED.popitem(last=False)
        except KeyError:  # another thread (a job in the API) emptied it meanwhile
            break
    return copy


def _start_tag(html: str, pattern: re.Pattern, hint: str, start: int) -> re.Match | None:
    """The same as ``pattern.search(html, start)`` for a start-tag pattern that always contains ``hint`` (an id or a
    class name, letters' case ignored): instead of trying the pattern at every tag of a megabyte page, only the tags
    around each place the hint appears are tried. The places are found in a lower-cased copy of the page (once per
    page), else by the compiled ``find_ci``."""
    hint = hint.lower()
    lowered = _lowered(html)
    find = (lambda at: lowered.find(hint, at)) if lowered is not None else (lambda at: find_ci(html, hint, at))
    at = find(start)
    while at >= 0:
        # A start tag runs to the first ">", so one holding the hint starts after the last ">" before it; "<" may also
        # appear inside a tag, so every "<" from there is a possible start, the earliest first (as the plain search).
        opening = html.find("<", max(html.rfind(">", start, at) + 1, start), at)
        while opening >= 0:
            found = pattern.match(html, opening)
            if found:
                return found
            opening = html.find("<", opening + 1, at)
        at = find(at + 1)
    return None


def element(html: str, attribute: str, start: int = 0, hint: str | None = None) -> str | None:
    """Inner HTML of the first element whose start tag matches the regex ``attribute`` (balanced on its own tag name).
    ``hint``: a word every match contains (the id or class name): only the tags around it are tried (much faster)."""
    if not html:
        return None
    pattern = re.compile(r"<([a-zA-Z][\w:-]*)\s[^>]*?" + attribute + r"[^>]*>", re.I | re.S)
    opening = pattern.search(html, start) if hint is None else _start_tag(html, pattern, hint, start)
    if not opening:
        return None
    tag = opening.group(1).lower()
    if tag in _VOID or opening.group(0).endswith("/>"):
        return ""
    depth, position = 1, opening.end()
    for match in re.compile(rf"<(/?){tag}\b[^>]*?(/?)>", re.I).finditer(html, position):
        if match.group(1):
            depth -= 1
        elif not match.group(2):
            depth += 1
        if depth == 0:
            return html[position:match.start()]
    return html[position:]


def by_id(html: str | None, id_: str) -> str | None:
    return element(html or "", rf"""\bid\s*=\s*["']{re.escape(id_)}["']""", hint=id_)


def by_class(html: str | None, name: str, start: int = 0) -> str | None:
    return element(html or "", rf"""\bclass\s*=\s*["'](?:[^"']*\s)?{re.escape(name)}(?:\s[^"']*)?["']""", start, hint=name)


def text(fragment: str | None) -> str:
    """Readable text of an HTML fragment: one line per paragraph / list item, spaces collapsed."""
    if not fragment:
        return ""
    value = re.sub(r"(?is)<(script|style|noscript|template)\b.*?</\1>", " ", fragment)
    value = re.sub(r"(?i)<br\s*/?>|</(?:p|div|li|h\d|tr|ul|ol|table)>", "\n", value)
    value = html_lib.unescape(re.sub(r"<[^>]+>", " ", value))
    lines = (" ".join(line.split()) for line in value.splitlines())
    return "\n".join(line for line in lines if line)


def items(fragment: str | None, tag: str = "li") -> list[str]:
    found = re.findall(rf"(?is)<{tag}\b[^>]*>(.*?)</{tag}>", fragment or "")
    return [value for value in (text(item).replace("\n", " ") for item in found) if value]


def attr(tag_html: str, name: str) -> str | None:
    match = re.search(rf"""\b{name}\s*=\s*(["'])(.*?)\1""", tag_html, re.S | re.I)
    return html_lib.unescape(match.group(2)) if match else None


def meta(html: str, name: str) -> str | None:
    for tag in re.findall(r"<meta\b[^>]*>", html or "", re.I):
        if name in ((attr(tag, "property") or ""), (attr(tag, "name") or ""), (attr(tag, "itemprop") or "")):
            content = attr(tag, "content")
            if content and content.strip():
                return content.strip()
    return None


def json_value(text_: str, start: int) -> Any | None:
    """Parse the JSON object or array that begins at ``start``; None when it is not valid JSON."""
    end = json_end(text_, start, PAGE_LIMIT)  # the scan runs compiled (app/speedups/store_pages)
    if end < 0:
        return None
    try:
        return json.loads(text_[start:end])
    except ValueError:
        return None


def json_after(text_: str | None, marker: str, start: int = 0) -> Any | None:
    """The JSON value written right after ``marker`` (``"key" : {...}``, ``window.X = [...]``)."""
    if not text_:
        return None
    position = text_.find(marker, start)
    while position >= 0:
        index = position + len(marker)
        while index < len(text_) and text_[index] in " \t\r\n:=":
            index += 1
        value = json_value(text_, index)
        if value is not None:
            return value
        position = text_.find(marker, position + 1)
    return None


def find_dict(value: Any, test: Callable[[dict], bool], depth: int = 0) -> dict | None:
    """The first dict (depth-first) inside a JSON value that passes ``test``."""
    if depth > 40:
        return None
    if isinstance(value, dict):
        if test(value):
            return value
        children = value.values()
    elif isinstance(value, list):
        children = value
    else:
        return None
    for child in children:
        found = find_dict(child, test, depth + 1)
        if found is not None:
            return found
    return None


def json_ld_product(html: str | None) -> dict:
    """The schema.org Product of a page (JSON-LD), or {}."""
    for block in re.findall(r"""(?is)<script[^>]+application/ld\+json[^>]*>(.*?)</script>""", html or ""):
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        found = find_dict(data, lambda item: str(item.get("@type", "")).lower() in ("product", "['product']") or item.get("@type") == ["Product"])
        if found:
            return found
    return {}


def json_ld_breadcrumbs(html: str | None) -> list[str]:
    """The names of a page's schema.org BreadcrumbList (JSON-LD), in order; [] when it has none."""
    for block in re.findall(r"""(?is)<script[^>]+application/ld\+json[^>]*>(.*?)</script>""", html or ""):
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        found = find_dict(data, lambda item: str(item.get("@type", "")).lower() == "breadcrumblist")
        elements = found.get("itemListElement") if found else None
        if isinstance(elements, list):
            ordered = sorted((item for item in elements if isinstance(item, dict)), key=lambda item: int(item.get("position") or 0))
            names = [item.get("name") or (item.get("item") or {}).get("name") if isinstance(item.get("item"), dict) else item.get("name")
                     for item in ordered]
            return [clean_title(name) for name in names if clean_title(name)]
    return []


_HOME = {"home", "homepage", "الرئيسية", "الصفحة الرئيسية", "all", "all categories", "كل الفئات"}


def category_from(trail, product_name: str | None = None) -> str | None:
    """The product's category from a store's breadcrumb trail: its most specific step (not "Home", not the product)."""
    name = (product_name or "").strip().lower()
    steps = [clean_title(step) for step in trail or []]
    steps = [step for step in steps if step and step.lower() not in _HOME and step.lower() != name and len(step) <= 80]
    return steps[-1] if steps else None


# ---- values ---------------------------------------------------------------------------------------------------------

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")
_ARABIC = re.compile(r"[؀-ۿ]")


def has_arabic(value: str | None) -> bool:
    """Text written in Arabic (a store's Arabic page shows the English text when it has no Arabic one)."""
    return bool(value and len(_ARABIC.findall(value)) >= 3)


def arabic_word(value: str | None) -> bool:
    return bool(value and _ARABIC.search(value))


def money(value: Any) -> Decimal | None:
    """1299 from "EGP 1,299.00", "1.299,00 ج.م." or 1299.0; None when there is no usable number."""
    if value is None or isinstance(value, bool):
        return None
    raw = str(value).translate(_DIGITS)
    match = re.search(r"\d[\d,.\s]*", raw)
    if not match:
        return None
    number = re.sub(r"\s", "", match.group(0)).rstrip(".,")
    if "," in number and "." in number:
        number = number.replace(",", "") if number.rfind(".") > number.rfind(",") else number.replace(".", "").replace(",", ".")
    elif "," in number:
        head, _, tail = number.rpartition(",")
        number = f"{head.replace(',', '')}.{tail}" if len(tail) in (1, 2) else number.replace(",", "")
    try:
        amount = Decimal(number).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None
    return amount if Decimal("0") < amount < Decimal("10000000000") else None


_STOCK = (
    re.compile(r"only\s+(\d+)\s+left", re.I),
    re.compile(r"(\d+)\s+(?:units?|items?|pieces?)\s+left", re.I),
    re.compile(r"(?:متبقي|متبقى|باقي|تبقى|يتبقى)\s*(?:فقط\s*)?(\d+)"),
    re.compile(r"(\d+)\s*(?:قطع|قطعة|وحدات|وحدة)?\s*(?:فقط\s*)?(?:متبقية|متبقي|متبقى|متاحة)"),
)
_OUT = re.compile(r"currently unavailable|out of stock|sold out|غير متوفر|غير متاح|نفدت|نفذت الكمية", re.I)


def units_left(value: str | None) -> int | None:
    """Units left when a text says how many ("Only 1 left in stock", "4 units left", "متبقي 3"), else None.

    Unlike ``stock_count`` it never reads "out of stock" (a whole page also lists other products).
    """
    raw = (value or "").translate(_DIGITS)
    for pattern in _STOCK:
        match = pattern.search(raw)
        if match:
            return int(match.group(1))
    return None


def page_units_left(page: str | None) -> int | None:
    """Units left as a page shows them to the person (its visible text, tags such as an icon inside the line ignored)."""
    return units_left(text(page)) if page else None


def stock_count(value: str | None) -> int | None:
    """Units left from an availability text ("Only 3 left in stock" -> 3, "Out of stock" -> 0), else None."""
    if not value:
        return None
    raw = value.translate(_DIGITS)
    for pattern in _STOCK:
        match = pattern.search(raw)
        if match:
            return int(match.group(1))
    return 0 if _OUT.search(raw) else None


def clean_title(value: Any) -> str | None:
    title = " ".join(str(value or "").split())
    return title or None
