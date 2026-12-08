"""Background jobs. Each one is safe to run twice (a worker that dies mid-job hands it back to the queue)."""
from __future__ import annotations

import shutil
from pathlib import Path
from uuid import UUID

from sqlalchemy import select, text

from app.core.config import settings
from app.jobs import db
from app.jobs.celery_app import celery_app
from app.models.entities import ProductImage

# Retried with growing pauses (5 s, 10 s, 20 s … up to 10 min) when Qdrant, the model or the disk is unavailable.
RETRYING = dict(
    bind=True, autoretry_for=(Exception,), retry_backoff=5, retry_backoff_max=600, retry_jitter=True,
    max_retries=settings.background_job_max_retries,
)


@celery_app.task(name="products.index_images", **RETRYING)
def index_product_images(self, product_id: str, image_ids: list[str] | None = None) -> dict:
    """Compute the image-search vectors of a product's photos (all of them, or ``image_ids``) and store them in Qdrant."""
    query = select(ProductImage.id, ProductImage.image_path, ProductImage.image_type).where(
        ProductImage.product_id == UUID(product_id),
    )
    if image_ids:
        query = query.where(ProductImage.id.in_([UUID(item) for item in image_ids]))
    with db.session() as session:
        rows = session.execute(query).all()
    if not rows:
        return {"indexed": 0, "note": "no photos left (the product may have been deleted)"}
    from app.services.vector_search import index_images
    index_images([
        {"image_id": str(row.id), "product_id": product_id, "image_path": row.image_path, "image_type": row.image_type}
        for row in rows
    ])
    return {"indexed": len(rows)}


def _inside_data_dir(path: Path) -> bool:
    root = Path(settings.data_dir).resolve()
    resolved = path.resolve()
    return resolved != root and resolved.is_relative_to(root)


@celery_app.task(name="products.delete_media", **RETRYING)
def delete_product_media(self, product_id: str, product_dir: str | None = None, file_paths: list[str] | None = None) -> dict:
    """After a product is deleted: remove its photo folder, barcode files and search vectors."""
    removed = 0
    if product_dir and _inside_data_dir(Path(product_dir)):
        removed += int(Path(product_dir).exists())
        shutil.rmtree(product_dir, ignore_errors=True)
    for item in file_paths or []:
        path = Path(item)
        if _inside_data_dir(path) and path.exists():
            path.unlink(missing_ok=True)
            removed += 1
    from app.services.vector_search import delete_product_images
    delete_product_images(product_id)
    return {"removed_paths": removed}


@celery_app.task(name="jobs.prune_history")
def prune_job_history() -> dict:
    """Daily (worker schedule): drop finished job history older than BACKGROUND_JOB_HISTORY_DAYS."""
    with db.session() as session:
        deleted = session.execute(text(
            "DELETE FROM background_jobs WHERE status IN ('succeeded', 'failed') "
            "AND finished_at < now() - make_interval(days => :days)"
        ), {"days": settings.background_job_history_days}).rowcount
        session.commit()
    return {"deleted": deleted}
