"""Numbers and dates are shown in English digits (0-9) in every language, Arabic included."""
from pathlib import Path

from app.services.digits import latin_digits


def test_ai_text_gets_english_digits_without_changing_the_words():
    assert latin_digits("عندك ٣٠ منتج بسعر ١٬٢٥٠٫٥٠ جنيه في ٢٠٢٦-١٢-١٣") == "عندك 30 منتج بسعر 1,250.50 جنيه في 2026-12-13"
    assert latin_digits("۰۱۲۳۴۵۶۷۸۹ ٠١٢٣٤٥٦٧٨٩") == "0123456789 0123456789"
    assert latin_digits("12 products on 13 December 2026") == "12 products on 13 December 2026"
    assert latin_digits(None) == "" and latin_digits("") == ""


def test_assistant_answers_are_written_with_english_digits():
    root = Path(__file__).resolve().parents[1] / "app"
    assert "content=latin_digits(assistant_text)" in (root / "api" / "chat.py").read_text(encoding="utf-8")
    assert "latin_digits(_message_content(response))" in (root / "services" / "dev_assistant.py").read_text(encoding="utf-8")
