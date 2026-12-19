"""What a store page gave us: the product and its variants. Any field a store does not show stays empty (skipped)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

from app.speedups.store_pages import unique_values

MAX_VARIANTS = 50
MAX_PHOTOS = 20
MAX_VIDEOS = 10


@dataclass
class ImportedVariant:
    sku: str | None = None
    color_name: str | None = None
    color_name_ar: str | None = None
    #: The variant's other choices that are neither its colour, size nor style ("2" of "Number of Items"; a storage …):
    #: its label, kept apart from the colour name.
    options: str | None = None
    options_ar: str | None = None
    size: str | None = None
    style: str | None = None
    price: Decimal | None = None
    quantity: int | None = None
    photos: list[str] = field(default_factory=list)
    videos: list[str] = field(default_factory=list)
    #: The variant's own page in the store (Amazon: its ASIN, Noon: its colour), else the product's.
    url: str | None = None


@dataclass
class Listing:
    source: str
    url: str
    name: str | None = None
    name_ar: str | None = None
    brand: str | None = None
    #: The store's category (its most specific breadcrumb), for the product's Category.
    category: str | None = None
    description_en: str | None = None
    description_ar: str | None = None
    #: Colour of a product without colour choices (from its specifications).
    color_name: str | None = None
    color_name_ar: str | None = None
    photos: list[str] = field(default_factory=list)
    videos: list[str] = field(default_factory=list)
    variants: list[ImportedVariant] = field(default_factory=list)
    #: Things worth telling the user (i18n codes): more variants than fit, videos that are streams …
    notes: set[str] = field(default_factory=set)


def unique(values, limit: int | None = None) -> list[str]:
    """Non-empty values in order, without repeats, at most ``limit`` (compiled: app/speedups/store_pages)."""
    return unique_values(values, -1 if limit is None else limit)


_AMAZON_PHOTO = re.compile(r"media-amazon\.com/images/[A-Z]/([^./?#]+)")
_JUMIA_PHOTO = re.compile(r"jumia\.is/.*?(/product/[^?#]+)")
_PHOTO_SIZE = re.compile(r"(?:_[SU][LXYS]|fit-in/)(\d{2,4})")


def photo_key(url: str) -> str:
    """The store's photo behind an address. One photo has many addresses, one per size: Amazon's
    ``…/I/71abc._AC_SL1500_.jpg`` and ``…/I/71abc._AC_.jpg`` (its id), Jumia's ``…/fit-in/500x500/…/product/50/1/1.jpg``
    (its product path); otherwise the address without its query."""
    if found := _AMAZON_PHOTO.search(url):
        return f"amazon:{found.group(1)}"
    if found := _JUMIA_PHOTO.search(url):
        return f"jumia:{found.group(1)}"
    return url.split("#", 1)[0].split("?", 1)[0]


def _photo_size(url: str) -> int:
    return max((int(size) for size in _PHOTO_SIZE.findall(url)), default=0)


def unique_photos(urls, limit: int | None = MAX_PHOTOS) -> list[str]:
    """Each photo once, where it first appears, at the largest size listed for it (the same photo at another size is a
    repeat, not another photo)."""
    best: dict[str, str] = {}
    for url in urls:
        if url:
            key = photo_key(url)
            if key not in best or _photo_size(url) > _photo_size(best[key]):
                best[key] = url  # replacing a value keeps the key's place
    return list(best.values())[:limit]


def describe(bullets: list[str], body: str | None) -> str | None:
    """A description from a store's bullet points ("• …" lines) and its description text."""
    lines = [f"• {line.strip().lstrip('•·-–— ').strip()}" for line in bullets if line.strip()]
    parts = ["\n".join(lines), (body or "").strip()]
    value = "\n\n".join(part for part in parts if part)
    return value or None
