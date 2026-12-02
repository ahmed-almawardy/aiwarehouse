from __future__ import annotations

import sys
from types import ModuleType

# The factory is tested without constructing any remote provider clients.
if "langchain_openai" not in sys.modules:
    module = ModuleType("langchain_openai")
    module.ChatOpenAI = type("ChatOpenAI", (), {})
    sys.modules["langchain_openai"] = module
if "openai" not in sys.modules:
    module = ModuleType("openai")
    module.AsyncOpenAI = type("AsyncOpenAI", (), {})
    sys.modules["openai"] = module

from app.ai import factory


def test_groq_gpt_oss_120b_disables_parallel_tool_calls(monkeypatch):
    monkeypatch.setattr(factory.settings, "chat_provider", "groq")
    monkeypatch.setattr(factory.settings, "chat_model", "openai/gpt-oss-120b")

    assert factory._chat_model_kwargs() == {
        "model_kwargs": {"parallel_tool_calls": False}
    }


def test_groq_gpt_oss_20b_disables_parallel_tool_calls(monkeypatch):
    monkeypatch.setattr(factory.settings, "chat_provider", "groq")
    monkeypatch.setattr(factory.settings, "chat_model", "openai/gpt-oss-20b")

    assert factory._chat_model_kwargs() == {
        "model_kwargs": {"parallel_tool_calls": False}
    }


def test_other_chat_providers_keep_default_model_parameters(monkeypatch):
    monkeypatch.setattr(factory.settings, "chat_provider", "cloudflare")
    monkeypatch.setattr(factory.settings, "chat_model", "@cf/meta/llama")

    assert factory._chat_model_kwargs() == {}
