"""Deterministic parser for chat sale commands, e.g. ``sell to noon white 21 quantity price 50000 USD``.

Only the intent and the numbers are read here (quantity, price, currency, HEX color). Merchant and color
*words* are left in ``rest_text`` and resolved against the database by ``stock_sale``, so a model never
decides how much stock moves. A message that is not an imperative sale instruction returns ``None``.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from app.services.product_command_rules import _currency, normalize_command_text

_LEAD = (
    r"(?:(?:please|pls|kindly|now|then|can you|could you|would you|i want to|i would like to|i need to|let'?s|"
    r"من فضلك|لو سمحت|ممكن|عايز|عاوز|اريد)\s+)*"
)
_VERB = (
    r"(?:sell|sold|unstock|stock[\s-]*out|(?:remove|take|deduct)[\w\s]{0,20}?\b(?:stock|inventory)|"
    r"بيعلي|بيعها|بيعهم|بيع|بع|ابيع|(?:سحب|خصم|اخراج|طلع)\s+من\s+المخزون|نقص\s+المخزون)"
)
# The verb must open the message ("how does selling work?", "what is the sell price?" are not commands).
_START = re.compile(rf"^\s*{_LEAD}{_VERB}(?!\s+price\b)(?!\w)", re.IGNORECASE)

_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_CUR = (
    r"[$€£]|\b(?:USD|EUR|EGP|GBP|SAR|AED|JOD|KWD|QAR|OMR|BHD|CAD|AUD|LE)\b|ريال\s+(?:سعودي|قطري|عماني)|"
    r"درهم\s+اماراتي|دينار\s+(?:اردني|كويتي|بحريني)|جنيه\s+استرليني|جنيه|دولار|يورو"
)
_UNIT = r"(?:units?|pcs|pieces?|items?|quantity|qty|وحدة|وحدات|قطعة|قطع|حبة|حبات|كمية)"
_PRICE = [  # a price is introduced by a cue word or sits next to a currency
    rf"(?:\bprice|بسعر|السعر|سعر)(?:\s+(?:of|is|هو))?\s*[:=]?\s*(?:(?:{_CUR})\s*)?(?P<n>{_NUM})(?:\s*(?:{_CUR}))?",
    rf"(?:{_CUR})\s*(?P<n>{_NUM})(?![\w.])|(?<![\w.,])(?P<m>{_NUM})\s*(?:{_CUR})",
]
_QUANTITY = [rf"(?<![\w.,])(?P<n>{_NUM})\s*{_UNIT}(?!\w)", rf"(?<!\w){_UNIT}\s*[:=]?\s*(?P<n>{_NUM})(?![\w.])"]
_BARE_NUMBER = re.compile(rf"(?<![\w.,#])(?:{_NUM})(?![\w.])")
_ARABIC = re.compile(r"[؀-ۿ]")

_FILLER = set(
    "to for at from the this that it of and with in on all please pls kindly sell sold sale unstock stock out remove "
    "take deduct inventory unit units pcs piece pieces item items product quantity qty price each per color colour batch "
    "بيع بع ابيع بيعلي بيعها بيعهم الي عند ل لل للتاجر من المنتج هذا هذه لون باللون المخزون سحب خصم اخراج طلع نقص "
    "وحدة وحدات قطعة قطع حبة حبات كمية سعر بسعر السعر فضلك سمحت لو ممكن عايز عاوز اريد".split()
)


def is_sell_command_text(message: str) -> bool:
    """True for an explicit English/Arabic instruction to sell or remove stock."""
    return bool(_START.search(normalize_command_text(message or "")))


def sale_words(text: str | None) -> list[str]:
    """Words of ``text`` that are neither sale vocabulary nor numbers: the merchant and color names."""
    words = re.split(r"[\s,،;:()\-_/]+", normalize_command_text(text or "").casefold())
    return [w for w in words if w and w not in _FILLER and not re.fullmatch(r"[\d.,$€£#]+", w)]


def _take(pattern: str, text: str) -> tuple[list[str], str]:
    """Numbers captured by ``pattern`` (named groups) and ``text`` with every match removed."""
    found: list[str] = []

    def grab(match: re.Match) -> str:
        found.append(next(value for value in match.groupdict().values() if value))
        return " "

    return found, re.sub(pattern, grab, text, flags=re.IGNORECASE)


def parse_sale_command(message: str) -> dict | None:
    """Extract one sale instruction without executing it; ``None`` when ``message`` is not a sale."""
    text = normalize_command_text(message or "").replace("جنية", "جنيه")
    if not _START.search(text):
        return None
    lang = "ar" if _ARABIC.search(message) else "en"
    hex_match = re.search(r"#[0-9a-f]{6}", text, re.IGNORECASE)
    work = _START.sub(" ", text.replace(hex_match.group(0), " ") if hex_match else text, count=1)

    prices: list[str] = []
    for pattern in _PRICE:
        found, work = _take(pattern, work)
        prices += found
    quantities: list[str] = []
    for pattern in _QUANTITY:
        found, work = _take(pattern, work)
        quantities += found
    bare = _BARE_NUMBER.findall(work)
    quantities += bare
    work = _BARE_NUMBER.sub(" ", work)

    code = "GBP" if "جنيه استرليني" in text else _currency(text, "-")  # "-" = no currency was written
    code = None if code == "-" else code
    try:
        quantity = int(quantities[0]) if len(quantities) == 1 and quantities[0].isdigit() and int(quantities[0]) > 0 else None
        price = Decimal(prices[0].replace(",", "")).quantize(Decimal("0.01")) if len(prices) == 1 else None
    except InvalidOperation:
        quantity = price = None
    unclear = len(quantities) > 1 or len(prices) > 1 or (len(quantities) == 1 and quantity is None) or (len(prices) == 1 and price is None)
    return {
        "action": "sell",
        "sale_quantity": None if unclear else quantity,
        "sale_unit_price": None if unclear or price is None else format(price, ".2f"),
        "currency": code or None,
        "currency_explicit": bool(code),
        "color_hex": hex_match.group(0).upper() if hex_match else None,
        "rest_text": " ".join(work.split()),
        "lang": lang,
        "needs_clarification": unclear,
        "clarification_message": None if not unclear else (
            "اكتب كمية واحدة صحيحة أكبر من صفر وسعراً واحداً على الأكثر، مثال: بيع 21 وحدة لنون بسعر 50000. لم يتم بيع أي شيء."
            if lang == "ar" else
            "Write one whole quantity above zero and at most one price, for example: sell to noon 21 quantity price 50000. Nothing was sold."
        ),
    }
