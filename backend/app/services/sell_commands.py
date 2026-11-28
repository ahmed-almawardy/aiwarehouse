"""Deterministic parser for explicit sell/merchant-allocation chat commands."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from app.services.product_command_rules import extract_color_and_merchant, resolve_color_hex

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_NUMBER = r"(?P<number>\d[\d,٬]*(?:\.\d+)?)"
_SELL_VERB = re.compile(
    r"^\s*(?:please\s+)?(?:sell|unstock|transfer|move|allocate)\b|"
    r"^\s*(?:بيع|بع|حوّل|حول|انقل|نقل|صرف|خصم)\b",
    re.IGNORECASE,
)
_COLOR_HEX = {
    "white": "#FFFFFF", "ابيض": "#FFFFFF", "أبيض": "#FFFFFF",
    "black": "#000000", "اسود": "#000000", "أسود": "#000000",
    "red": "#D32F2F", "احمر": "#D32F2F", "أحمر": "#D32F2F",
    "blue": "#1976D2", "ازرق": "#1976D2", "أزرق": "#1976D2",
    "green": "#388E3C", "اخضر": "#388E3C", "أخضر": "#388E3C",
    "yellow": "#FBC02D", "اصفر": "#FBC02D", "أصفر": "#FBC02D",
    "orange": "#F57C00", "برتقالي": "#F57C00",
    "purple": "#7B1FA2", "بنفسجي": "#7B1FA2",
    "pink": "#EC407A", "وردي": "#EC407A",
    "brown": "#795548", "بني": "#795548",
    "gray": "#808080", "grey": "#808080", "رمادي": "#808080",
    "silver": "#C0C0C0", "فضي": "#C0C0C0",
    "gold": "#D4AF37", "ذهبي": "#D4AF37",
    "beige": "#D7CCC8", "بيج": "#D7CCC8",
    "navy": "#1A237E", "كحلي": "#1A237E",
    "rose gold": "#B76E79", "روز جولد": "#B76E79",
    "graphite": "#383838", "titanium": "#878681",
}


def _normalize(value: str) -> str:
    value = (value or "").translate(_DIGITS).replace("٬", ",").replace("٫", ".")
    return value.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي"}))


def _currency(text: str) -> tuple[str, bool]:
    patterns = (
        ("USD", r"\b(?:USD|dollars?)\b|\$|دولار"),
        ("EUR", r"\b(?:EUR|euros?)\b|€|يورو"),
        ("EGP", r"\b(?:EGP|LE|L\.E)\b|جنيه"),
        ("GBP", r"\bGBP\b|£|جنيه استرليني"),
        ("SAR", r"\bSAR\b|ريال سعودي"),
        ("AED", r"\bAED\b|درهم اماراتي|درهم إماراتي"),
        ("JOD", r"\bJOD\b|دينار اردني|دينار أردني"),
        ("KWD", r"\bKWD\b|دينار كويتي"),
        ("QAR", r"\bQAR\b|ريال قطري"),
        ("OMR", r"\bOMR\b|ريال عماني|ريال عُماني"),
        ("BHD", r"\bBHD\b|دينار بحريني"),
        ("CAD", r"\bCAD\b"),
        ("AUD", r"\bAUD\b"),
    )
    for code, pattern in patterns:
        if re.search(pattern, text, re.IGNORECASE):
            return code, True
    return "EGP", False


def _extract_merchant(message: str) -> str | None:
    attrs = extract_color_and_merchant(message)
    if attrs.get("merchant_identifier"):
        return attrs["merchant_identifier"]
    text = _normalize(message)
    # A custom merchant may be named after a normal preposition. Stop before
    # command attributes; the inventory service still validates it against the
    # active merchant directory and never creates merchants implicitly.
    match = re.search(r"\b(?:to|at|for)\s+([A-Za-z][A-Za-z0-9 &._'-]{0,79})", text, re.I)
    if match:
        candidate = match.group(1).strip()
        candidate = re.split(
            r"\s+(?:quantity|qty|units?|pieces?|price|cost|currency|color|colour|white|black|red|blue|green|yellow|orange|purple|pink|brown|gray|grey|silver|gold|beige|navy)\b|[,;]",
            candidate, maxsplit=1, flags=re.I,
        )[0].strip()
        candidate = re.sub(r"\s+\d[\d,]*(?:\.\d+)?$", "", candidate).strip()
        if candidate and candidate.casefold() not in {"any merchant", "any dealer", "any platform", "merchant", "dealer"}:
            return candidate
    match = re.search(r"(?:الى|الي|لدى|عند|للتاجر|المنصة)\s+([\u0600-\u06ffA-Za-z][\u0600-\u06ffA-Za-z0-9 &._'-]{0,79})", text, re.I)
    if match:
        candidate = re.split(r"\s+(?:كمية|عدد|وحده|وحدة|قطعة|قطع|سعر|السعر|لون|اللون)\b|[,;]", match.group(1), maxsplit=1)[0].strip()
        if candidate and candidate.casefold() not in {"اي تاجر", "أي تاجر", "تاجر", "منصة"}:
            return candidate
    return None


def _extract_color(message: str) -> tuple[str | None, str | None]:
    attrs = extract_color_and_merchant(message)
    if attrs.get("color_name"):
        name = attrs["color_name"].strip()
        return name, attrs.get("color_hex") or resolve_color_hex(name)
    text = _normalize(message).casefold()
    # Longest names first (e.g. rose gold before gold).
    for name in sorted(_COLOR_HEX, key=len, reverse=True):
        normalized_name = _normalize(name).casefold()
        if re.search(rf"(?<![\w]){re.escape(normalized_name)}(?![\w])", text):
            return name, _COLOR_HEX[name]
    hex_match = re.search(r"#[0-9a-fA-F]{6}", message)
    if hex_match:
        code = hex_match.group(0).upper()
        return code, code
    return None, None


def parse_sell_command(message: str, *, default_currency: str = "EGP") -> dict | None:
    """Parse sell/unstock as a transfer from unassigned batches to one merchant.

    No quantity + no colour means the oldest available batch in full.
    No quantity + colour means all available batches of that colour.
    A quantity means an exact FIFO allocation, optionally restricted by colour.
    """
    raw = (message or "").strip()
    if not raw or not _SELL_VERB.search(raw):
        return None

    normalized = _normalize(raw)
    merchant = _extract_merchant(raw)
    color_name, color_hex = _extract_color(raw)

    quantity = None
    quantity_patterns = (
        rf"\b(?:quantity|qty|units?|pieces?)\s*(?:is|of|=|:|to)?\s*{_NUMBER}",
        rf"{_NUMBER}\s*(?:quantity|qty|units?|pieces?)\b",
        rf"(?:كمية|عدد)\s*(?:هي|=|:|الى|الي)?\s*{_NUMBER}",
        rf"{_NUMBER}\s*(?:وحدة|وحده|قطعة|قطع)\b",
    )
    quantity_match = next(
        (match for pattern in quantity_patterns if (match := re.search(pattern, normalized, re.I))),
        None,
    )
    if quantity_match:
        number = quantity_match.group("number").replace(",", "")
        try:
            value = float(number)
            if value.is_integer() and 0 < value <= 2_147_483_647:
                quantity = int(value)
            else:
                return {
                    "action": "sell_to_merchant", "merchant_identifier": merchant,
                    "quantity": None, "color_name": color_name, "color_hex": color_hex,
                    "needs_clarification": True,
                    "clarification_message": "الكمية المطلوبة للبيع يجب أن تكون عدداً صحيحاً أكبر من صفر. لم يتم تغيير المخزون.",
                }
        except (TypeError, ValueError):
            return None

    price = None
    price_patterns = (
        rf"\b(?:price|cost)\s*(?:is|to|=|:)?\s*{_NUMBER}",
        rf"(?:السعر|سعر)\s*(?:هو|=|:|الى|الي|ب)?\s*{_NUMBER}",
    )
    price_match = next(
        (match for pattern in price_patterns if (match := re.search(pattern, normalized, re.I))),
        None,
    )
    if price_match:
        try:
            amount = Decimal(price_match.group("number").replace(",", "")).quantize(Decimal("0.01"))
            if not amount.is_finite() or amount < 0 or amount > Decimal("9999999999.99"):
                return None
            price = format(amount, ".2f")
        except (InvalidOperation, TypeError, ValueError):
            return None
    currency, currency_explicit = _currency(raw)
    if price is not None and not currency_explicit and price_match:
        # Accept any three-letter currency code immediately after the amount
        # (e.g. CNY, JPY, CHF), including an explicit "currency CNY" form.
        suffix = normalized[price_match.end():]
        code_match = re.match(r"\s+(?:currency\s*[:=]?\s*)?([A-Za-z]{3})\b", suffix, re.I)
        if code_match:
            currency = code_match.group(1).upper()
            currency_explicit = True
    if price is not None and not currency_explicit:
        currency = (default_currency or "EGP").upper()

    result = {
        "action": "sell_to_merchant",
        "merchant_identifier": merchant,
        "quantity": quantity,
        "color_name": color_name,
        "color_hex": color_hex,
        "price": price,
        "currency": currency if price is not None else None,
        "currency_explicit": currency_explicit,
        "needs_clarification": False,
    }
    if not merchant:
        result.update({
            "needs_clarification": True,
            "clarification_message": "إلى أي تاجر تريد نقل المخزون؟ اذكر اسم التاجر مثل Noon أو Amazon. لم يتم تغيير أي مخزون.",
        })
    return result
