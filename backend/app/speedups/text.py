"""Text normalisation for chat commands (Cython-compiled when built, see package docstring)."""
from __future__ import annotations

# One translation table does every step in a single C-level pass:
# Arabic-Indic and Persian digits -> ASCII, Arabic thousands/decimal separators -> ",", ".",
# tatweel and harakat (U+064B..U+065F, U+0670, U+0640) removed, and alef/yaa variants unified.
# None of the outputs is an input of another rule, so this equals applying the steps in order.
_NORMALIZE_TABLE: dict[int, str | None] = {
    **{ord(digit): str(index % 10) for index, digit in enumerate("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹")},
    ord("٬"): ",",
    ord("٫"): ".",
    **{code: None for code in range(0x064B, 0x0660)},
    0x0670: None,
    0x0640: None,
    ord("أ"): "ا",
    ord("إ"): "ا",
    ord("آ"): "ا",
    ord("ى"): "ي",
}


def normalize_command_text(value: str | None) -> str:
    """Normalise digits, separators, diacritics and letter variants without translating the text."""
    return (value or "").translate(_NORMALIZE_TABLE)
