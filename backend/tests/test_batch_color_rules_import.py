"""Regression tests for chatbot batch helper imports and behavior."""

from app.services.product_command_rules import (
    chat_update_requires_new_batch,
    is_explicit_stock_action,
    resolve_batch_color,
)


def test_all_batch_helpers_are_importable_and_callable():
    assert callable(resolve_batch_color)
    assert callable(is_explicit_stock_action)
    assert callable(chat_update_requires_new_batch)


def test_optional_batch_color_uses_existing_or_neutral_fallback():
    assert resolve_batch_color() == ("غير محدد", "#808080", "existing_or_default")
    assert resolve_batch_color(
        existing_color_name="Navy", existing_color_hex="#1A237E"
    ) == ("Navy", "#1A237E", "existing_or_default")


def test_batch_color_prefers_user_then_confident_photo():
    assert resolve_batch_color(
        detected_color_name="Black",
        detected_color_hex="#000000",
        detected_color_confidence=0.95,
    ) == ("Black", "#000000", "vision")
    assert resolve_batch_color(
        explicit_color_name="Red",
        detected_color_name="White",
        detected_color_hex="#FFFFFF",
        detected_color_confidence=0.99,
    ) == ("Red", "#D32F2F", "user")


def test_only_explicit_stock_commands_are_stock_actions():
    assert is_explicit_stock_action("receive stock quantity 5 at Noon")
    assert is_explicit_stock_action("allocate inventory quantity 5 at Noon")
    assert not is_explicit_stock_action("update product price 20 quantity 5")


def test_chat_commercial_updates_create_a_new_batch_but_restock_does_not():
    assert chat_update_requires_new_batch(
        "update", "Update product price to 100 and quantity to 4"
    )
    assert chat_update_requires_new_batch("update", "Change product color to red")
    assert not chat_update_requires_new_batch(
        "update", "Restock product with 4 units at Noon"
    )
