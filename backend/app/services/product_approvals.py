from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.entities import AdminNotification, ProductCreationRequest, User
from app.services.storage import public_media_url


def _approval_images(generated_images: list[dict]) -> list[dict[str, str]]:
    if len(generated_images) != 3:
        raise ValueError("Exactly three generated images are required for a product approval request.")
    images: list[dict[str, str]] = []
    names: set[str] = set()
    for item in generated_images:
        variant = str(item.get("variant") or "").strip()
        path = Path(str(item.get("path") or "")).resolve()
        if not variant or variant in names or not path.is_file():
            raise ValueError("A generated product image is missing or has an invalid variant.")
        names.add(variant)
        # Generated previews are published below MEDIA_DIR. Never expose an
        # arbitrary local path from the AI/image provider in a notification.
        images.append({"variant": variant, "url": public_media_url(path)})
    return images


async def submit_product_creation_request(
    db: AsyncSession,
    *,
    moderator: User,
    conversation_id: UUID,
    source_message_id: UUID | None,
    draft: dict[str, Any],
) -> ProductCreationRequest | None:
    """Persist one moderator draft and notify every explicitly flagged Admin."""
    superadmins = (await db.scalars(
        select(User)
        .where(User.role == "admin", User.is_superadmin.is_(True), User.is_active.is_(True))
        .order_by(User.created_at.asc(), User.id.asc())
    )).all()
    if not superadmins:
        return None

    source_image = Path(str(draft.get("source_image_path") or "")).resolve()
    if not source_image.is_file() or settings.uploads_dir.resolve() not in source_image.parents:
        raise ValueError("The original moderator-uploaded photo is missing or is not a private upload.")

    generated_paths = draft.get("generated_images") or []
    preview_images = _approval_images(generated_paths)
    product_name = str(draft.get("product_name") or "").strip()
    description = str(draft.get("description") or "").strip()
    color_name = str(draft.get("color_name") or "").strip()
    color_hex = str(draft.get("color_hex") or "").strip().upper()
    try:
        price = Decimal(str(draft.get("price"))).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("The generated product price is not a valid amount.") from exc
    quantity = draft.get("quantity")
    if not price.is_finite() or price < 0 or price > Decimal("9999999999.99"):
        raise ValueError("Product price must be a non-negative amount that fits NUMERIC(12,2).")
    if not isinstance(quantity, int) or isinstance(quantity, bool) or not 0 <= quantity <= 2_147_483_647:
        raise ValueError("Product quantity must be a non-negative whole number.")
    currency = str(draft.get("currency") or settings.product_currency).strip().upper()
    if not product_name or not description or not color_name or not re.fullmatch(r"#[0-9A-F]{6}", color_hex):
        raise ValueError("The generated product draft is missing its name, bilingual description or valid color.")
    from app.services.product_descriptions import split_bilingual_description
    if not all(split_bilingual_description(description)):
        raise ValueError("The product description must contain Arabic first and English second.")
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("Product currency must be a three-letter currency code.")

    request = ProductCreationRequest(
        moderator_user_id=moderator.id,
        conversation_id=conversation_id,
        source_message_id=source_message_id,
        status="pending",
        product_name=product_name[:255],
        description=description,
        description_data=draft.get("description_data") or {},
        price=price,
        quantity=quantity,
        color_name=color_name[:80],
        color_hex=color_hex,
        currency=currency,
        source_image_path=str(source_image),
        generated_images=[
            {"variant": str(item["variant"]), "path": str(Path(item["path"]).resolve())}
            for item in generated_paths
        ],
    )
    db.add(request)
    await db.flush()

    notification_payload = {
        "approval_id": str(request.id),
        "product_name": request.product_name,
        "description": request.description,
        "description_data": request.description_data or {},
        "price": str(request.price),
        "quantity": request.quantity,
        "color_name": request.color_name,
        "color_hex": request.color_hex,
        "currency": request.currency,
        "original_image_url": f"/api/v1/admin/product-approvals/{request.id}/source-image",
        "generated_images": preview_images,
        "moderator_email": moderator.email,
    }
    for admin in superadmins:
        db.add(AdminNotification(
            recipient_user_id=admin.id,
            event_type="product.approval_requested",
            title="Moderator product approval requested",
            message=f"{moderator.email} submitted {request.product_name} for product creation approval.",
            resource_type="product_approval",
            resource_id=request.id,
            payload=notification_payload,
        ))
    return request


def serialize_approval_request(request: ProductCreationRequest, moderator: User) -> dict:
    preview_images = _approval_images(request.generated_images or [])
    return {
        "id": str(request.id),
        "status": request.status,
        "product_name": request.product_name,
        "description": request.description,
        "description_data": request.description_data or {},
        "price": str(request.price),
        "quantity": int(request.quantity),
        "color_name": request.color_name,
        "color_hex": request.color_hex,
        "currency": request.currency,
        "original_image_url": f"/api/v1/admin/product-approvals/{request.id}/source-image",
        "generated_images": preview_images,
        "moderator": {
            "id": str(moderator.id),
            "email": moderator.email,
            "name": moderator.email.split("@", 1)[0],
        },
        "created_at": request.created_at.isoformat() if request.created_at else None,
        "rejection_reason": request.rejection_reason,
        "product_id": str(request.product_id) if request.product_id else None,
    }
