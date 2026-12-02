"""Sale-command interpretation is delegated to the configured chat model."""
from __future__ import annotations

import json
import sys
from types import ModuleType, SimpleNamespace

import pytest

# This test module can run in the lightweight test image without the optional
# provider SDK; the provider constructor itself is replaced by the fake model.
if "langchain_openai" not in sys.modules:
    langchain_openai = ModuleType("langchain_openai")
    langchain_openai.ChatOpenAI = type("ChatOpenAI", (), {})
    sys.modules["langchain_openai"] = langchain_openai
if "openai" not in sys.modules:
    openai = ModuleType("openai")
    openai.AsyncOpenAI = type("AsyncOpenAI", (), {})
    sys.modules["openai"] = openai

from app.services import product_command
from app.services.unstock_command import is_sell_command_text


class _BindableFakeModel:
    bind_calls = []

    def bind(self, **kwargs):
        self.bind_calls.append(kwargs)
        return self


@pytest.mark.asyncio
@pytest.mark.parametrize("message", [
    "بيع ل (Noon) 1030 السعر 5 الكمية",
    "بيع ل (Noon) 5 الكمية 1030 السعر",
    "بيع ل (Noon) السعر 1030 الكمية 5",
])
async def test_arabic_sale_values_are_extracted_by_the_chat_model(monkeypatch, message):
    class FakeModel(_BindableFakeModel):
        calls = 0

        async def ainvoke(self, messages):
            self.calls += 1
            assert messages[-1][1] == message
            assert "sale_quantity" in messages[0][1]
            assert "لا تعتبر كلمات مثل" in messages[0][1]
            return SimpleNamespace(content=json.dumps({
                "action": "sell",
                "sale_quantity": 5,
                "sale_unit_price": "1030",
                "merchant_identifier": "Noon",
                "color_name": None,
                "color_hex": None,
                "currency": None,
                "lang": "ar",
                "needs_clarification": False,
                "clarification_message": None,
            }, ensure_ascii=False))

    model = FakeModel()
    monkeypatch.setattr(product_command, "get_chat_model", lambda: model)

    command = await product_command.parse_product_command(message)

    assert model.calls == 1
    assert command["action"] == "sell"
    assert command["sale_quantity"] == 5
    assert command["sale_unit_price"] == "1030.00"
    assert command["merchant_identifier"] == "Noon"
    assert command["color_name"] is None
    assert command["currency_explicit"] is False
    assert command["lang"] == "ar"
    assert command["needs_clarification"] is False
    # A sale must never leak into the regular product price/quantity fields.
    assert command.get("price") is None and command.get("quantity") is None


@pytest.mark.asyncio
async def test_model_ambiguity_fails_closed_and_does_not_guess_merchant(monkeypatch):
    class FakeModel(_BindableFakeModel):
        async def ainvoke(self, _messages):
            return SimpleNamespace(content=json.dumps({
                "action": "sell", "sale_quantity": None, "sale_unit_price": None,
                "merchant_identifier": None, "color_name": None, "color_hex": None,
                "currency": None, "lang": "ar", "needs_clarification": True,
                "clarification_message": "حدد التاجر والكمية المطلوبة. لم يتم البيع.",
            }, ensure_ascii=False))

    monkeypatch.setattr(product_command, "get_chat_model", lambda: FakeModel())
    command = await product_command.parse_product_command("بيع المنتج")

    assert command["action"] == "sell"
    assert command["needs_clarification"] is True
    assert command["merchant_identifier"] is None



@pytest.mark.asyncio
async def test_model_using_generic_product_fields_for_sale_fails_closed(monkeypatch):
    class FakeModel(_BindableFakeModel):
        async def ainvoke(self, _messages):
            return SimpleNamespace(content=json.dumps({
                "action": "sell", "quantity": 5, "price": "1030",
                "sale_quantity": None, "sale_unit_price": None,
                "merchant_identifier": "Noon", "lang": "en",
                "needs_clarification": False,
            }))

    monkeypatch.setattr(product_command, "get_chat_model", lambda: FakeModel())
    command = await product_command.parse_product_command("sell 5 units to Noon at 1030")

    assert command["action"] == "sell"
    assert command["needs_clarification"] is True
    assert command["sale_quantity"] is None
    assert command["sale_unit_price"] is None


@pytest.mark.asyncio
async def test_zero_sale_quantity_is_clarified_without_mutation(monkeypatch):
    class FakeModel(_BindableFakeModel):
        async def ainvoke(self, _messages):
            return SimpleNamespace(content=json.dumps({
                "action": "sell", "sale_quantity": 0, "sale_unit_price": None,
                "merchant_identifier": "Noon", "lang": "en",
                "needs_clarification": False,
            }))

    monkeypatch.setattr(product_command, "get_chat_model", lambda: FakeModel())
    command = await product_command.parse_product_command("sell zero units to Noon")

    assert command["needs_clarification"] is True
    assert "greater than zero" in command["clarification_message"]


def test_sale_regex_is_only_a_routing_guard_not_a_value_parser():
    assert is_sell_command_text("بيع ل (Noon) 1030 السعر 5 الكمية")
    assert not is_sell_command_text("ما سعر البيع للمنتج؟")


