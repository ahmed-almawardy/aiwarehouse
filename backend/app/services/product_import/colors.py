"""The swatch (#RRGGBB) of an imported variant: from its colour name ("Mist Blue" -> blue), else from its photo
(the main colour that is not the photo's background)."""
from __future__ import annotations

import re
from io import BytesIO

from PIL import Image

_WORDS = {
    "black": "#111111", "jet black": "#0A0A0A", "midnight": "#1C2433", "white": "#FFFFFF", "off white": "#F5F5F0",
    "ivory": "#FFFFF0", "cream": "#FFFDD0", "starlight": "#F1EDE4", "beige": "#D9C3A0", "nude": "#E3BC9A",
    "grey": "#8E8E93", "gray": "#8E8E93", "dark grey": "#4A4A4F", "dark gray": "#4A4A4F", "light grey": "#C7C7CC",
    "light gray": "#C7C7CC", "space gray": "#535150", "space grey": "#535150", "graphite": "#41424C", "charcoal": "#36454F",
    "silver": "#C0C0C0", "titanium": "#8A8D8F", "gold": "#D4AF37", "rose gold": "#B76E79", "bronze": "#CD7F32",
    "copper": "#B87333", "brown": "#7B4B2A", "dark brown": "#4E2E1E", "coffee": "#6F4E37", "chocolate": "#5C3317",
    "khaki": "#C3B091", "tan": "#D2B48C", "camel": "#C19A6B", "red": "#D32F2F", "dark red": "#8B0000",
    "burgundy": "#800020", "maroon": "#800000", "wine": "#722F37", "pink": "#F48FB1", "hot pink": "#FF69B4",
    "fuchsia": "#FF00FF", "magenta": "#D81B60", "purple": "#7B1FA2", "violet": "#8F00FF", "lavender": "#B497D6",
    "lilac": "#C8A2C8", "mauve": "#B784A7", "blue": "#1E63D6", "dark blue": "#0D2E6E", "navy": "#1F2A5A",
    "navy blue": "#1F2A5A", "sky blue": "#87CEEB", "light blue": "#9CC9F5", "baby blue": "#A7C7E7", "royal blue": "#4169E1",
    "teal": "#008080", "turquoise": "#40E0D0", "aqua": "#00BCD4", "cyan": "#00BCD4", "mint": "#98D8C8",
    "green": "#2E7D32", "dark green": "#1B4D2B", "light green": "#90EE90", "olive": "#708238", "lime": "#9ACD32",
    "emerald": "#50C878", "sage": "#9CAF88", "yellow": "#FBC02D", "mustard": "#E1AD01", "orange": "#F57C00",
    "coral": "#FF7F50", "peach": "#FFCBA4", "salmon": "#FA8072",
    "أسود": "#111111", "اسود": "#111111", "أبيض": "#FFFFFF", "ابيض": "#FFFFFF", "رمادي": "#8E8E93", "فضي": "#C0C0C0",
    "ذهبي": "#D4AF37", "أحمر": "#D32F2F", "احمر": "#D32F2F", "أزرق": "#1E63D6", "ازرق": "#1E63D6", "كحلي": "#1F2A5A",
    "أخضر": "#2E7D32", "اخضر": "#2E7D32", "أصفر": "#FBC02D", "اصفر": "#FBC02D", "برتقالي": "#F57C00", "بني": "#7B4B2A",
    "بيج": "#D9C3A0", "وردي": "#F48FB1", "بمبي": "#F48FB1", "بنفسجي": "#7B1FA2", "موف": "#B784A7", "تركواز": "#40E0D0",
    "تركوازي": "#40E0D0", "زيتي": "#708238", "نبيتي": "#800020", "عنابي": "#800000", "كريمي": "#FFFDD0", "سماوي": "#87CEEB",
}
_BY_LENGTH = sorted(_WORDS, key=len, reverse=True)

