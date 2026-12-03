"""Narrow, expiring media access used by Civitai's remote image workers."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.services.civitai_source_media import CivitaiSourceUrlError, resolve_civitai_source_token

router = APIRouter(tags=["Civitai temporary source media"])


@router.get("/api/internal/civitai-source/{token}", include_in_schema=False)
async def get_temporary_civitai_source(token: str):
    """Serve exactly one HMAC-authorized image, without exposing private uploads."""
    try:
        path, mime_type = resolve_civitai_source_token(token)
    except TimeoutError as exc:
        raise HTTPException(status_code=410, detail="Temporary source image URL expired") from exc
    except (CivitaiSourceUrlError, FileNotFoundError, OSError) as exc:
        raise HTTPException(status_code=404, detail="Temporary source image not found") from exc

    return FileResponse(
        path,
        media_type=mime_type,
        headers={
            "Cache-Control": "private, no-store, max-age=0",
            "X-Content-Type-Options": "nosniff",
        },
    )
