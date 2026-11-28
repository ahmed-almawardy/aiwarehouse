from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient, models

from app.core.config import settings
from app.services.dino_service import get_dino_service
from app.services.disk_lightglue import get_disk_lightglue_service
from app.services.image_match_scoring import combined_image_match_score, passes_image_match_threshold


@lru_cache(maxsize=1)
def get_qdrant() -> QdrantClient:
    return QdrantClient(
        url=settings.qdrant_url,
        api_key=settings.qdrant_api_key or None,
        timeout=30,
    )


class QdrantImageSearch:
    """Two-stage local search: DINOv2 retrieval, then DISK + LightGlue reranking."""

    def ensure_ready(self) -> None:
        client = get_qdrant()
        collection = settings.qdrant_collection
        if client.collection_exists(collection):
            info = client.get_collection(collection)
            size = info.config.params.vectors.size
            if size != settings.image_embedding_dim:
                raise RuntimeError(
                    f"Qdrant collection {collection!r} has vector size {size}; "
                    f"expected {settings.image_embedding_dim}. Use a new collection and re-index."
                )
            return

        client.create_collection(
            collection_name=collection,
            vectors_config=models.VectorParams(
                size=settings.image_embedding_dim,
                distance=models.Distance.COSINE,
            ),
        )

    @staticmethod
    def _embed(path: str) -> list[float]:
        return get_dino_service().embed(path)

    def index_images(self, items: list[dict[str, str]]) -> None:
        if not items:
            return
        dino = get_dino_service()
        batch_size = settings.image_index_batch_size
        for offset in range(0, len(items), batch_size):
            batch = items[offset:offset + batch_size]
            vectors = dino.embed_batch([item["image_path"] for item in batch])
            points = []
            for item, vector in zip(batch, vectors, strict=True):
                if len(vector) != settings.image_embedding_dim:
                    raise RuntimeError(
                        f"DINO embedding dimension mismatch: expected {settings.image_embedding_dim}, got {len(vector)}"
                    )
                points.append(models.PointStruct(
                    id=item["image_id"],
                    vector=vector,
                    payload={
                        "product_id": item["product_id"],
                        "image_id": item["image_id"],
                        "image_path": str(Path(item["image_path"]).resolve()),
                        "image_type": item.get("image_type", "original"),
                        "embedding_model": settings.dino_model_id,
                        "embedding_version": settings.dino_embedding_version,
                    },
                ))
            get_qdrant().upsert(
                collection_name=settings.qdrant_collection,
                points=points,
                wait=True,
            )
            if settings.precompute_disk_features:
                matcher = get_disk_lightglue_service()
                for item in batch:
                    matcher.get_or_extract(item["image_id"], item["image_path"])
            print(f"DINOv2 indexed {min(offset + len(batch), len(items))}/{len(items)} images")

    def index_image(
        self,
        *,
        image_id: str,
        product_id: str,
        image_path: str,
        image_type: str,
    ) -> None:
        self.index_images([{
            "image_id": image_id,
            "product_id": product_id,
            "image_path": image_path,
            "image_type": image_type,
        }])

    def search_image(self, path: str, limit: int = 40) -> list[dict[str, Any]]:
        query_vector = self._embed(path)
        response = get_qdrant().query_points(
            collection_name=settings.qdrant_collection,
            query=query_vector,
            limit=settings.image_search_prefetch_limit,
            with_payload=True,
        )

        thresholded = []
        for point in response.points:
            dino_score = float(point.score)
            if dino_score < settings.min_retrieval_score:
                continue
            payload = point.payload or {}
            image_path = str(payload.get("image_path", ""))
            if not image_path or not Path(image_path).is_file():
                continue
            # Never mix vectors from SigLIP or another encoder into the DINO collection.
            if payload.get("embedding_model") != settings.dino_model_id:
                continue
            if payload.get("embedding_version") != settings.dino_embedding_version:
                continue
            thresholded.append({
                "product_id": str(payload.get("product_id", "")),
                "image_id": str(payload.get("image_id", point.id)),
                "dino_score": dino_score,
                "score": dino_score,
                "image_path": image_path,
                "source": "dino_disk_lightglue",
            })

        if not thresholded:
            return []

        # Deduplicate images by product before expensive local-feature matching.
        by_product: dict[str, dict[str, Any]] = {}
        for candidate in thresholded:
            product_id = candidate["product_id"]
            if not product_id:
                continue
            current = by_product.get(product_id)
            if current is None or candidate["dino_score"] > current["dino_score"]:
                by_product[product_id] = candidate

        candidates = sorted(
            by_product.values(),
            key=lambda item: item["dino_score"],
            reverse=True,
        )[:settings.lightglue_max_candidates]

        matcher = get_disk_lightglue_service()
        query_features = matcher.extract(path)
        ranked: list[dict[str, Any]] = []

        for candidate in candidates:
            candidate_features = matcher.get_or_extract(
                candidate["image_id"],
                candidate["image_path"],
            )
            local = matcher.match(query_features, candidate_features)
            # The final acceptance score combines global DINO retrieval and
            # local DISK/LightGlue correspondence evidence. It is a ranking
            # score, not a calibrated probability.
            combined = combined_image_match_score(
                candidate["dino_score"],
                local["local_match_score"],
            )

            # Enforce the 88% rule here, before candidates leave the search
            # service or can be promoted by the downstream vision model.
            if not passes_image_match_threshold(
                combined, settings.image_match_threshold
            ):
                continue

            ranked.append({
                **candidate,
                **local,
                "retrieval_score": candidate["dino_score"],
                "score": float(combined),
                "score_percent": round(float(combined) * 100.0, 2),
                "match_threshold_percent": round(settings.image_match_threshold * 100.0, 2),
                "same_product_visual_evidence": (
                    local["geometric_inliers"] >= settings.lightglue_min_inliers
                    and local["inlier_ratio"] >= settings.lightglue_min_inlier_ratio
                ),
            })

        ranked.sort(
            key=lambda item: (
                item["score"],
                item["geometric_inliers"],
                item["dino_score"],
            ),
            reverse=True,
        )
        return ranked[:limit]


    def delete_product(self, product_id: str) -> None:
        """Delete all image vectors belonging to a catalog product."""
        get_qdrant().delete(
            collection_name=settings.qdrant_collection,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="product_id",
                            match=models.MatchValue(value=str(product_id)),
                        )
                    ]
                )
            ),
            wait=True,
        )
