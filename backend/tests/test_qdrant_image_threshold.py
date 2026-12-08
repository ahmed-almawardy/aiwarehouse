from types import SimpleNamespace

import pytest

pytest.importorskip("qdrant_client", reason="qdrant-client is required for provider integration tests")
pytest.importorskip("torch", reason="torch (image search) is installed in the API Docker image")

from app.ai.providers import qdrant_search
from app.ai.providers.qdrant_search import QdrantImageSearch
from app.core.config import settings


class FakeQdrant:
    def __init__(self, points):
        self.points = points

    def query_points(self, **kwargs):
        return SimpleNamespace(points=self.points)


class FakeMatcher:
    def extract(self, path):
        return {"query": True}

    def get_or_extract(self, image_id, image_path):
        return {"local_score": image_path}

    def match(self, query_features, candidate_features):
        return {
            "match_count": 20,
            "geometric_inliers": 16,
            "inlier_ratio": 0.80,
            "local_match_score": candidate_features["local_score"],
        }


@pytest.mark.parametrize(
    ("local_score", "expected_count"),
    [
        (0.70, 1),      # 0.72*0.95 + 0.28*0.70 = exactly 0.88
        (0.699, 0),     # 87.972%, must be rejected
        (0.75, 1),      # 89.4%, must pass
    ],
)
def test_qdrant_search_enforces_final_88_percent_threshold(
    tmp_path,
    monkeypatch,
    local_score,
    expected_count,
):
    query_path = tmp_path / "query.jpg"
    query_path.write_bytes(b"query-image-placeholder")
    candidate_path = tmp_path / "candidate.jpg"
    candidate_path.write_bytes(b"candidate-image-placeholder")

    points = [
        SimpleNamespace(
            id="image-1",
            score=0.95,
            payload={
                "product_id": "product-1",
                "image_id": "image-1",
                "image_path": str(candidate_path),
                "embedding_model": settings.dino_model_id,
                "embedding_version": settings.dino_embedding_version,
            },
        )
    ]

    monkeypatch.setattr(
        qdrant_search.QdrantImageSearch,
        "_embed",
        staticmethod(lambda path: [0.0] * settings.image_embedding_dim),
    )
    monkeypatch.setattr(
        qdrant_search,
        "get_qdrant",
        lambda: FakeQdrant(points),
    )
    monkeypatch.setattr(
        qdrant_search,
        "get_disk_lightglue_service",
        lambda: FakeMatcher(),
    )
    monkeypatch.setattr(settings, "image_match_threshold", 0.88)
    monkeypatch.setattr(settings, "min_retrieval_score", 0.15)
    monkeypatch.setattr(settings, "image_search_prefetch_limit", 100)
    monkeypatch.setattr(settings, "lightglue_max_candidates", 20)
    monkeypatch.setattr(settings, "lightglue_min_inliers", 10)
    monkeypatch.setattr(settings, "lightglue_min_inlier_ratio", 0.20)

    # Inject the local score returned by the fake matcher.
    FakeMatcher.match = lambda self, query_features, candidate_features: {
        "match_count": 20,
        "geometric_inliers": 16,
        "inlier_ratio": 0.80,
        "local_match_score": local_score,
    }

    results = QdrantImageSearch().search_image(str(query_path), limit=10)

    assert len(results) == expected_count
    for result in results:
        assert result["score"] >= 0.88
        assert result["score_percent"] >= 88.0
        assert result["match_threshold_percent"] == 88.0
