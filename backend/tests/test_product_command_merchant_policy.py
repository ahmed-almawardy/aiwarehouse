import json
import sys
from types import ModuleType, SimpleNamespace

import pytest

# The test environment used for this source package does not install the
# optional provider SDKs. Stub only their constructors so parser-policy tests
# can import product_command without making network calls.
if "langchain_openai" not in sys.modules:
    langchain_openai = ModuleType("langchain_openai")
    langchain_openai.ChatOpenAI = type("ChatOpenAI", (), {})
    sys.modules["langchain_openai"] = langchain_openai
if "openai" not in sys.modules:
    openai = ModuleType("openai")
    openai.AsyncOpenAI = type("AsyncOpenAI", (), {})
    sys.modules["openai"] = openai

from app.services import product_command


def test_create_fallback_does_not_ask_for_merchant():
    result = product_command._command_fallback("create a product")
    assert result["action"] == "create"
    assert result["merchant_identifier"] is None
    assert "التاجر" not in result["clarification_message"]
    assert "السعر" in result["clarification_message"]
    assert "الكمية" in result["clarification_message"]
    assert "اللون" in result["clarification_message"]


@pytest.mark.asyncio
async def test_llm_create_command_discards_any_merchant_identifier(monkeypatch):
    class FakeModel:
        async def ainvoke(self, _messages):
            return SimpleNamespace(content=json.dumps({
                "action": "create",
                "price": "850.00",
                "quantity": 3,
                "merchant_identifier": "Amazon Egypt",
                "color_name": "White",
                "color_hex": "#FFFFFF",
            }))

    monkeypatch.setattr(product_command, "get_chat_model", lambda: FakeModel())
    result = await product_command.parse_product_command(
        "create a product with price 850 quantity 3 and white color"
    )
    assert result["action"] == "create"
    assert result["merchant_identifier"] is None
    assert result["quantity"] == 3


@pytest.mark.asyncio
async def test_deterministic_create_command_discards_merchant_extraction(monkeypatch):
    monkeypatch.setattr(
        product_command, "parse_explicit_product_command",
        lambda *_args, **_kwargs: {"action": "create", "price": "850", "quantity": 3},
    )
    from app.services import product_command_rules
    monkeypatch.setattr(
        product_command_rules, "extract_color_and_merchant",
        lambda _message: {"merchant_identifier": "Noon", "color_name": "White"},
    )
    result = await product_command.parse_product_command("create product price 850 quantity 3")
    assert result["action"] == "create"
    assert result["merchant_identifier"] is None


@pytest.mark.asyncio
async def test_stock_update_keeps_explicit_merchant(monkeypatch):
    class FakeModel:
        async def ainvoke(self, _messages):
            return SimpleNamespace(content=json.dumps({
                "action": "update",
                "quantity_delta": 5,
                "merchant_identifier": "Noon",
            }))

    monkeypatch.setattr(product_command, "get_chat_model", lambda: FakeModel())
    result = await product_command.parse_product_command("restock product by 5 at Noon")
    assert result["action"] == "update"
    assert result["merchant_identifier"] == "Noon"


from app.services.product_command_rules import select_product_color


def test_explicit_user_color_overrides_detected_photo_color():
    color_name, color_hex, source = select_product_color(
        explicit_color_name="Red",
        detected_color_name="White",
        detected_color_hex="#FFFFFF",
        detected_color_confidence=0.99,
    )
    assert (color_name, color_hex, source) == ("Red", "#D32F2F", "user")


def test_ai_detected_color_is_used_when_user_does_not_specify_color():
    color_name, color_hex, source = select_product_color(
        detected_color_name="Matte Black",
        detected_color_hex="#171717",
        detected_color_confidence=0.91,
    )
    assert (color_name, color_hex, source) == ("Matte Black", "#171717", "vision")


def test_explicit_custom_color_never_borrows_conflicting_ai_hex():
    color_name, color_hex, source = select_product_color(
        explicit_color_name="Rose Gold",
        detected_color_name="White",
        detected_color_hex="#FFFFFF",
        detected_color_confidence=0.99,
    )
    assert color_name == "Rose Gold"
    assert color_hex == "#B76E79"
    assert source == "user"


def test_explicit_hex_overrides_detected_color_even_without_color_name():
    color_name, color_hex, source = select_product_color(
        explicit_color_hex="#B76E79",
        detected_color_name="White",
        detected_color_hex="#FFFFFF",
        detected_color_confidence=0.99,
    )
    assert (color_name, color_hex, source) == ("#B76E79", "#B76E79", "user")


def test_low_confidence_vision_color_is_not_accepted():
    assert select_product_color(
        detected_color_name="White",
        detected_color_hex="#FFFFFF",
        detected_color_confidence=0.40,
    ) == (None, None, "missing")


def test_explicit_arabic_color_name_overrides_photo_color():
    color_name, color_hex, source = select_product_color(
        explicit_color_name="أبيض",
        detected_color_name="Black",
        detected_color_hex="#000000",
        detected_color_confidence=0.95,
    )
    assert (color_name, color_hex, source) == ("أبيض", "#FFFFFF", "user")


@pytest.mark.asyncio
async def test_llm_color_guess_cannot_override_explicit_user_color(monkeypatch):
    class FakeModel:
        async def ainvoke(self, _messages):
            return SimpleNamespace(content=json.dumps({
                "action": "create",
                "price": "550.00",
                "quantity": 4,
                "color_name": "White",
                "color_hex": "#FFFFFF",
            }))

    monkeypatch.setattr(product_command, "get_chat_model", lambda: FakeModel())
    result = await product_command.parse_product_command(
        "Create product with price 550 quantity 4, color Red"
    )
    assert result["color_name"] == "Red"
    assert result["color_hex"] is None


def test_all_chat_creation_paths_use_the_shared_color_precedence_selector():
    import ast
    from pathlib import Path

    graph_path = Path(__file__).parents[1] / "app" / "agents" / "product_graph.py"
    tree = ast.parse(graph_path.read_text(encoding="utf-8"))
    required_functions = {"complete_pending_product", "apply_product_command", "generate_images"}
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in required_functions:
            if any(
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Name)
                and call.func.id == "select_product_color"
                for call in ast.walk(node)
            ):
                found.add(node.name)
    assert found == required_functions


def test_common_custom_finish_names_resolve_without_using_photo_hex():
    color_name, color_hex, source = select_product_color(
        explicit_color_name="Rose Gold",
        detected_color_name="Black",
        detected_color_hex="#000000",
        detected_color_confidence=0.99,
    )
    assert (color_name, color_hex, source) == ("Rose Gold", "#B76E79", "user")
