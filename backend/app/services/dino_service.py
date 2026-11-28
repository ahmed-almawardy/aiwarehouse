from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from threading import RLock

import torch
import torch.nn.functional as F
from PIL import Image, ImageOps
from transformers import AutoImageProcessor, AutoModel

from app.core.config import settings


class DinoEmbeddingService:
    """Global DINOv2 image embeddings used for first-stage retrieval."""

    def __init__(self) -> None:
        requested = settings.image_search_device.lower()
        if requested == "auto":
            self.device = "cuda" if torch.cuda.is_available() else "cpu"
        elif requested.startswith("cuda") and not torch.cuda.is_available():
            raise RuntimeError(
                "IMAGE_SEARCH_DEVICE requests CUDA, but CUDA is not available "
                "inside the API container. Use 'auto' or 'cpu', or configure NVIDIA Container Toolkit."
            )
        else:
            self.device = requested

        self.processor = AutoImageProcessor.from_pretrained(
            settings.dino_model_id,
            cache_dir=str(settings.resolved_model_cache_dir),
        )
        self.model = AutoModel.from_pretrained(
            settings.dino_model_id,
            cache_dir=str(settings.resolved_model_cache_dir),
        ).to(self.device)
        self.model.eval()
        self._lock = RLock()
        self.dimension = int(self.model.config.hidden_size)
        if self.dimension != settings.image_embedding_dim:
            raise RuntimeError(
                f"DINO dimension mismatch: config expects {settings.image_embedding_dim}, "
                f"model {settings.dino_model_id} returns {self.dimension}."
            )

    @torch.inference_mode()
    def embed_batch(self, image_paths: list[str | Path]) -> list[list[float]]:
        if not image_paths:
            return []
        images = []
        for image_path in image_paths:
            with Image.open(Path(image_path)) as source:
                images.append(ImageOps.exif_transpose(source).convert("RGB"))
        inputs = self.processor(images=images, return_tensors="pt")
        inputs = {key: value.to(self.device) for key, value in inputs.items()}
        with self._lock:
            outputs = self.model(**inputs)
            # DINOv2 CLS token is the global image representation.
            embedding = outputs.last_hidden_state[:, 0, :]
            embedding = F.normalize(embedding.float(), p=2, dim=-1)
            return embedding.cpu().tolist()

    def embed(self, image_path: str | Path) -> list[float]:
        return self.embed_batch([image_path])[0]


@lru_cache(maxsize=1)
def get_dino_service() -> DinoEmbeddingService:
    return DinoEmbeddingService()