#: The colour picker's names (app/utils/arabicColors.ts: the same list, kept equal by a check): a picked colour is
#: named after the nearest of these (CIE Lab distance), so a variant saved as "أسود" is found by "بيع الأسود".
PICKER_PALETTE = (
    ("أسود", "#000000"), ("أبيض", "#FFFFFF"), ("أوف وايت", "#FAF9F6"), ("عاجي", "#FFFFF0"), ("كريمي", "#FFFDD0"),
    ("رمادي", "#808080"), ("فضي", "#C0C0C0"), ("فحمي", "#36454F"), ("جرافيت", "#383838"), ("تيتانيوم", "#878681"),
    ("أحمر", "#D32F2F"), ("نبيتي", "#800020"), ("عنابي", "#800000"), ("وردي", "#EC407A"), ("روز جولد", "#B76E79"),
    ("فوشيا", "#FF00FF"), ("برتقالي", "#F57C00"), ("أصفر", "#FBC02D"), ("ذهبي", "#D4AF37"), ("شامبين", "#F7E7CE"),
    ("بيج", "#D7CCC8"), ("بني", "#795548"), ("برونزي", "#CD7F32"), ("نحاسي", "#B87333"), ("أخضر", "#388E3C"),
    ("أخضر غامق", "#006400"), ("زيتي", "#808000"), ("نعناعي", "#98FF98"), ("تركواز", "#008080"), ("سماوي", "#00BCD4"),
    ("لبني", "#ADD8E6"), ("أزرق", "#1976D2"), ("أزرق غامق", "#00008B"), ("كحلي", "#1A237E"), ("بنفسجي", "#7B1FA2"),
    ("لافندر", "#E6E6FA"),
    ("أحمر", "#FF0000"), ("أخضر", "#00FF00"), ("أزرق", "#0000FF"), ("برتقالي", "#FFA500"), ("ذهبي", "#FFD700"),
    ("بني", "#8B4513"), ("بيج", "#F5F5DC"), ("بنفسجي", "#8000FF"),
)


def _lab(hex_: str) -> tuple[float, float, float] | None:
    """CIE Lab (D65) of "#RRGGBB" (the same formulas as the picker's)."""
    found = re.fullmatch(r"#?([0-9a-fA-F]{6})", (hex_ or "").strip())
    if not found:
        return None
    value = int(found.group(1), 16)

    def linear(channel: int) -> float:
        c = channel / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (linear((value >> shift) & 255) for shift in (16, 8, 0))
    xyz = ((r * 0.4124 + g * 0.3576 + b * 0.1805) / 0.95047, r * 0.2126 + g * 0.7152 + b * 0.0722,
           (r * 0.0193 + g * 0.1192 + b * 0.9505) / 1.08883)
    fx, fy, fz = (t ** (1 / 3) if t > 216 / 24389 else (841 / 108) * t + 4 / 29 for t in xyz)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


_PICKER_LAB = [(name, _lab(hex_)) for name, hex_ in PICKER_PALETTE]


def picker_name(hex_: str | None) -> str:
    """The colour picker's (Arabic) name of "#RRGGBB", or "" when it is not a colour."""
    lab = _lab(hex_ or "")
    if lab is None:
        return ""
    return min(_PICKER_LAB, key=lambda entry: sum((a - b) ** 2 for a, b in zip(lab, entry[1])))[0]


def hex_from_name(name: str | None) -> str | None:
    """The swatch of a colour name: the whole name, else the longest colour word in it ("Mist Blue" -> blue)."""
    value = " ".join((name or "").lower().replace("-", " ").replace("_", " ").split())
    if not value:
        return None
    if value in _WORDS:
        return _WORDS[value]
    for word in _BY_LENGTH:
        if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", value):
            return _WORDS[word]
    return None


def is_colour_name(value: str | None) -> bool:
    """A colour's name ("White", "Mist Blue", "أبيض"), not a choice's label: "1", "2", "#3", "Pack of 2" and "Style 4"
    are not (no letters, or a number with no colour word in it)."""
    text = " ".join((value or "").split())
    if not text or not re.search(r"[^\W\d_]", text):  # no letter at all: a number or symbols
        return False
    return not re.search(r"\d", text) or hex_from_name(text) is not None


def hex_from_photo(data: bytes) -> str | None:
    """The main colour of a product photo, ignoring its background (estimated from the border pixels)."""
    try:
        image = Image.open(BytesIO(data))
        image.draft("RGB", (160, 160))
        image = image.convert("RGB")
        image.thumbnail((96, 96))
    except Exception:  # not an image Pillow can read
        return None
    width, height = image.size
    pixels = list(getattr(image, "get_flattened_data", image.getdata)())
    if not pixels:
        return None
    border = pixels[:width] + pixels[-width:] + pixels[::width] + pixels[width - 1::width]
    background = tuple(sorted(channel)[len(channel) // 2] for channel in zip(*border))
    subject = [p for p in pixels if sum((a - b) ** 2 for a, b in zip(p, background)) > 48 ** 2]
    if len(subject) < len(pixels) * 0.04:
        subject = pixels
    strip = Image.new("RGB", (len(subject), 1))
    strip.putdata(subject)
    palette_image = strip.quantize(colors=6, method=Image.Quantize.MEDIANCUT)
    counts = sorted(palette_image.getcolors() or [], reverse=True)
    if not counts:
        return None
    palette = palette_image.getpalette() or []
    index = counts[0][1]
    red, green, blue = palette[index * 3:index * 3 + 3]
    return f"#{red:02X}{green:02X}{blue:02X}"
