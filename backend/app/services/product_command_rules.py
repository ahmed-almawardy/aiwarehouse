"""Deterministic parsing for explicit, numeric catalog update instructions.

The model may still help interpret uncommon requests, but values used for a
catalog write are extracted deterministically whenever the user gives a
numeric set/increase/decrease instruction. This avoids turning comparisons
("more than 500") into an accidental exact quantity of 500.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

_DIGIT_TRANSLATION = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹",
    "01234567890123456789",
)
_DIACRITICS_RE = re.compile(r"[\u064b-\u065f\u0670\u0640]")
_NUMBER = r"(?P<number>\d[\d,٬]*(?:\.\d+)?)"

_CREATE_RE = re.compile(
    r"\b(create|add\s+(?:a\s+)?new|save\s+(?:a\s+)?new|register\s+(?:a\s+)?new)\b|"
    r"(انشئ|انشاء|اضف\s+(?:منتج|هذا المنتج)|إضافة\s+(?:منتج|هذا المنتج)|"
    r"اضافة\s+(?:منتج|هذا المنتج)|احفظ\s+(?:ال)?منتج|سجل\s+(?:ال)?منتج)",
    re.IGNORECASE,
)
_UPDATE_RE = re.compile(
    r"\b(update|change|modify|edit|set|adjust|increase|decrease|raise|lower|"
    r"boost|reduce|restock|re-stock|replenish|stock)\b|"
    r"(حد[ثّث]|تعديل|عد[لّل]|غي[رّ]|اجعل|اضبط|زود|زد|ارفع|خفض|قلل|انقص|"
    r"زيادة|تغيير|حدث|خزن|خزّن|اعد تخزين|اعادة تخزين|إعادة تخزين)",
    re.IGNORECASE,
)
_EXPLICIT_MUTATION_VERB_RE = re.compile(
    r"\b(update|change|modify|edit|set|adjust|increase|decrease|raise|lower|"
    r"boost|reduce|restock|re-stock|replenish)\b|"
    r"(حد[ثّث]|تعديل|عد[لّل]|غي[رّ]|اجعل|اضبط|زود|زد|ارفع|خفض|قلل|انقص|"
    r"زيادة|تغيير|حدث|خزن|خزّن|اعد تخزين|اعادة تخزين|إعادة تخزين)",
    re.IGNORECASE,
)
_QUANTITY_CUE_RE = re.compile(
    r"\b(quantity|qty|stock|inventory|units|restock|re-stock|replenish)\b|"
    r"(الكمية|كمية|المخزون|مخزون|عدد الوحدات|العدد|القطع|عدد|قطع|كميه|الكميه|المتوفر|المخزون الحالي)",
    re.IGNORECASE,
)
_PRICE_CUE_RE = re.compile(
    r"\b(price|cost)\b|(السعر|سعر|الثمن)", re.IGNORECASE
)
_COMPARISON_RE = re.compile(
    r"\b(more than|greater than|higher than|over|above|at least|exceed(?:s)?)\b|"
    r"(اكثر من|أكثر من|اكتر من|أكبر من|اكبر من|اعلى من|أعلى من|فوق|على الاقل|على الأقل)",
    re.IGNORECASE,
)
_STOCK_ACTION_RE = re.compile(
    r"\b(restock|re-stock|replenish|stock\s+(?:the\s+)?(?:product|item)|"
    r"(?:receive|allocate|transfer|move|add)\s+(?:new\s+)?(?:stock|inventory)|"
    r"put\s+(?:the\s+)?(?:product|item)\s+back\s+in\s+stock|"
    r"make\s+(?:(?:the\s+)?(?:product|item)|it|this)\s+in\s+stock|"
    r"mark\s+(?:(?:the\s+)?(?:product|item)|it|this)\s+as\s+in\s+stock)\b|"
    r"(اعادة\s+تخزين|اعد\s+تخزين|خزن|خزّن|استلام\s+(?:ال)?مخزون|استلم\s+(?:ال)?مخزون|"
    r"تخصيص\s+(?:ال)?مخزون|نقل\s+(?:ال)?مخزون|رجع\s+(?:ال)?منتج\s+للمخزون|"
    r"اجعل\s+(?:ال)?منتج\s+متوفر|اجعل\s+(?:ال)?منتج\s+في\s+المخزون)",
    re.IGNORECASE,
)


def normalize_command_text(value: str) -> str:
    value = (value or "").translate(_DIGIT_TRANSLATION)
    value = value.replace("٬", ",").replace("٫", ".").replace("ـ", "")
    value = _DIACRITICS_RE.sub("", value)
    # Normalize common Arabic letter variants without translating the message.
    return value.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي"}))


def extract_color_and_merchant(message: str) -> dict[str, str | None]:
    """Extract clearly labelled color and merchant values without guessing."""
    raw = (message or "").strip()
    normalized = normalize_command_text(raw)
    result: dict[str, str | None] = {"color_name": None, "color_hex": None, "merchant_identifier": None}
    hex_match = re.search(r"#[0-9a-fA-F]{6}", raw)
    if hex_match:
        result["color_hex"] = hex_match.group(0).upper()

    # Explicitly labelled custom merchant names support dealers added later.
    custom_merchant = re.search(
        r"(?:merchant|dealer|platform|التاجر|المنصة|الموزع)\s*(?:is|=|:|هو|هي)?\s*([A-Za-z0-9][A-Za-z0-9 &._'-]{1,100})",
        raw, re.IGNORECASE,
    )
    if custom_merchant:
        candidate = re.split(r"[,;。]", custom_merchant.group(1), maxsplit=1)[0].strip()
        candidate = re.sub(r"\s+(?:with|by|quantity|stock|price|color|colour|لون|كمية|سعر)\b.*$", "", candidate, flags=re.I).strip()
        if candidate:
            result["merchant_identifier"] = candidate
    else:
        known_merchants = [
            ("Amazon Egypt", ("amazon egypt", "amazon", "امازون مصر", "أمازون مصر", "امازون", "أمازون")),
            ("Noon", ("noon", "نون")),
            ("Jumia", ("jumia", "جوميا")),
            ("Website", ("website", "web store", "الموقع الالكتروني", "الموقع الإلكتروني", "الموقع")),
        ]
        for canonical, aliases in known_merchants:
            if any(re.search(rf"(?<![\w]){re.escape(alias)}(?![\w])", normalized, re.I) for alias in aliases):
                result["merchant_identifier"] = canonical
                break

    # Color must be explicitly labelled to avoid mistaking a name/merchant for a color.
    color_match = re.search(
        r"(?:color|colour|product color|لون(?: المنتج)?)\s*(?:is|=|:|هو|هي)?\s*([A-Za-zء-ي\s-]{2,50})",
        raw, re.IGNORECASE,
    )
    if color_match:
        candidate = color_match.group(1).strip()
        candidate = re.split(r"[,;]|\s+(?:merchant|dealer|platform|at|to|for|on|price|quantity|stock|sku|barcode|التاجر|المنصة|بسعر|كمية|المخزون|لدى|عند|للتاجر|في|الي|إلى)\b", candidate, maxsplit=1, flags=re.I)[0].strip()
        if candidate:
            result["color_name"] = candidate[:80]
    if result["color_name"] is None and result["color_hex"] is not None:
        result["color_name"] = result["color_hex"]
    return result



def resolve_color_hex(color_name: str | None, color_hex: str | None = None) -> str | None:
    """Return a validated explicit hex or a conservative common-color mapping."""
    if color_hex and re.fullmatch(r"#[0-9A-Fa-f]{6}", color_hex.strip()):
        return color_hex.strip().upper()
    if not color_name:
        return None
    key = normalize_command_text(color_name).strip().casefold()
    mapping = {
        "black": "#000000", "اسود": "#000000", "white": "#FFFFFF", "ابيض": "#FFFFFF",
        "red": "#D32F2F", "احمر": "#D32F2F", "blue": "#1976D2", "ازرق": "#1976D2",
        "green": "#388E3C", "اخضر": "#388E3C", "yellow": "#FBC02D", "اصفر": "#FBC02D",
        "orange": "#F57C00", "برتقالي": "#F57C00", "purple": "#7B1FA2", "بنفسجي": "#7B1FA2",
        "pink": "#EC407A", "وردي": "#EC407A", "brown": "#795548", "بني": "#795548",
        "gray": "#808080", "grey": "#808080", "رمادي": "#808080",
        "navy": "#1A237E", "navy blue": "#1A237E", "كحلي": "#1A237E", "beige": "#D7CCC8", "بيج": "#D7CCC8",
        "silver": "#C0C0C0", "فضي": "#C0C0C0", "gold": "#D4AF37", "ذهبي": "#D4AF37",
        "cream": "#FFFDD0", "كريمي": "#FFFDD0", "ivory": "#FFFFF0", "عاجي": "#FFFFF0",
        "charcoal": "#36454F", "فحمي": "#36454F", "teal": "#008080", "تركواز": "#008080",
        "cyan": "#00BCD4", "سماوي": "#00BCD4", "burgundy": "#800020", "نبيتي": "#800020",
        # Common electronics/furniture finish names. These map the user's
        # requested finish, not the color observed in the uploaded photograph.
        "rose gold": "#B76E79", "روز جولد": "#B76E79",
        "graphite": "#383838", "graphite gray": "#53565A", "graphite grey": "#53565A",
        "space gray": "#535150", "space grey": "#535150", "titanium": "#878681",
        "champagne": "#F7E7CE", "bronze": "#CD7F32", "copper": "#B87333",
        "lavender": "#E6E6FA", "mint": "#98FF98", "olive": "#808000",
        "turquoise": "#40E0D0", "maroon": "#800000", "magenta": "#FF00FF",
        "light blue": "#ADD8E6", "dark blue": "#00008B", "dark green": "#006400",
        "off white": "#FAF9F6", "off-white": "#FAF9F6",
    }
    return mapping.get(key)


def select_product_color(
    *,
    explicit_color_name: str | None = None,
    explicit_color_hex: str | None = None,
    detected_color_name: str | None = None,
    detected_color_hex: str | None = None,
    detected_color_confidence: float = 0.0,
) -> tuple[str | None, str | None, str]:
    """Choose a ProductProp color with a strict user-over-vision precedence.

    An explicitly supplied color always wins. When the user supplies a name
    without HEX, resolve known names locally; never borrow the photograph's HEX
    because it may represent a different detected color. If no user color is
    supplied, accept the AI-detected color only when confidence and HEX are
    valid. The returned source is ``user``, ``vision`` or ``missing``.
    """
    user_name = (explicit_color_name or "").strip() or None
    user_hex = (explicit_color_hex or "").strip().upper() or None
    if user_name or user_hex:
        chosen_name = user_name or user_hex
        chosen_hex = resolve_color_hex(chosen_name, user_hex)
        return chosen_name[:80] if chosen_name else None, chosen_hex, "user"

    detected_name = (detected_color_name or "").strip()
    detected_hex = (detected_color_hex or "").strip().upper()
    try:
        confidence = float(detected_color_confidence)
    except (TypeError, ValueError):
        confidence = 0.0
    if (
        detected_name
        and detected_name.casefold() not in {"unknown", "uncertain", "غير معروف"}
        and re.fullmatch(r"#[0-9A-F]{6}", detected_hex)
        and confidence >= 0.65
    ):
        return detected_name[:80], detected_hex, "vision"
    return None, None, "missing"

def resolve_batch_color(
    *,
    explicit_color_name: str | None = None,
    explicit_color_hex: str | None = None,
    detected_color_name: str | None = None,
    detected_color_hex: str | None = None,
    detected_color_confidence: float = 0.0,
    existing_color_name: str | None = None,
    existing_color_hex: str | None = None,
    product_color_name: str | None = None,
    product_color_hex: str | None = None,
) -> tuple[str, str, str]:
    """Resolve an optional batch color: user, confident photo, existing, fallback.

    Batch rows require a color value in the current schema, but callers must not
    ask the user for one. Unknown colors keep their label and use neutral gray.
    """
    name, hex_value, source = select_product_color(
        explicit_color_name=explicit_color_name,
        explicit_color_hex=explicit_color_hex,
        detected_color_name=detected_color_name,
        detected_color_hex=detected_color_hex,
        detected_color_confidence=detected_color_confidence,
    )
    if name:
        return name[:80], (hex_value or resolve_color_hex(name) or "#808080").upper(), source

    fallback_name = (existing_color_name or product_color_name or "غير محدد").strip()[:80]
    fallback_hex = (
        resolve_color_hex(fallback_name, existing_color_hex)
        or resolve_color_hex(product_color_name, product_color_hex)
        or resolve_color_hex(fallback_name)
        or "#808080"
    )
    return fallback_name or "غير محدد", fallback_hex.upper(), "existing_or_default"


def _parse_number(raw: str, *, integer: bool) -> int | Decimal | None:
    token = raw.replace(",", "").replace("٬", "").strip()
    try:
        value = Decimal(token)
    except (InvalidOperation, ValueError):
        return None
    if not value.is_finite() or value < 0:
        return None
    if integer:
        if value != value.to_integral_value():
            return None
        parsed = int(value)
        return parsed if parsed <= 2_147_483_647 else None
    if value > Decimal("9999999999.99"):
        return None
    return value.quantize(Decimal("0.01"))


def _extract_delta(text: str) -> int | None:
    # Arabic restock verbs may not contain an explicit quantity noun such as
    # "stock" or "quantity"; the stock-action phrase itself is sufficient.
    if not _QUANTITY_CUE_RE.search(text) and not _STOCK_ACTION_RE.search(text):
        return None

    patterns: tuple[tuple[str, int], ...] = (
        # Explicit restock commands mean add units to existing stock.
        (rf"\b(?:restock|re-stock|replenish)\b.{{0,55}}\b(?:by|with)\s*{_NUMBER}", 1),
        (rf"\bput\s+(?:the\s+)?(?:product|item)\s+back\s+in\s+stock\s+(?:by|with)\s*{_NUMBER}", 1),
        (rf"\bmake\s+(?:(?:the\s+)?(?:product|item)|it|this)\s+in\s+stock\s+(?:by|with)\s*{_NUMBER}", 1),
        (rf"\bmark\s+(?:(?:the\s+)?(?:product|item)|it|this)\s+as\s+in\s+stock\s+(?:by|with)\s*{_NUMBER}", 1),
        (rf"\bstock\s+(?:the\s+)?(?:product|item)\s+(?:by|with)\s*{_NUMBER}", 1),
        # English: increase quantity by 500 / reduce stock by 20.
        (rf"\b(?:increase|raise|boost|add)\b.{{0,35}}\b(?:quantity|qty|stock|inventory)\b.{{0,20}}\bby\s*{_NUMBER}", 1),
        (rf"\b(?:decrease|lower|reduce|subtract)\b.{{0,35}}\b(?:quantity|qty|stock|inventory)\b.{{0,20}}\bby\s*{_NUMBER}", -1),
        # English: quantity more by 500 / quantity less by 20.
        (rf"\b(?:quantity|qty|stock|inventory)\b.{{0,30}}\b(?:more|greater|higher|increase|increased)\s+by\s*{_NUMBER}", 1),
        (rf"\b(?:quantity|qty|stock|inventory)\b.{{0,30}}\b(?:less|lower|decrease|decreased)\s+by\s*{_NUMBER}", -1),
        (rf"\badd\s*{_NUMBER}\s+to\s+(?:the\s+)?(?:quantity|qty|stock|inventory)\b", 1),
        (rf"\bsubtract\s*{_NUMBER}\s+from\s+(?:the\s+)?(?:quantity|qty|stock|inventory)\b", -1),
        # Arabic restocking: أعد تخزين المنتج بـ 50 / خزّن 50 وحدة.
        (rf"(?:اعادة\s+تخزين|اعد\s+تخزين|خزن)(?:\s+(?:ال)?منتج)?\s*(?:بمقدار|ب|بـ|عدد)\s*{_NUMBER}", 1),
        (rf"(?:اعادة\s+تخزين|اعد\s+تخزين|خزن)(?:\s+(?:ال)?منتج)?\s+{_NUMBER}(?:\s+وحدة)?", 1),
        (rf"رجع\s+(?:ال)?منتج\s+للمخزون\s*(?:بمقدار|ب|بـ|عدد)\s*{_NUMBER}", 1),
        # Arabic: زود الكمية بمقدار 500 / قلل المخزون بمقدار 20.
        (rf"(?:زود|زد|ارفع|رفع|زيادة|اكثر|اكتر|اكبر)\s*(?:ال)?(?:كمية|الكمية|مخزون|المخزون)?\s*(?:بمقدار|ب|بـ)\s*{_NUMBER}", 1),
        (rf"(?:قلل|انقص|خفض|نقص)\s*(?:ال)?(?:كمية|الكمية|مخزون|المخزون)?\s*(?:بمقدار|ب|بـ)\s*{_NUMBER}", -1),
        # Arabic: حدّث الكمية لتكون أكبر بـ 500.
        (rf"(?:اكثر|اكتر|اكبر)\s*(?:بمقدار|ب|بـ)\s*{_NUMBER}", 1),
        (rf"(?:اقل|اصغر)\s*(?:بمقدار|ب|بـ)\s*{_NUMBER}", -1),
        (rf"اضف\s*{_NUMBER}\s*(?:الي|الى)\s*(?:ال)?(?:كمية|الكمية|مخزون|المخزون)", 1),
    )
    for pattern, sign in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            parsed = _parse_number(match.group("number"), integer=True)
            if parsed is not None and parsed != 0:
                return sign * parsed
    return None


def _extract_price_delta(text: str) -> Decimal | None:
    """Extract a relative money change, e.g. 'increase price with 50'.

    Unlike an exact price target ("set price to 500"), this returns a signed
    delta that must be added to the price read from the locked database row.
    Percent-based changes are deliberately not inferred here.
    """
    if not _PRICE_CUE_RE.search(text):
        return None

    patterns: tuple[tuple[str, int], ...] = (
        # English: increase/raise the price by|with 50; decrease price by 10.
        (rf"\b(?:increase|raise|boost|add|update|change|modify|adjust)\b.{{0,30}}\b(?:the\s+)?(?:price|cost)\b.{{0,20}}\b(?:by|with)\s*{_NUMBER}(?!\s*%)", 1),
        (rf"\b(?:decrease|lower|reduce|subtract)\b.{{0,30}}\b(?:the\s+)?(?:price|cost)\b.{{0,20}}\b(?:by|with)\s*{_NUMBER}(?!\s*%)", -1),
        # English alternative: price increase/decrease by 50.
        (rf"\b(?:price|cost)\b.{{0,20}}\b(?:increase|increased|raise|raised|higher|more)\s+by\s*{_NUMBER}(?!\s*%)", 1),
        (rf"\b(?:price|cost)\b.{{0,20}}\b(?:decrease|decreased|lower|lowered|less)\s+by\s*{_NUMBER}(?!\s*%)", -1),
        # Arabic: زوّد السعر بـ 50 / ارفع السعر بمقدار 50.
        (rf"(?:زود|زد|ارفع|رفع|زيادة|عدل|غير|حدث)\s*(?:ال)?(?:سعر|السعر|ثمن|الثمن)(?:\s+المنتج)?\s*(?:بمقدار|ب|بـ)\s*{_NUMBER}(?!\s*%)", 1),
        (rf"(?:قلل|انقص|خفض|نقص)\s*(?:ال)?(?:سعر|السعر|ثمن|الثمن)(?:\s+المنتج)?\s*(?:بمقدار|ب|بـ)\s*{_NUMBER}(?!\s*%)", -1),
        # Arabic alternative: السعر يزيد/ينقص بمقدار 50.
        (rf"(?:سعر|السعر|ثمن|الثمن)\s*(?:يزيد|زائد|اعلى|أعلى)\s*(?:بمقدار|ب|بـ)\s*{_NUMBER}(?!\s*%)", 1),
        (rf"(?:سعر|السعر|ثمن|الثمن)\s*(?:ينقص|اقل|أقل|منخفض)\s*(?:بمقدار|ب|بـ)\s*{_NUMBER}(?!\s*%)", -1),
    )
    for pattern, sign in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            parsed = _parse_number(match.group("number"), integer=False)
            if parsed is not None and parsed != 0:
                return parsed if sign > 0 else -parsed
    return None


def _has_comparison_target(text: str) -> bool:
    return bool(_QUANTITY_CUE_RE.search(text) and _COMPARISON_RE.search(text))


def _extract_field_number(text: str, *, field: str) -> int | Decimal | None:
    cue = _QUANTITY_CUE_RE if field == "quantity" else _PRICE_CUE_RE
    integer = field == "quantity"
    for match in cue.finditer(text):
        tail = text[match.end(): match.end() + 90]
        # For "from 150 to 500", the intended new value is the last number.
        # For "from 150 to 500", the intended new value is the last number.
        captures = re.findall(
            r"(?:from|من)\s*(\d[\d,٬]*(?:\.\d+)?)\s*(?:to|الى|الي|إلى)\s*(\d[\d,٬]*(?:\.\d+)?)",
            tail,
            re.IGNORECASE,
        )
        if captures:
            parsed = _parse_number(captures[-1][-1], integer=integer)
            if parsed is not None:
                return parsed

        # The exact target must follow the field label; a comparison phrase is
        # intentionally not parsed as a set operation.
        connector = r"(?:\s|=|:|is|to|at|as|be|become|set\s+to|ال|الي|الى|إلى|لـ?|لتكون|لتصبح|تصبح|تكون|هي|ب|بقيمة|بمقدار)*"
        number_match = re.match(connector + _NUMBER, tail, re.IGNORECASE)
        if number_match:
            parsed = _parse_number(number_match.group("number"), integer=integer)
            if parsed is not None:
                return parsed
    return None


def _currency(text: str, default_currency: str) -> str:
    currency_patterns = (
        ("USD", r"\b(?:USD|dollars?)\b|\$|دولار"),
        ("EUR", r"\b(?:EUR|euros?)\b|€|يورو"),
        ("EGP", r"\b(?:EGP|LE|L\.E)\b|جنيه"),
        ("GBP", r"\b(?:GBP|pounds?)\b|£|جنيه استرليني"),
        ("SAR", r"\bSAR\b|ريال سعودي"),
        ("AED", r"\bAED\b|درهم اماراتي|درهم إماراتي"),
        ("JOD", r"\bJOD\b|دينار اردني|دينار أردني"),
        ("KWD", r"\bKWD\b|دينار كويتي"),
        ("QAR", r"\bQAR\b|ريال قطري"),
        ("OMR", r"\bOMR\b|ريال عماني|ريال عُماني"),
        ("BHD", r"\bBHD\b|دينار بحريني"),
        ("CAD", r"\bCAD\b|\bCanadian dollars?\b"),
        ("AUD", r"\bAUD\b|\bAustralian dollars?\b"),
    )
    for code, pattern in currency_patterns:
        if re.search(pattern, text, re.IGNORECASE):
            return code
    return (default_currency or "EGP").strip().upper()


def is_explicit_stock_action(message: str) -> bool:
    """Return True for an explicit receipt/restock/allocation instruction.

    These are inventory movements, not commercial edits to a ProductProp batch.
    """
    return bool(_STOCK_ACTION_RE.search(normalize_command_text(message or "")))


def chat_update_requires_new_batch(
    action: str | None,
    message: str,
    *,
    explicit_new_batch: bool = False,
    photo_receipt: bool = False,
) -> bool:
    """Decide whether a chatbot product command must append a ProductProp.

    Any ordinary product update is a new commercial batch. Explicit restock/
    stock commands are inventory movements and are handled separately.
    """
    return bool(
        explicit_new_batch
        or action == "create"
        or photo_receipt
        or (action == "update" and not is_explicit_stock_action(message))
    )


def is_explicit_product_update_request(message: str, *, default_currency: str = "EGP") -> bool:
    """Return True for a deterministic, explicit mutation request.

    Used by the chat HTTP boundary to route text-only product updates (including
    stock/restock commands) from the default photo-search mode to the database
    assistant. It deliberately does not route questions or pending-create values.
    """
    normalized = normalize_command_text(message)
    command = parse_explicit_product_command(message, default_currency=default_currency)
    if not command or command.get("action") != "update":
        return False
    # A question such as "what is the current stock?" contains a stock noun
    # but is not a mutation. Route only explicit verbs or dedicated restock
    # phrases to the database write assistant.
    return bool(_EXPLICIT_MUTATION_VERB_RE.search(normalized) or _STOCK_ACTION_RE.search(normalized))


def parse_explicit_product_command(message: str, *, default_currency: str = "EGP") -> dict[str, Any] | None:
    """Parse explicit product create/update instructions without calling an LLM.

    Returns ``None`` when there is no unambiguous create/update intent so the
    normal assistant parser may handle other natural-language requests.
    """
    text = normalize_command_text(message)
    has_quantity = bool(_QUANTITY_CUE_RE.search(text))
    stock_action = bool(_STOCK_ACTION_RE.search(text))
    is_update = bool(_UPDATE_RE.search(text)) or stock_action or (
        has_quantity and bool(re.search(r"\b(add|increase|decrease|subtract)\b", text, re.I))
    )
    is_create = bool(_CREATE_RE.search(text)) and not is_update
    if not (is_update or is_create):
        return None

    result: dict[str, Any] = {
        "action": "update" if is_update else "create",
        "price": None,
        "price_delta": None,
        "quantity": None,
        "quantity_delta": None,
        **extract_color_and_merchant(message),
        "currency": _currency(text, default_currency),
    }

    # if is_update:
    #     delta = _extract_delta(text)
    #     if delta is not None:
    #         result["quantity_delta"] = delta
    #     elif _has_comparison_target(text):
    #         result["needs_clarification"] = True
    #         result["clarification_message"] = (
    #             "هل تقصد زيادة الكمية بمقدار محدد أم تعيينها إلى قيمة محددة؟ "
    #             "اكتب القيمة النهائية المطلوبة، لأن عبارة «أكثر من» تحدد شرطاً ولا تحدد كمية دقيقة."
    #         )
    #     else:
    #         result["quantity"] = _extract_field_number(text, field="quantity")
    #
    #     price_delta = _extract_price_delta(text)
    #     if price_delta is not None:
    #         result["price_delta"] = price_delta
    #     else:
    #         result["price"] = _extract_field_number(text, field="price")
    #     if stock_action and result["quantity"] is None and result["quantity_delta"] is None:
    #         # A stock verb without an explicit amount must never degrade into a
    #         # price edit merely because the user also supplied batch selectors.
    #         result["needs_clarification"] = True
    #         result["clarification_message"] = (
    #             "يمكنني استلام المخزون، لكن أحتاج عدد الوحدات أولاً. "
    #             "أرسل الكمية مع التاجر المستلم؛ لم يتم تغيير المخزون أو تعديل السعر واللون."
    #         )
    #     elif (
    #         result["quantity"] is None
    #         and result["quantity_delta"] is None
    #         and result["price"] is None
    #         and result["price_delta"] is None
    #     ):
    #         result.setdefault("needs_clarification", True)
    #         result.setdefault(
    #             "clarification_message",
    #             "اذكر القيمة الدقيقة الجديدة للسعر أو الكمية. لم يتم تغيير بيانات المنتج.",
    #         )
    # else:
    result["price"] = _extract_field_number(text, field="price")
    result["quantity"] = _extract_field_number(text, field="quantity")

    if (result["price"] is not None or result["price_delta"] is not None) and not re.fullmatch(r"[A-Z]{3}", str(result["currency"])):
        result["currency_error"] = "رمز العملة غير صالح. استخدم رمزاً من ثلاثة أحرف مثل EGP أو USD أو EUR."
    return result


def format_catalog_update_message(result: dict[str, Any]) -> str | None:
    """Build deterministic user feedback for an update/clarification result."""
    update = result.get("catalog_update") or {}
    status = update.get("status")
    if status == "needs_clarification":
        return str(update.get("message") or "يرجى تحديد القيمة الدقيقة المطلوبة. لم يتم تغيير المنتج.")
    if status == "rejected":
        return str(update.get("message") or result.get("message") or "لم يتم تحديث المنتج بسبب تعارض أو قيمة غير صالحة.")
    if status in {"not_applied", "permission_denied", "not_requested", "sold"}:
        return str(result.get("message") or update.get("message") or "لم يتم تغيير بيانات المنتج.")
    if status != "updated":
        return None

    product = result.get("product")
    if not isinstance(product, dict):
        products = result.get("products") or []
        product = products[0] if products and isinstance(products[0], dict) else {}
    name = product.get("name") or "المنتج"
    parts: list[str] = [f"تم تحديث {name} بنجاح."]
    stock_movements = update.get("stock_movements") or []
    for movement in stock_movements:
        delta = int(movement.get("quantity_delta") or 0)
        operation = "استلام" if delta > 0 else "خصم" if delta < 0 else "تعديل"
        batch_label = (
            f"{movement.get('price')} {movement.get('currency', '')} / {movement.get('color_name', '')}"
            if movement.get("price") is not None else f"دفعة {movement.get('product_prop_id')}"
        )
        parts.append(
            f"{operation} {abs(delta)} وحدة في {movement.get('merchant_name') or 'التاجر المحدد'} "
            f"ضمن دفعة {batch_label}؛ رصيد التاجر لهذه الدفعة {movement.get('merchant_quantity_after')}، "
            f"وكمية الدفعة الإجمالية {movement.get('batch_quantity')}."
        )
    if stock_movements and update.get("quantity_after") is not None:
        parts.append(f"إجمالي مخزون المنتج عبر جميع الدفعات: {update['quantity_after']} وحدة.")
    if not stock_movements and update.get("quantity_delta") is not None:
        delta = int(update["quantity_delta"])
        operation = "زيادة" if delta > 0 else "خصم"
        parts.append(
            f"تمت {operation} الكمية بمقدار {abs(delta)} وحدة؛ "
            f"الكمية الجديدة {update.get('quantity_after', product.get('quantity'))}."
        )
    elif not stock_movements and update.get("quantity_after") is not None:
        parts.append(f"الكمية الجديدة: {update['quantity_after']}.")
    if update.get("price_delta") is not None:
        delta = Decimal(str(update["price_delta"]))
        operation = "زيادة" if delta > 0 else "خصم"
        parts.append(
            f"تمت {operation} السعر بمقدار {abs(delta):.2f}؛ "
            f"السعر الجديد {update.get('price_after', product.get('price'))} {product.get('currency', '')}."
        )
    if update.get("price_after") is not None:
        if update.get("price_delta") is None:
            parts.append(f"السعر الجديد: {update['price_after']} {product.get('currency', '')}.")
    return " ".join(parts)
