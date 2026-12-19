"""Shared policy for the final DINOv2 + DISK/LightGlue image-match score.

The score is a weighted ranking score, not a statistical probability.
"""
from __future__ import annotations

import math
from decimal import Decimal
from typing import Any, Iterable

DINO_WEIGHT = 0.72
LOCAL_FEATURE_WEIGHT = 0.28


def combined_image_match_score(dino_score: float, local_match_score: float) -> float:
    """Return the project's existing weighted score, bounded to [0, 1]."""
    dino = float(dino_score)
    local = float(local_match_score)
    if not math.isfinite(dino) or not math.isfinite(local):
        raise ValueError("Image similarity scores must be finite numbers")
    # Use decimal arithmetic for the weighted sum so a mathematically exact
    # boundary result (for example 0.72*0.95 + 0.28*0.70 = 0.88) is not
    # represented as 0.8799999999999999 and rejected.
    score = (Decimal(str(dino)) * Decimal(str(DINO_WEIGHT))) + (
        Decimal(str(local)) * Decimal(str(LOCAL_FEATURE_WEIGHT))
    )
    return float(max(Decimal("0"), min(Decimal("1"), score)))


def passes_image_match_threshold(score: Any, threshold: float) -> bool:
    """Accept equality: a score of exactly 0.88 passes an 88% threshold."""
    try:
        value = Decimal(str(score))
        minimum = Decimal(str(threshold))
    except (TypeError, ValueError, ArithmeticError):
        return False
    if not value.is_finite() or not minimum.is_finite():
        return False
    if not Decimal("0") <= minimum <= Decimal("1"):
        raise ValueError("Image match threshold must be between 0 and 1")
    return value >= minimum


def filter_image_matches(
    candidates: Iterable[dict[str, Any]],
    threshold: float,
) -> list[dict[str, Any]]:
    """Return only candidates whose final combined score meets the threshold."""
    accepted: list[dict[str, Any]] = []
    for candidate in candidates:
        if passes_image_match_threshold(candidate.get("score"), threshold):
            accepted.append(candidate)
    return accepted
