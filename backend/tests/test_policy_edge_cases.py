from uuid import UUID

import pytest

from app.core.admin_access import is_admin_action_allowed
from app.core import admin_access
from app.core.permissions import can_read_catalog
from app.services.image_match_scoring import (
    combined_image_match_score,
    filter_image_matches,
    passes_image_match_threshold,
)
from app.services.internal_chat_policy import canonical_direct_pair, can_access_room


def test_admin_panel_policy_fails_closed_for_unknown_normalizer_result(monkeypatch):
    monkeypatch.setattr(admin_access, "normalize_role", lambda _role: "unexpected-role")
    assert not is_admin_action_allowed("anything", "product", "create")
    assert not is_admin_action_allowed("anything", "product", "list")


def test_catalog_read_policy_normalizes_missing_and_unknown_roles_to_normal():
    assert can_read_catalog(None)
    assert can_read_catalog("unexpected-role")


def test_direct_chat_pair_rejects_same_account():
    user_id = UUID("00000000-0000-0000-0000-000000000001")
    with pytest.raises(ValueError, match="two different users"):
        canonical_direct_pair(user_id, user_id)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_combined_image_score_rejects_non_finite_inputs(value):
    with pytest.raises(ValueError, match="finite numbers"):
        combined_image_match_score(value, 0.5)


def test_image_threshold_rejects_out_of_range_thresholds():
    with pytest.raises(ValueError, match="between 0 and 1"):
        passes_image_match_threshold(0.9, 1.1)
    with pytest.raises(ValueError, match="between 0 and 1"):
        passes_image_match_threshold(0.9, -0.1)


def test_image_filter_rejects_unparseable_and_non_finite_candidates():
    items = [
        {"score": "0.95", "id": "valid"},
        {"score": "not-a-score", "id": "invalid"},
        {"score": float("nan"), "id": "nan"},
    ]
    assert filter_image_matches(items, 0.88) == [{"score": "0.95", "id": "valid"}]


def test_room_policy_rejects_malformed_global_and_unknown_rooms():
    first = UUID("00000000-0000-0000-0000-000000000001")
    second = UUID("00000000-0000-0000-0000-000000000002")
    assert not can_access_room("all", first, None, first)
    assert not can_access_room("unknown", None, None, first)
    assert can_access_room("direct", first, second, second)
    assert not can_access_room("direct", first, second, UUID("00000000-0000-0000-0000-000000000003"))
