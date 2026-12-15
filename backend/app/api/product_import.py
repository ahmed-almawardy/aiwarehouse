"""Import a product from an Amazon, Noon or Jumia link (Admin/Dev). Nothing is created here but the store's dealer
merchant: the result fills the Add product form, and the user creates the product from there.

POST /api/v1/product-import {url}      -> the product, its variants and what was skipped
GET  /api/v1/product-import/media?url=  -> one store photo or video, for the browser to add to the form
"""
import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_admin_or_dev
from app.core.config import settings
from app.db.session import get_db
from app.models.entities import Merchant, User
from app.services.inventory import merchant_dict
from app.services.product_import import ImportProblem, fetch_photo, import_listing, open_video

router = APIRouter(prefix="/api/v1/product-import", tags=["Product import"])
logger = logging.getLogger("app.product_import")


class ImportIn(BaseModel):
    url: str = Field(min_length=10, max_length=4096)


def _problem(problem: ImportProblem) -> HTTPException:
    return HTTPException(status_code=problem.status, detail={"message": problem.message, "reason": problem.reason})


async def ensure_dealer(db: AsyncSession, name: str) -> Merchant:
    """The store's merchant, always a dealer (an existing one with that name is made an active dealer)."""
    merchant = await db.scalar(select(Merchant).where(func.lower(Merchant.name) == name.lower()))
    if merchant is None:
        slug, suffix = name.lower(), 2
        while await db.scalar(select(Merchant.id).where(Merchant.slug == slug)) is not None:
            slug, suffix = f"{name.lower()}-{suffix}", suffix + 1
        merchant = Merchant(name=name, slug=slug, merchant_type="dealer", is_active=True, is_system=False)
        db.add(merchant)
    elif merchant.merchant_type != "dealer" or not merchant.is_active:
        merchant.merchant_type, merchant.is_active = "dealer", True
    else:
        return merchant
    await db.commit()
    await db.refresh(merchant)
    return merchant


@router.post("")
async def import_from_url(payload: ImportIn, db: AsyncSession = Depends(get_db), _user: User = Depends(require_admin_or_dev)):
    try:
        data = await import_listing(payload.url)
    except ImportProblem as problem:
        logger.warning("product import of %s failed: %s (%s)", payload.url, problem.reason, problem.message)
        raise _problem(problem) from problem
    data["merchant"] = merchant_dict(await ensure_dealer(db, data["merchant_name"]))
    return data


@router.get("/media")
async def import_media(
    url: str = Query(min_length=10, max_length=4096),
    kind: Literal["photo", "video"] = "photo",
    _user: User = Depends(require_admin_or_dev),
):
    try:
        if kind == "photo":
            body, content_type = await fetch_photo(url)
            return Response(body, media_type=content_type, headers={"Cache-Control": "private, max-age=600"})
        content_type, chunks = await open_video(url, settings.max_video_mb * 1024 * 1024)
        return StreamingResponse(chunks, media_type=content_type)
    except ImportProblem as problem:
        raise _problem(problem) from problem
