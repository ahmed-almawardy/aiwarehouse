from fastapi import APIRouter, Depends, Request, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

# from app.api.dependencies import get_current_user
from app.api.dependencies import require_chatbot_access

from app.db.session import get_db
from app.models.entities import User, UserMemorySetting
from app.schemas.auth import MemorySettingsPatch

router = APIRouter(prefix="/api/v1/me", tags=["Personalization memory"])


def namespace_for(user_id: str):
    return ("users", user_id, "memories")


@router.get("/memory-settings")
async def get_memory_settings(db: AsyncSession = Depends(get_db), user: User = Depends(require_chatbot_access)):
    settings_row = await db.get(UserMemorySetting, user.id)
    return {"enabled": bool(settings_row.enabled) if settings_row else False}


@router.patch("/memory-settings")
async def patch_memory_settings(
    payload: MemorySettingsPatch,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_chatbot_access),
):
    settings_row = await db.get(UserMemorySetting, user.id)
    if settings_row is None:
        settings_row = UserMemorySetting(user_id=user.id, enabled=payload.enabled)
        db.add(settings_row)
    else:
        settings_row.enabled = payload.enabled
    await db.commit()
    return {"enabled": settings_row.enabled}


@router.get("/memories")
async def list_memories(request: Request, user: User = Depends(require_chatbot_access)):
    store = request.app.state.memory_store
    items = await store.asearch(namespace_for(str(user.id)), limit=100)
    return {"items": [
        {
            "id": item.key,
            "content": item.value.get("content", ""),
            "category": item.value.get("category", "preference"),
            "created_at": item.created_at.isoformat() if item.created_at else None,
            "updated_at": item.updated_at.isoformat() if item.updated_at else None,
        }
        for item in items
    ]}


@router.delete("/memories/{memory_id}", status_code=204)
async def delete_memory(memory_id: str, request: Request, user: User = Depends(require_chatbot_access)):
    store = request.app.state.memory_store
    namespace = namespace_for(str(user.id))
    item = await store.aget(namespace, memory_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Memory not found")
    await store.adelete(namespace, memory_id)
    return None


@router.delete("/memories", status_code=204)
async def clear_memories(request: Request, user: User = Depends(require_chatbot_access)):
    store = request.app.state.memory_store
    namespace = namespace_for(str(user.id))
    items = await store.asearch(namespace, limit=1000)
    for item in items:
        await store.adelete(namespace, item.key)
    return None