@pytest.mark.asyncio
async def test_model_field_labels_are_not_accepted_as_merchant_or_color(monkeypatch):
    class FakeModel(_BindableFakeModel):
        async def ainvoke(self, _messages):
            return SimpleNamespace(content=json.dumps({
                "action": "sell", "sale_quantity": 5, "sale_unit_price": "1030",
                "merchant_identifier": "السعر", "color_name": "الكمية",
                "lang": "ar", "needs_clarification": False,
            }, ensure_ascii=False))

    monkeypatch.setattr(product_command, "get_chat_model", lambda: FakeModel())
    command = await product_command.parse_product_command("بيع المنتج")

    assert command["merchant_identifier"] is None
    assert command["color_name"] is None
    assert command["needs_clarification"] is True


@pytest.mark.asyncio
async def test_missing_quantity_is_rejected_even_if_model_forgets_clarification(monkeypatch):
    class FakeModel(_BindableFakeModel):
        async def ainvoke(self, _messages):
            return SimpleNamespace(content=json.dumps({
                "action": "sell", "sale_quantity": None, "sale_unit_price": "1030",
                "merchant_identifier": "Noon", "lang": "ar",
                "needs_clarification": False,
            }, ensure_ascii=False))

    monkeypatch.setattr(product_command, "get_chat_model", lambda: FakeModel())
    command = await product_command.parse_product_command("بيع ل Noon بسعر 1030")

    assert command["action"] == "sell"
    assert command["needs_clarification"] is True
    assert command["sale_quantity"] is None
    assert "كمية البيع" in command["clarification_message"]


@pytest.mark.asyncio
async def test_groq_gpt_oss_parser_uses_api_json_mode(monkeypatch):
    class FakeModel(_BindableFakeModel):
        async def ainvoke(self, _messages):
            return SimpleNamespace(content=json.dumps({
                "action": "sell", "sale_quantity": 5, "sale_unit_price": "1030",
                "merchant_identifier": "Noon", "lang": "en",
                "needs_clarification": False,
            }))

    fake = FakeModel()
    fake.bind_calls = []
    monkeypatch.setattr(product_command, "get_chat_model", lambda: fake)
    monkeypatch.setattr(product_command.settings, "chat_provider", "groq")
    monkeypatch.setattr(product_command.settings, "chat_model", "openai/gpt-oss-120b")

    result = await product_command.parse_product_command("sell 5 units to Noon at 1030")

    assert fake.bind_calls == [{"response_format": {"type": "json_object"}}]
    assert result["action"] == "sell" and result["sale_quantity"] == 5


@pytest.mark.asyncio
async def test_groq_failure_for_sale_is_visible_and_never_silently_becomes_noop(monkeypatch):
    class BrokenModel(_BindableFakeModel):
        async def ainvoke(self, _messages):
            raise RuntimeError("Groq request failed")

    fake = BrokenModel()
    fake.bind_calls = []
    monkeypatch.setattr(product_command, "get_chat_model", lambda: fake)
    monkeypatch.setattr(product_command.settings, "chat_provider", "groq")
    monkeypatch.setattr(product_command.settings, "chat_model", "openai/gpt-oss-120b")

    result = await product_command.parse_product_command("بيع ل Noon الكمية 5")

    assert result["action"] == "sell"
    assert result["needs_clarification"] is True
    assert "مفيش أي بيع اتنفذ" in result["clarification_message"]


@pytest.mark.asyncio
async def test_cloudflare_gpt_oss_parser_uses_function_calling_not_json_mode(monkeypatch):
    class FakeModel(_BindableFakeModel):
        def __init__(self):
            self.bind_calls = []
            self.structured_calls = []

        def with_structured_output(self, schema, *, method):
            self.structured_calls.append((schema, method))
            return self

        async def ainvoke(self, _messages):
            return product_command.ProductCommand(
                action="sell",
                sale_quantity=5,
                sale_unit_price="1030",
                merchant_identifier="Noon",
                lang="ar",
                needs_clarification=False,
            )

    fake = FakeModel()
    monkeypatch.setattr(product_command, "get_chat_model", lambda: fake)
    monkeypatch.setattr(product_command.settings, "chat_provider", "cloudflare")
    monkeypatch.setattr(product_command.settings, "chat_model", "@cf/openai/gpt-oss-20b")

    result = await product_command.parse_product_command("بيع ل Noon السعر 1030 الكمية 5")

    assert fake.structured_calls == [(product_command.ProductCommand, "function_calling")]
    assert fake.bind_calls == []
    assert result["action"] == "sell"
    assert result["sale_quantity"] == 5
    assert result["sale_unit_price"] == "1030.00"
    assert result["merchant_identifier"] == "Noon"
    assert result["needs_clarification"] is False


@pytest.mark.asyncio
async def test_cloudflare_gpt_oss_provider_failure_is_reported_without_sale(monkeypatch):
    class BrokenModel(_BindableFakeModel):
        def with_structured_output(self, schema, *, method):
            assert schema is product_command.ProductCommand
            assert method == "function_calling"
            return self

        async def ainvoke(self, _messages):
            raise RuntimeError("Workers AI unavailable")

    monkeypatch.setattr(product_command, "get_chat_model", lambda: BrokenModel())
    monkeypatch.setattr(product_command.settings, "chat_provider", "cloudflare")
    monkeypatch.setattr(product_command.settings, "chat_model", "@cf/openai/gpt-oss-20b")

    result = await product_command.parse_product_command("بيع ل Noon الكمية 5")

    assert result["action"] == "sell"
    assert result["needs_clarification"] is True
    assert "مفيش أي بيع اتنفذ" in result["clarification_message"]
