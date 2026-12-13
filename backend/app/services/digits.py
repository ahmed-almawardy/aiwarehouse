"""Numbers and dates are shown in English digits (0-9) in every language, Arabic included.

``latin_digits`` turns Arabic-Indic and Persian digits (and their decimal / thousands separators) written by an AI model
into ASCII. It only changes how a number is written, never translates or reorders text, and is not applied to what
people typed themselves (product names, descriptions, chat between users).
"""
from __future__ import annotations

_TABLE = {
    **{ord(digit): str(index % 10) for index, digit in enumerate("\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669\u06f0\u06f1\u06f2\u06f3\u06f4\u06f5\u06f6\u06f7\u06f8\u06f9")},
    0x066C: ",",  # Arabic thousands separator
    0x066B: ".",  # Arabic decimal separator
}


def latin_digits(value: str | None) -> str:
    return (value or "").translate(_TABLE)
