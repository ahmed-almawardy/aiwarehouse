# from __future__ import annotations
#
# from functools import lru_cache
#
# from langchain_openai import ChatOpenAI
#
# from app.core.config import settings
# from app.ai.providers.cloudflare import CloudflareVisionProvider, CloudflareFluxImageGenerator
# from app.ai.providers.gemini import GeminiVisionProvider
# from app.ai.providers.openai import OpenAIVisionProvider, OpenAIImageGenerator
# from app.ai.providers.pollinations import PollinationsImageGenerator
#
#
# def _chat_base_url() -> str | None:
#     provider = settings.chat_provider.lower()
#     if provider == "cloudflare":
#         return settings.workers_ai_base_url
#     if provider == "openai":
#         return settings.chat_base_url or None
#     if provider == "groq":
#         return settings.groq_base_url or "https://api.groq.com/openai/v1"
#     if provider == "gemini":
#         return settings.gemini_base_url
#     raise ValueError(f"Unsupported CHAT_PROVIDER: {settings.chat_provider}")
#
#
# def _chat_api_key() -> str:
#     provider = settings.chat_provider.lower()
#     if provider == "cloudflare":
#         if not settings.cloudflare_api_token:
#             raise RuntimeError("CLOUDFLARE_API_TOKEN is required")
#         return settings.cloudflare_api_token
#     if provider == "openai":
#         if not settings.chat_api_key:
#             raise RuntimeError("CHAT_API_KEY is required")
#         return settings.chat_api_key
#     if provider == "groq":
#         key = settings.groq_api_key or settings.chat_api_key
#         if not key:
#             raise RuntimeError("GROQ_API_KEY is required (free key: https://console.groq.com)")
#         return key
#     if provider == "gemini":
#         key = settings.gemini_api_key or settings.chat_api_key
#         if not key:
#             raise RuntimeError("GEMINI_API_KEY is required (free key: https://aistudio.google.com)")
#         return key
#     raise ValueError(f"Unsupported CHAT_PROVIDER: {settings.chat_provider}")
#
#
# @lru_cache(maxsize=1)
# def get_chat_model() -> ChatOpenAI:
#     """A LangChain chat model configured independently from the LangGraph graph."""
#     return ChatOpenAI(
#         model=settings.chat_model,
#         api_key=_chat_api_key(),
#         base_url=_chat_base_url(),
#         temperature=0,
#         max_retries=2,
#         timeout=180,
#     )
#
#
# @lru_cache(maxsize=1)
# def get_vision_provider():
#     provider = settings.vision_provider.lower()
#     if provider == "cloudflare":
#         return CloudflareVisionProvider()
#     if provider == "openai":
#         return OpenAIVisionProvider()
#     if provider == "gemini":
#         return GeminiVisionProvider()
#     raise ValueError(f"Unsupported VISION_PROVIDER: {settings.vision_provider}")
#
#
# @lru_cache(maxsize=1)
# def get_image_generator():
#     provider = settings.image_generation_provider.lower()
#     if provider == "cloudflare":
#         return CloudflareFluxImageGenerator()
#     if provider == "openai":
#         return OpenAIImageGenerator()
#     if provider == "pollinations":
#         return PollinationsImageGenerator()
#     raise ValueError(
#         f"Unsupported IMAGE_GENERATION_PROVIDER: {settings.image_generation_provider}"
#     )
#
#
# def reset_provider_caches() -> None:
#     """Used by tests or controlled configuration reloads; restart is preferred in production."""
#     get_chat_model.cache_clear()
#     get_vision_provider.cache_clear()
#     get_image_generator.cache_clear()


from __future__ import annotations

from functools import lru_cache

from langchain_openai import ChatOpenAI

from app.core.config import settings
from app.ai.providers.cloudflare import CloudflareVisionProvider, CloudflareFluxImageGenerator
from app.ai.providers.openai import OpenAIVisionProvider, OpenAIImageGenerator
from app.ai.providers.groq import GroqVisionProvider


def _chat_base_url() -> str | None:
    provider = settings.chat_provider.lower()
    if provider == "cloudflare":
        return settings.workers_ai_base_url
    if provider == "openai":
        return settings.chat_base_url or None
    raise ValueError(f"Unsupported CHAT_PROVIDER: {settings.chat_provider}")


def _chat_api_key() -> str:
    provider = settings.chat_provider.lower()
    if provider == "cloudflare":
        if not settings.cloudflare_api_token:
            raise RuntimeError("CLOUDFLARE_API_TOKEN is required")
        return settings.cloudflare_api_token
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


@lru_cache(maxsize=1)
def get_image_generator():
    provider = settings.image_generation_provider.lower()
    if provider == "cloudflare":
        return CloudflareFluxImageGenerator()
    if provider == "openai":
        return OpenAIImageGenerator()
    raise ValueError(
        f"Unsupported IMAGE_GENERATION_PROVIDER: {settings.image_generation_provider}"
    )


def reset_provider_caches() -> None:
    """Used by tests or controlled configuration reloads; restart is preferred in production."""
    get_chat_model.cache_clear()
    get_vision_provider.cache_clear()
    get_image_generator.cache_clear()
