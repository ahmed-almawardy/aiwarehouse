"""Single source of truth for matching a spoken/typed colour against a product batch.

Used by chat sales (stock_sale) and stock allocation (inventory) so both understand the same
phrases: whole words ("white" matches "Pearl White"), Arabic names ("ابيض" = white), and
well-known colour names via their HEX code.
"""
from __future__ import annotations

import re
from typing import Protocol

from app.services.product_command_rules import normalize_command_text, resolve_color_hex

AR_COLORS = {
    "اسود": "black", "ابيض": "white", "احمر": "red", "ازرق": "blue", "اخضر": "green", "اصفر": "yellow",
    "برتقالي": "orange", "بنفسجي": "purple", "وردي": "pink", "بني": "brown", "رمادي": "gray", "grey": "gray",
    "فضي": "silver", "ذهبي": "gold", "بيج": "beige", "كحلي": "navy",
}


class ColoredBatch(Protocol):
    color_name: str | None
    color_hex: str | None


def words(text: str | None) -> list[str]:
    """Normalised, case-folded words (digits/diacritics/letter variants unified)."""
    return [w for w in re.split(r"[\s,،;:()\-_/]+", normalize_command_text(text or "").casefold()) if w]


def _named(text: str | None) -> set[str]:
    return {AR_COLORS.get(word, word) for word in words(text)}


def color_matches(batch: ColoredBatch, phrase: str | None, color_hex: str | None) -> bool:
    """True when the batch has the requested colour: equal HEX, every word of the phrase in the
    batch colour name (Arabic names mapped), or the phrase's well-known HEX equals the batch HEX."""
    batch_hex = (batch.color_hex or "").upper()
    if color_hex and batch_hex == color_hex.upper():
        return True
    if not phrase:
        return False
    if _named(phrase) <= _named(batch.color_name):
        return True
    mapped_hex = resolve_color_hex(phrase)
    return bool(mapped_hex and batch_hex == mapped_hex)
