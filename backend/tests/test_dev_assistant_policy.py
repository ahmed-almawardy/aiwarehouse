"""Security/policy tests for the Dev voice assistant.

The test harness stubs only the LLM wrapper and message classes, so these
policy tests can run without provider SDKs or API credentials.
"""
from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path

# This suite intentionally tests the deterministic policy boundary, not a live
# provider call. Stub the two optional LangChain imports before importing the
# service module when those packages are absent in the test environment.
try:
    import langchain_core.messages  # type: ignore  # noqa: F401
except ImportError:
    langchain_core = types.ModuleType("langchain_core")
    messages = types.ModuleType("langchain_core.messages")

    class _Message:
        def __init__(self, content: str):
            self.content = content

    messages.HumanMessage = _Message
    messages.SystemMessage = _Message
    sys.modules.setdefault("langchain_core", langchain_core)
    sys.modules.setdefault("langchain_core.messages", messages)

try:
    import langchain_openai  # type: ignore  # noqa: F401
except ImportError:
    factory = types.ModuleType("app.ai.factory")
    factory.get_chat_model = lambda: None  # type: ignore[attr-defined]
    sys.modules.setdefault("app.ai.factory", factory)

from sqlalchemy.dialects import postgresql

from app.services import dev_assistant


def test_provider_is_environment_locked():
    allowed = dev_assistant.provider_is_allowed_for_environment
    assert allowed("development", "cloudflare", "@cf/openai/gpt-oss-20b")
    assert allowed("DEVELOPMENT", "CLOUDFLARE", "any-cloudflare-model")
    assert allowed("production", "openai", "gpt-4.1-mini")
    assert allowed("PRODUCTION", "OPENAI", "GPT-5")
    assert not allowed("development", "openai", "gpt-4.1-mini")
    assert not allowed("production", "cloudflare", "@cf/model")
    assert not allowed("staging", "openai", "gpt-4.1-mini")
    assert not allowed("production", "openai", "some-other-model")
    assert not allowed("production", "openai", "")


def test_product_mutation_commands_are_rejected_before_model_call():
    commands = [
        "create a new product called Laptop",
        "update product quantity to 50",
        "increase price by 20",
        "restock SKU-100 by 25 units",
        "make this product in stock",
        "add 10 units to stock for SKU-100",
        "delete product SKU-100",
        "زود مخزون المنتج 5",
        "حدّث سعر المنتج إلى 500",
        "أنشئ منتج جديد باسم هاتف",
        "اجعل المنتج متوفر بالمخزون",
    ]
    assert all(dev_assistant.is_mutation_request(command) for command in commands)


def test_activity_report_creation_is_allowed_not_confused_with_product_creation():
    assert not dev_assistant.is_mutation_request("create a product activity report for today")
    assert not dev_assistant.is_mutation_request("generate report for this month")
    assert not dev_assistant.is_mutation_request("أنشئ تقرير نشاط المنتجات اليوم")
    assert dev_assistant.is_mutation_request(
        "create a report and increase product stock by 5"
    )
    assert dev_assistant.is_mutation_request(
        "generate a report and add 10 units to stock for SKU-100"
    )
    assert dev_assistant.is_mutation_request(
        "أنشئ تقريراً وأضف ١٠ وحدات إلى مخزون المنتج"
    )
    # Read-only questions about current stock remain valid product lookups.
    assert not dev_assistant.is_mutation_request("show stock for SKU-100")
    assert not dev_assistant.is_mutation_request("find products with stock below 5")


def test_voice_product_searches_are_select_only_for_all_supported_keys():
    search_cases = [
        ("name", "camera"),
        ("brand", "Acme"),
        ("sku", "CAM-100"),
        ("barcode", "123456789"),
        ("id", "d2719e7a-6a2b-4aab-b33e-8fc68ce8d9aa"),
    ]
    for search_by, value in search_cases:
        statement = dev_assistant._search_statement(search_by, value)
        assert statement.is_select
        compiled = str(statement.compile(dialect=postgresql.dialect())).lower()
        assert compiled.lstrip().startswith("select")
        assert "update " not in compiled
        assert "delete " not in compiled
        assert "insert " not in compiled


def test_invalid_product_id_is_rejected():
    try:
        dev_assistant._search_statement("id", "not-a-uuid")
    except ValueError as exc:
        assert "UUID" in str(exc)
    else:
        raise AssertionError("Invalid IDs must not become a broad search.")


def test_unknown_search_field_is_rejected():
    try:
        dev_assistant._search_statement("price", "100")
    except ValueError as exc:
        assert "Unsupported" in str(exc)
    else:
        raise AssertionError("The voice endpoint must not support arbitrary fields.")


def test_intent_schema_rejects_extra_fields_or_mutation_intents():
    try:
        dev_assistant.parse_intent_json(
            '{"intent":"product_search","search_by":"name","query":"camera",'
            '"report_period":null,"report_date":null,"sql":"DELETE FROM products"}'
        )
    except Exception:
        pass
    else:
        raise AssertionError("Unexpected model keys must be rejected.")

    try:
        dev_assistant.parse_intent_json(
            '{"intent":"update_product","search_by":null,"query":null,'
            '"report_period":null,"report_date":null}'
        )
    except Exception:
        pass
    else:
        raise AssertionError("Mutation intents must not be part of the response schema.")


def test_mutation_request_is_rejected_without_calling_the_model(monkeypatch):
    called = False

    async def should_not_run(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("LLM must not be called for a mutation request")

    monkeypatch.setattr(dev_assistant, "_interpret_command", should_not_run)
    result = asyncio.run(dev_assistant.execute_dev_command(
        db=None,
        command="restock SKU-1 by 10",
        language="en",
        owner_user_id="dev-user",
    ))
    assert result["type"] == "dev_assistant_rejected"
    assert "cannot create" in result["answer"].lower()
    assert called is False


def test_api_route_is_dev_only_and_does_not_import_mutation_agents():
    api_source = Path(__file__).parents[1] / "app" / "api" / "dev_assistant.py"
    text = api_source.read_text(encoding="utf-8")
    assert 'Depends(require_roles("dev"))' in text
    assert "product_graph" not in text
    assert "database_agent" not in text
    service_source = Path(__file__).parents[1] / "app" / "services" / "dev_assistant.py"
    service_text = service_source.read_text(encoding="utf-8")
    assert "sqlalchemy import or_, select" in service_text
    assert "LangChain agent tools" in service_text


def test_dashboard_metrics_route_excludes_normal_users():
    admin_source = Path(__file__).parents[1] / "app" / "api" / "admin.py"
    text = admin_source.read_text(encoding="utf-8")
    dashboard_section = text.split('@router.get("/dashboard")', 1)[1].split('@router.get("/products")', 1)[0]
    assert 'Depends(require_roles("admin", "dev", "moderator"))' in dashboard_section
    # Normal users are counted in the role distribution, but not in the access guard.
    assert 'Depends(require_roles("admin", "dev", "moderator", "normal"))' not in dashboard_section


def test_voice_language_is_explicitly_selected_and_endpoint_is_dev_only():
    api_source = Path(__file__).parents[1] / "app" / "api" / "dev_assistant.py"
    text = api_source.read_text(encoding="utf-8")
    assert 'language: Literal["ar", "en"] = "ar"' in text
    assert 'Depends(require_roles("dev"))' in text
    assert "settings.chat_model" in text
