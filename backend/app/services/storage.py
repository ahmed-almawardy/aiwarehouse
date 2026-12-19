import asyncio
import io
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import settings

async def save_upload(file: UploadFile, *, private: bool = True) -> Path:
    max_bytes = settings.max_upload_mb * 1024 * 1024
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail=f"Image exceeds {settings.max_upload_mb} MB")
    # Decoding and re-encoding run in a worker thread: the server keeps answering, and several photos of one save are
    # encoded at the same time (Pillow works outside Python's global lock).
    return await asyncio.to_thread(_encode_jpeg, data, private)


def _encode_jpeg(data: bytes, private: bool) -> Path:
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.verify()
        with Image.open(io.BytesIO(data)) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            if image.width * image.height > 40_000_000:
                raise HTTPException(status_code=413, detail="Image dimensions are too large")
            root = settings.uploads_dir if private else settings.media_dir / "products"
            root.mkdir(parents=True, exist_ok=True)
            path = root / f"{uuid.uuid4().hex}.jpg"
            image.save(path, format="JPEG", quality=92, optimize=True)
            return path
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise HTTPException(status_code=400, detail="Invalid or unsupported image")


def public_media_url(path: Path) -> str:
    try:
        relative = path.resolve().relative_to(settings.media_dir.resolve())
    except ValueError as exc:
        raise ValueError("The path is outside the public media directory") from exc
    return "/media/" + relative.as_posix()


def copy_into_product_media(source: Path, product_id: str, filename: str) -> Path:
    import shutil
    folder = settings.media_dir / "products" / product_id
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / filename
    shutil.copy2(source, destination)
    return destination
