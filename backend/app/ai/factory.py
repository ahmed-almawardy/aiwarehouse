from __future__ import annotations

from functools import lru_cache

from langchain_openai import ChatOpenAI

from app.core.config import settings
from app.ai.providers.cloudflare import CloudflareVisionProvider, CloudflareFluxImageGenerator
from app.ai.providers.openai import OpenAIVisionProvider, OpenAIImageGenerator
from app.ai.providers.groq import GroqVisionProvider
from app.ai.providers.modelscope import ModelScopeImageGenerator
from app.ai.providers.ai_horde import AIHordeImageGenerator
from app.ai.providers.fallback import FallbackImageGenerator
from app.ai.providers.civitai import CivitaiJuggernautXLImageGenerator, CivitaiQwenImageEditGenerator
from app.ai.providers.sensenova import SenseNovaImageGenerator
from app.ai.providers.zhipu_cogview import ZhipuCogViewBackgroundGenerator

GROQ_OPENAI_BASE_URL = "https://api.groq.com/openai/v1"


def _chat_base_url() -> str | None:
    provider = settings.chat_provider.lower()
    if provider == "cloudflare":
        return settings.workers_ai_base_url
    if provider == "groq":
        return (settings.chat_base_url or GROQ_OPENAI_BASE_URL).rstrip("/")
    if provider == "openai":
        return settings.chat_base_url or None
    raise ValueError(f"Unsupported CHAT_PROVIDER: {settings.chat_provider}")


def _chat_api_key() -> str:
    provider = settings.chat_provider.lower()
    if provider == "cloudflare":
        if not settings.cloudflare_api_token:
            raise RuntimeError("CLOUDFLARE_API_TOKEN is required")
        return settings.cloudflare_api_token
    if provider == "groq":
        key = settings.groq_api_key or settings.chat_api_key
        if not key:
            raise RuntimeError("GROQ_API_KEY is required when CHAT_PROVIDER=groq")
        return key
    if provider == "openai":
        if not settings.chat_api_key:
            raise RuntimeError("CHAT_API_KEY is required")
        return settings.chat_api_key
    raise ValueError(f"Unsupported CHAT_PROVIDER: {settings.chat_provider}")


@lru_cache(maxsize=1)
def get_chat_model() -> ChatOpenAI:
    """A LangChain chat model configured independently from the LangGraph graph."""
    return ChatOpenAI(
        model=settings.chat_model,
        api_key=_chat_api_key(),
        base_url=_chat_base_url(),
        temperature=0,
        max_retries=2,
        timeout=180,
    )


@lru_cache(maxsize=1)
def get_vision_provider():
    provider = settings.vision_provider.lower()
    if provider == "cloudflare":
        return CloudflareVisionProvider()
    if provider == "openai":
        return OpenAIVisionProvider()
    if provider == "groq":
        return GroqVisionProvider()
    raise ValueError(f"Unsupported VISION_PROVIDER: {settings.vision_provider}")


def _build_image_provider(provider_name: str):
    provider = provider_name.strip().lower()
    if provider  == "cloudflare":
        return CloudflareFluxImageGenerator()
    if provider == "openai":
        return OpenAIImageGenerator()
    raise ValueError(f"Unsupported image-generation provider: {provider_name}")


@lru_cache(maxsize=1)
def get_image_generator():
    """Return the configured primary image provider with its all-or-nothing fallback."""
    primary_name = settings.image_generation_provider.strip().lower()
    primary = _build_image_provider(primary_name)
    fallback_name = settings.image_generation_fallback_provider.strip().lower()
    if not fallback_name or fallback_name in {"none", "disabled", "off"}:
        return primary
    if fallback_name == primary_name:
        raise ValueError("IMAGE_GENERATION_FALLBACK_PROVIDER must differ from the primary provider")
    backup = _build_image_provider(fallback_name)
    return FallbackImageGenerator(
        primary,
        backup,
        primary_name=primary_name,
        backup_name=fallback_name,
    )


def reset_provider_caches() -> None:
    """Used by tests or controlled configuration reloads; restart is preferred in production."""
    get_chat_model.cache_clear()
    get_vision_provider.cache_clear()
    get_image_generator.cache_clear()
