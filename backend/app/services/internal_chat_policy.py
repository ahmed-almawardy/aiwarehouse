"""Small, deterministic access rules for internal dashboard chat rooms."""
from uuid import UUID


def canonical_direct_pair(first_user_id: UUID, second_user_id: UUID) -> tuple[UUID, UUID]:
    if first_user_id == second_user_id:
        raise ValueError("A direct chat requires two different users")
    low_id, high_id = sorted((first_user_id, second_user_id), key=lambda value: value.int)
    return low_id, high_id


def can_access_room(
    room_kind: str,
    user_low_id: UUID | None,
    user_high_id: UUID | None,
    user_id: UUID,
) -> bool:
    if room_kind == "all":
        return user_low_id is None and user_high_id is None
    if room_kind == "direct":
        return user_id == user_low_id or user_id == user_high_id
    return False
