"""Photos and videos of products and variants: validation, storage and the API shape.

* A product's photos are ``ProductImage`` rows (type ``original``); a variant's photos and every video are
  ``ProductMedia`` rows. A variant's first photo is also kept in ``ProductProp.photo_path`` (its cover).
* Photos are re-encoded as JPEG by ``save_upload``. Videos (MP4, WebM or MOV) are streamed to disk untouched and
  checked by their first bytes, so a renamed file is refused.
"""
from __future__ import annotations

import uuid
from pathlib import Path
from uuid import UUID

from fastapi import UploadFile
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.entities import ProductMedia, ProductProp
from app.services.field_errors import FieldValueError
from app.services.storage import copy_into_product_media, save_upload

PHOTO_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_PHOTO_BYTES = 15 * 1024 * 1024
VIDEO_TYPES = {"video/mp4": ".mp4", "video/webm": ".webm", "video/quicktime": ".mov"}
_CHUNK = 1024 * 1024


def _is_video_container(head: bytes, content_type: str) -> bool:
    if content_type == "video/webm":
        return head[:4] == b"\x1a\x45\xdf\xa3"  # EBML header
    return head[4:8] == b"ftyp"  # ISO base media file (MP4 / MOV)


async def store_photo(upload: UploadFile, product_id: UUID, name: str, saved: list[Path]) -> Path:
    """Validate one uploaded photo and copy it into the product's media folder (tracked in ``saved`` for clean-up)."""
    label = upload.filename or "Photo"
    if (upload.content_type or "").lower() not in PHOTO_TYPES:
        raise FieldValueError(f"{label}: use a JPG, PNG or WebP image.", field="photo", reason="photo_type", values=[label])
    temporary = await save_upload(upload, private=True)
    try:
        if temporary.stat().st_size > MAX_PHOTO_BYTES:
            raise FieldValueError(f"{label} is larger than 15 MB.", field="photo", reason="photo_size", values=[label])
        destination = copy_into_product_media(temporary, str(product_id), name)
    finally:
        temporary.unlink(missing_ok=True)
    saved.append(destination)
    return destination


async def store_video(upload: UploadFile, product_id: UUID, saved: list[Path]) -> tuple[Path, str, int]:
    """Stream one uploaded video into the product's media folder. Returns (path, content type, size in bytes)."""
    label = upload.filename or "Video"
    content_type = (upload.content_type or "").lower()
    if content_type not in VIDEO_TYPES:
        raise FieldValueError(f"{label}: use an MP4, WebM or MOV video.", field="video", reason="video_type", values=[label])
    limit = settings.max_video_mb * 1024 * 1024
    folder = settings.media_dir / "products" / str(product_id)
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / f"video-{uuid.uuid4().hex}{VIDEO_TYPES[content_type]}"
    size = 0
    try:
        with destination.open("wb") as stream:
            while chunk := await upload.read(_CHUNK):
                if size == 0 and not _is_video_container(chunk[:12], content_type):
                    raise FieldValueError(f"{label} is not a valid video file.", field="video", reason="video_type", values=[label])
                size += len(chunk)
                if size > limit:
                    raise FieldValueError(
                        f"{label} is larger than {settings.max_video_mb} MB.", field="video", reason="video_size", values=[label],
                    )
                stream.write(chunk)
        if size == 0:
            raise FieldValueError(f"{label} is empty.", field="video", reason="video_type", values=[label])
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    saved.append(destination)
    return destination, content_type, size


async def next_position(db: AsyncSession, product_id: UUID, prop_id: UUID | None, kind: str, generated: bool = False) -> int:
    statement = select(func.coalesce(func.max(ProductMedia.position), -1)).where(
        ProductMedia.product_id == product_id, ProductMedia.kind == kind, ProductMedia.is_generated.is_(generated),
        ProductMedia.product_prop_id.is_(None) if prop_id is None else ProductMedia.product_prop_id == prop_id,
    )
    return int(await db.scalar(statement) or 0) + 1


async def add_media(
    db: AsyncSession, product_id: UUID, prop: ProductProp | None, *, kind: str, path: Path,
    content_type: str | None = None, size: int | None = None, actor_user_id=None, generated: bool = False,
) -> ProductMedia:
    """Append one photo/video row; a variant's first photo also becomes its cover (``photo_path``).

    ``generated``: made by the AI assistant; such a photo is listed apart and never becomes the cover.
    """
    try:
        actor = UUID(str(actor_user_id)) if actor_user_id else None
    except (TypeError, ValueError):
        actor = None
    row = ProductMedia(
        product_id=product_id, product_prop_id=prop.id if prop else None, kind=kind, file_path=str(path),
        content_type=content_type or ("image/jpeg" if kind == "photo" else None),
        size_bytes=size if size is not None else (path.stat().st_size if path.is_file() else None),
        position=await next_position(db, product_id, prop.id if prop else None, kind, generated), actor_user_id=actor,
        is_generated=generated,
    )
    db.add(row)
    if prop is not None and kind == "photo" and not generated and not prop.photo_path:
        prop.photo_path = str(path)
    await db.flush()
    return row


def media_dict(row: ProductMedia) -> dict | None:
    """API shape of one media row; None when its file is gone."""
    from app.services.catalog import media_url

    path = Path(row.file_path)
    url = media_url(row.file_path)
    if not url or not path.is_file():
        return None
    return {"id": str(row.id), "kind": row.kind, "url": url, "content_type": row.content_type, "size_bytes": row.size_bytes}


def media_list(rows, kind: str, generated: bool = False) -> list[dict]:
    """The photos (or videos) of one owner in order; ``generated``: the AI-generated ones instead of the person's own."""
    items = sorted(
        (row for row in rows if row.kind == kind and bool(getattr(row, "is_generated", False)) == generated),
        key=lambda row: (row.position, str(row.created_at), str(row.id)),
    )
    return [item for item in (media_dict(row) for row in items) if item]


def cover_path(props) -> str | None:
    """The product's photo: the first photo (in order) of its first created variant that has one; never an AI one."""
    for prop in sorted(props, key=lambda item: (item.created_at, str(item.id))):
        photos = sorted(
            (row for row in (prop.__dict__.get("media") or []) if row.kind == "photo" and not getattr(row, "is_generated", False)),
            key=lambda row: (row.position, str(row.created_at), str(row.id)),
        )
        for row in photos:
            if Path(row.file_path).is_file():
                return row.file_path
        if prop.photo_path and Path(prop.photo_path).is_file():
            return prop.photo_path
    return None


async def sync_product_cover(db: AsyncSession, product_id: UUID) -> str | None:
    """Keep the product's one photo (``product_images``, used by image search) equal to its first variant's first photo.

    Older product-level photos are replaced (their rows only; files stay). Returns the new image's id when it changed, to
    be indexed for image search after the commit.
    """
    from sqlalchemy.orm import selectinload

    from app.models.entities import ProductImage

    props = (await db.scalars(
        select(ProductProp).where(ProductProp.product_id == product_id).options(selectinload(ProductProp.media))
        .execution_options(populate_existing=True)
    )).all()
    cover = cover_path(props)
    if cover is None:
        return None
    originals = (await db.scalars(select(ProductImage).where(
        ProductImage.product_id == product_id, ProductImage.image_type == "original",
    ))).all()
    if len(originals) == 1 and originals[0].image_path == cover:
        return None
    for row in originals:
        await db.delete(row)
    image = ProductImage(product_id=product_id, image_path=cover, image_type="original", variant="cover")
    db.add(image)
    await db.flush()
    return str(image.id)
