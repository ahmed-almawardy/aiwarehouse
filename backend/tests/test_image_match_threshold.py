import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.services.image_match_scoring import (
    combined_image_match_score,
    filter_image_matches,
    passes_image_match_threshold,
)


def test_default_image_match_threshold_is_88_percent():
    settings = Settings(_env_file=None)
    assert settings.image_match_threshold == 0.88


def test_threshold_rejects_values_outside_zero_to_one():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, image_match_threshold=1.01)


def test_exactly_88_percent_is_accepted():
    # 0.72 * 0.95 + 0.28 * 0.70 = 0.88
    score = combined_image_match_score(0.95, 0.70)
    assert score == pytest.approx(0.88)
    assert passes_image_match_threshold(score, 0.88)


def test_score_below_88_percent_is_rejected():
    score = combined_image_match_score(0.95, 0.699)
    assert score < 0.88
    assert not passes_image_match_threshold(score, 0.88)


def test_score_above_88_percent_is_accepted():
    score = combined_image_match_score(0.97, 0.80)
    assert score > 0.88
    assert passes_image_match_threshold(score, 0.88)


def test_filter_returns_only_candidates_at_or_above_threshold():
    candidates = [
        {"product_id": "p1", "score": 0.91},
        {"product_id": "p2", "score": 0.88},
        {"product_id": "p3", "score": 0.8799},
        {"product_id": "p4", "score": None},
    ]

    result = filter_image_matches(candidates, 0.88)

    assert [item["product_id"] for item in result] == ["p1", "p2"]


def test_non_finite_scores_never_pass():
    assert not passes_image_match_threshold(float("nan"), 0.88)
    assert not passes_image_match_threshold(float("inf"), 0.88)
