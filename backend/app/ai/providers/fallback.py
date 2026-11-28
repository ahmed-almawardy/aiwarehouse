"""All-or-nothing fallback wrapper for product image generation."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Protocol

logger = logging.getLogger(__name__)


class ImageGenerator(Protocol):
    async def generate_variants(
        self, source: Path, description: dict[str, Any]
    ) -> list[dict[str, str]]: ...


class FallbackImageGenerator:
    """Use the primary provider; regenerate the complete set with backup on any failure."""

    def __init__(
        self,
        primary: ImageGenerator,
        backup: ImageGenerator,
        *,
        primary_name: str,
        backup_name: str,
    ) -> None:
        self.primary = primary
        self.backup = backup
        self.primary_name = primary_name
        self.backup_name = backup_name

    async def generate_variants(
        self, source: Path, description: dict[str, Any]
    ) -> list[dict[str, str]]:
        primary_results: list[dict[str, str]] = []
        try:
            primary_results = await self.primary.generate_variants(source, description)
            self._validate_complete_set(primary_results, self.primary_name)
            logger.info("Product images generated successfully with primary provider '%s'", self.primary_name)
            return primary_results
        except Exception as primary_error:
            self._remove_partial_files(primary_results)
            logger.warning(
                "Primary image provider '%s' failed (%s); retrying the complete three-variant set with '%s'.",
                self.primary_name,
                type(primary_error).__name__,
                self.backup_name,
                exc_info=True,
            )

        backup_results: list[dict[str, str]] = []
        try:
            backup_results = await self.backup.generate_variants(source, description)
            self._validate_complete_set(backup_results, self.backup_name)
            logger.info("Product images generated successfully with fallback provider '%s'", self.backup_name)
            return backup_results
        except Exception as backup_error:
            self._remove_partial_files(backup_results)
            logger.exception("Fallback image provider '%s' also failed", self.backup_name)
            raise RuntimeError(
                f"Both image providers failed: primary '{self.primary_name}', fallback '{self.backup_name}'. "
                "No product images were accepted; retry after checking provider credentials and availability."
            ) from backup_error

    @staticmethod
    def _remove_partial_files(results: list[dict[str, str]]) -> None:
        for item in results:
            path = item.get("path")
            if path:
                try:
                    Path(path).unlink(missing_ok=True)
                except OSError:
                    logger.warning("Could not remove a partial image-generation output")

    @staticmethod
    def _validate_complete_set(results: list[dict[str, str]], provider_name: str) -> None:
        expected = {"studio", "lifestyle", "editorial"}
        names = [str(item.get("variant") or "") for item in results]
        if len(results) != 3 or set(names) != expected:
            raise RuntimeError(f"Image provider '{provider_name}' did not return exactly the three required variants")
        missing = [item.get("path") for item in results if not item.get("path") or not Path(item["path"]).is_file()]
        if missing:
            raise RuntimeError(f"Image provider '{provider_name}' returned missing image files")
