import pytest

from app.services.product_descriptions import (
    ARABIC_HEADER,
    ENGLISH_HEADER,
    format_bilingual_description,
    normalize_generated_description,
    resolve_bilingual_description,
    split_bilingual_description,
)


def test_format_stores_arabic_before_english():
    value = format_bilingual_description(
        "كرسي مكتب مبطن بظهر قابل للتعديل وقاعدة معدنية.",
        "An upholstered office chair with an adjustable backrest and a metal base.",
    )
    assert value.startswith(ARABIC_HEADER)
    assert value.index(ARABIC_HEADER) < value.index(ENGLISH_HEADER)
    assert split_bilingual_description(value) == (
        "كرسي مكتب مبطن بظهر قابل للتعديل وقاعدة معدنية.",
        "An upholstered office chair with an adjustable backrest and a metal base.",
    )


def test_normalize_provider_payload_exposes_combined_and_structured_values():
    result = normalize_generated_description({
        "subject": "Office chair",
        "description_ar": "كرسي مكتب مبطن بظهر قابل للتعديل.",
        "description_en": "An upholstered office chair with an adjustable backrest.",
        "objects": ["chair"],
    })
    assert result["description"].startswith(ARABIC_HEADER)
    assert result["description_ar"].startswith("كرسي")
    assert result["description_en"].startswith("An upholstered")


def test_normalize_accepts_canonical_legacy_description_but_not_monolingual():
    canonical = format_bilingual_description("طاولة خشبية.", "A wooden table.")
    result = normalize_generated_description({"subject": "Table", "description": canonical})
    assert result["description_ar"] == "طاولة خشبية."
    assert result["description_en"] == "A wooden table."

    with pytest.raises(ValueError, match="description_ar and description_en"):
        normalize_generated_description({"subject": "Table", "description": "A wooden table."})


def test_description_language_fields_are_required_as_a_pair():
    with pytest.raises(ValueError, match="both Arabic and English"):
        format_bilingual_description("وصف عربي فقط", "")
    with pytest.raises(ValueError, match="must contain Arabic text"):
        format_bilingual_description("An Arabic description field without Arabic script", "An English description.")
    with pytest.raises(ValueError, match="must contain English text"):
        format_bilingual_description("وصف عربي", "وصف إنجليزي")


def test_database_agent_resolver_rejects_single_language_but_accepts_both():
    value = resolve_bilingual_description(
        description_ar="هاتف ذكي بشاشة كبيرة.",
        description_en="A smartphone with a large display.",
    )
    assert split_bilingual_description(value) == (
        "هاتف ذكي بشاشة كبيرة.",
        "A smartphone with a large display.",
    )
    with pytest.raises(ValueError, match="Provide both description_ar and description_en"):
        resolve_bilingual_description(description_ar="وصف عربي فقط")
    with pytest.raises(ValueError, match="must be bilingual"):
        resolve_bilingual_description(description="English only description")


def test_database_agent_accepts_existing_canonical_legacy_payload():
    canonical = format_bilingual_description("زجاجة مياه شفافة.", "A clear water bottle.")
    assert resolve_bilingual_description(description=canonical) == canonical
