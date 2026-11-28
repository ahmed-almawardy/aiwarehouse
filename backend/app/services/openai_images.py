"""Backward-compatible facade for vision and image generation services.

The historical filename is kept to avoid changing graph imports. Provider
selection is controlled by VISION_PROVIDER and IMAGE_GENERATION_PROVIDER.
"""
import asyncio
from pathlib import Path

from app.ai.factory import get_vision_provider, get_image_generator


async def describe_product_image_async(path: Path) -> dict:
    return await get_vision_provider().describe(path)


async def verify_product_candidates_async(reference: Path, candidates: list[dict]) -> dict:
    return await get_vision_provider().verify(reference, candidates)


async def generate_three_variants_async(source: Path, description: dict) -> list[dict]:
    return await get_image_generator().generate_variants(source, description)


# Synchronous wrappers retained for scripts and compatibility with older code.
def describe_product_image(path: Path) -> dict:
    return asyncio.run(describe_product_image_async(path))


def verify_product_candidates(reference: Path, candidates: list[dict]) -> dict:
    return asyncio.run(verify_product_candidates_async(reference, candidates))


def generate_three_variants(source: Path, description: dict) -> list[dict]:
    return asyncio.run(generate_three_variants_async(source, description))
