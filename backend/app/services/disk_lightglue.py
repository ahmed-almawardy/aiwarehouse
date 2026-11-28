from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path
from threading import RLock
from typing import Any

import cv2
import numpy as np
import torch
from lightglue import DISK, LightGlue
from lightglue.utils import load_image, rbd

from app.core.config import settings


def _move_to_device(value: Any, device: str) -> Any:
    if isinstance(value, torch.Tensor):
        return value.to(device)
    if isinstance(value, dict):
        return {key: _move_to_device(item, device) for key, item in value.items()}
    if isinstance(value, list):
        return [_move_to_device(item, device) for item in value]
    if isinstance(value, tuple):
        return tuple(_move_to_device(item, device) for item in value)
    return value


def _to_cpu(value: Any) -> Any:
    if isinstance(value, torch.Tensor):
        return value.detach().cpu()
    if isinstance(value, dict):
        return {key: _to_cpu(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_to_cpu(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_to_cpu(item) for item in value)
    return value


class DiskLightGlueService:
    """Local DISK feature extraction and LightGlue pairwise matching."""

    def __init__(self) -> None:
        requested = settings.image_search_device.lower()
        if requested == "auto":
            self.device = "cuda" if torch.cuda.is_available() else "cpu"
        elif requested.startswith("cuda") and not torch.cuda.is_available():
            raise RuntimeError("CUDA requested for DISK/LightGlue, but CUDA is unavailable")
        else:
            self.device = requested

        self.extractor = DISK(
            max_num_keypoints=settings.disk_max_keypoints
        ).eval().to(self.device)
        self.matcher = LightGlue(
            features="disk",
            depth_confidence=settings.lightglue_depth_confidence,
            width_confidence=settings.lightglue_width_confidence,
        ).eval().to(self.device)
        self.cache_dir = settings.resolved_image_feature_cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._model_lock = RLock()
        self._cache_lock = RLock()

    def _cache_path(self, image_id: str, image_path: str | Path) -> Path:
        source = Path(image_path).resolve()
        stat = source.stat()
        key_source = (
            f"{image_id}|{source}|{stat.st_size}|{stat.st_mtime_ns}|"
            f"disk-kp{settings.disk_max_keypoints}-v1"
        )
        key = hashlib.sha256(key_source.encode()).hexdigest()
        return self.cache_dir / f"{key}.pt"

    @torch.inference_mode()
    def extract(self, image_path: str | Path) -> dict[str, Any]:
        image = load_image(str(image_path)).to(self.device)
        with self._model_lock:
            return self.extractor.extract(image)

    def get_or_extract(
        self,
        image_id: str,
        image_path: str | Path,
    ) -> dict[str, Any]:
        cache_path = self._cache_path(image_id, image_path)
        with self._cache_lock:
            if cache_path.is_file():
                try:
                    features = torch.load(
                        cache_path,
                        map_location="cpu",
                        weights_only=True,
                    )
                    return _move_to_device(features, self.device)
                except Exception:
                    # A corrupt or incompatible feature cache is safely rebuilt.
                    cache_path.unlink(missing_ok=True)

            features = self.extract(image_path)
            temporary = cache_path.with_suffix(f".{Path(image_path).stat().st_mtime_ns}.tmp")
            torch.save(_to_cpu(features), temporary)
            temporary.replace(cache_path)
            return features

    @torch.inference_mode()
    def match(
        self,
        features0: dict[str, Any],
        features1: dict[str, Any],
    ) -> dict[str, float | int]:
        with self._model_lock:
            matched = self.matcher({"image0": features0, "image1": features1})
        f0, f1, matched = [rbd(item) for item in (features0, features1, matched)]
        pairs = matched.get("matches")
        match_count = int(pairs.shape[0]) if pairs is not None else 0

        if match_count < 4:
            return {
                "match_count": match_count,
                "geometric_inliers": 0,
                "inlier_ratio": 0.0,
                "local_match_score": 0.0,
            }

        points0 = f0["keypoints"][pairs[..., 0]].detach().cpu().numpy().astype(np.float32)
        points1 = f1["keypoints"][pairs[..., 1]].detach().cpu().numpy().astype(np.float32)

        # Homography/RANSAC is useful for planar packaging, labels and near-planar views.
        # It is evidence, not a universal identity test for strongly 3D objects.
        try:
            _, mask = cv2.findHomography(points0, points1, cv2.RANSAC, 5.0)
        except cv2.error:
            mask = None
        inliers = int(mask.ravel().sum()) if mask is not None else 0
        ratio = float(inliers / match_count) if match_count else 0.0
        local_score = min(inliers / 30.0, 1.0) * ratio

        return {
            "match_count": match_count,
            "geometric_inliers": inliers,
            "inlier_ratio": ratio,
            "local_match_score": float(local_score),
        }


@lru_cache(maxsize=1)
def get_disk_lightglue_service() -> DiskLightGlueService:
    return DiskLightGlueService()
