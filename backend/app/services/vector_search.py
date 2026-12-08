"""Provider-neutral product image search facade.

Image retrieval runs locally using DINOv2 + Qdrant, followed by DISK +
LightGlue local-feature matching. Cloudflare AI Search is not used.
"""
from functools import lru_cache

from app.core.config import settings


@lru_cache(maxsize=1)
def get_search_provider():
    backend = settings.image_search_backend.lower()
    if backend in {"local_dino_disk_lightglue", "qdrant_dino", "qdrant"}:
        # Imported on first use: the provider loads torch/DINOv2, which the rest of the API does not need.
        from app.ai.providers.qdrant_search import QdrantImageSearch
        return QdrantImageSearch()
    raise ValueError(
        f"Unsupported IMAGE_SEARCH_BACKEND: {settings.image_search_backend}. "
        "Use local_dino_disk_lightglue."
    )


def ensure_collection() -> None:
    get_search_provider().ensure_ready()


def index_image(*, image_id: str, product_id: str, image_path: str, image_type: str) -> None:
    get_search_provider().index_image(
        image_id=image_id,
        product_id=product_id,
        image_path=image_path,
        image_type=image_type,
    )


def search_image(path: str, limit: int = 40) -> list[dict]:
    return get_search_provider().search_image(path, limit)


def index_images(items: list[dict[str, str]]) -> None:
    """Batch-index product images (much more efficient for a 10K-100K catalog)."""
    provider = get_search_provider()
    if not hasattr(provider, "index_images"):
        for item in items:
            provider.index_image(**item)
        return
    provider.index_images(items)


def delete_product_images(product_id: str) -> None:
    """Remove all Qdrant points belonging to a product."""
    provider = get_search_provider()
    if hasattr(provider, "delete_product"):
        provider.delete_product(product_id)
