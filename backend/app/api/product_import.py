"""Import a product from an Amazon, Noon or Jumia link (Admin/Dev). Nothing is created here but the store's dealer
merchant: the result fills the Add product form, and the user creates the product from there.

POST /api/v1/product-import {url}      -> the product, its variants and what was skipped
POST /api/v1/product-import/pages      -> the same, from pages the person's browser fetched (a gzipped JSON "bundle":
                                          {url, pages: [{key, status, text, cookies}]}); answers {need: [...]} while
                                          the browser still has pages to fetch ("Send to AI Warehouse")
GET  /api/v1/product-import/media?url=  -> one store photo or video, for the browser to add to the form
"""
import json
import logging
import zlib
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_admin_or_dev
from app.core.config import settings
from app.db.session import get_db
from app.models.entities import Merchant, User
from app.services.inventory import merchant_dict
from app.services.product_import import ImportProblem, fetch_photo, import_captured, import_listing, open_video
from app.services.product_import.web import BrowserSession

router = APIRouter(prefix="/api/v1/product-import", tags=["Product import"])
logger = logging.getLogger("app.product_import")


class ImportIn(BaseModel):
    url: str = Field(min_length=10, max_length=4096)


#: A bundle of pages from the browser: at most this much compressed, and this much once unpacked.
MAX_BUNDLE_BYTES = 60 * 1024 * 1024
MAX_UNPACKED_BYTES = 400 * 1024 * 1024
MAX_PAGE_CHARS = 10_000_000


def _unpack(raw: bytes) -> dict:
    """The JSON of a bundle (gzipped, or plain when the browser cannot compress)."""
    if raw[:2] == b"\x1f\x8b":
        inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            raw = inflater.decompress(raw, MAX_UNPACKED_BYTES + 1)
        except zlib.error as error:
            raise HTTPException(status_code=422, detail="The pages sent by the browser could not be read.") from error
        if len(raw) > MAX_UNPACKED_BYTES or inflater.unconsumed_tail:
            raise HTTPException(status_code=413, detail="The pages sent by the browser are too large.")
    try:
        data = json.loads(raw)
    except ValueError as error:
        raise HTTPException(status_code=422, detail="The pages sent by the browser could not be read.") from error
    if not isinstance(data, dict):
        raise HTTPException(status_code=422, detail="The pages sent by the browser could not be read.")
    return data


def _problem(problem: ImportProblem) -> HTTPException:
    return HTTPException(status_code=problem.status, detail={"message": problem.message, "reason": problem.reason})


async def ensure_dealer(db: AsyncSession, name: str, *, commit: bool = True) -> Merchant:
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
    if commit:
        await db.commit()
        await db.refresh(merchant)
    else:
        await db.flush()
    return merchant


@router.post("")
async def import_from_url(payload: ImportIn, db: AsyncSession = Depends(get_db), _user: User = Depends(require_admin_or_dev)):
    try:
        data = await import_listing(payload.url)
    except ImportProblem as problem:
        logger.warning("product import of %s failed: %s (%s)%s", payload.url, problem.reason, problem.message,
                       "" if BrowserSession is not None else " [curl_cffi is not installed: rebuild the API image]")
        raise _problem(problem) from problem
    data["merchant"] = merchant_dict(await ensure_dealer(db, data["merchant_name"]))
    return data


@router.post("/pages")
async def import_from_pages(bundle: UploadFile = File(...), db: AsyncSession = Depends(get_db), _user: User = Depends(require_admin_or_dev)):
    raw = await bundle.read(MAX_BUNDLE_BYTES + 1)
    if len(raw) > MAX_BUNDLE_BYTES:
        raise HTTPException(status_code=413, detail="The pages sent by the browser are too large.")
    data = _unpack(raw)
    pages = {
        item["key"]: {"status": item.get("status") if isinstance(item.get("status"), int) else 0,
                      "text": str(item.get("text") or "")[:MAX_PAGE_CHARS], "cookies": bool(item.get("cookies"))}
        for item in data.get("pages") or [] if isinstance(item, dict) and isinstance(item.get("key"), str)
    }
    url = str(data.get("url") or "")[:4096]
    try:
        result = await import_captured(url, pages)
    except ImportProblem as problem:
        logger.warning("product import from the browser of %s failed: %s (%s)", url, problem.reason, problem.message)
        raise _problem(problem) from problem
    if "need" in result:
        return result
    result["merchant"] = merchant_dict(await ensure_dealer(db, result["merchant_name"]))
    return result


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
