from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol


class VisionProvider(Protocol):
    async def describe(self, image_path: Path) -> dict[str, Any]: ...
    async def verify(self, reference: Path, candidates: list[dict[str, Any]]) -> dict[str, Any]: ...


class ImageGenerationProvider(Protocol):
    async def generate_variants(
        self, source: Path, description: dict[str, Any]
    ) -> list[dict[str, Any]]: ...


class ProductImageSearch(Protocol):
    def ensure_ready(self) -> None: ...
    def index_image(
        self, *, image_id: str, product_id: str, image_path: str, image_type: str
    ) -> None: ...
    def search_image(self, path: str, limit: int = 40) -> list[dict[str, Any]]: ...
