import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.store.postgres.aio import AsyncPostgresStore

from app.agents.product_graph import build_product_graph
from app.api import admin, auth, chat, memory, products, product_import, dev_assistant, internal_chat, withdrawals, receipts, batch_copies, accounting, stock_out_orders, store_imports
from app.core.config import settings
from app.db.session import engine
from app.models import *  # noqa: F403 - register ORM tables with SQLAlchemy metadata
from app.services.vector_search import ensure_collection
from app.services.internal_chat_events import shutdown_internal_chat_event_hub
from app.services.dashboard_realtime import shutdown_dashboard_event_hub
from app.core.origins import cors_options
from app.core.security import validate_session_encryption_key
from app.speedups import compiled_status as speedups_status


def _is_placeholder_secret(value: str) -> bool:
    normalized = value.strip().lower()
    return (
        len(normalized) < 32
        or normalized.startswith(("replace", "change-me", "your_", "your-"))
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.app_env == "production":
        if _is_placeholder_secret(settings.jwt_secret):
            raise RuntimeError("Set a random JWT_SECRET of at least 32 characters before production startup")
        if not settings.cookie_secure:
            raise RuntimeError("Set COOKIE_SECURE=true when APP_ENV=production")
        if not settings.session_encryption_key:
            raise RuntimeError("Set SESSION_ENCRYPTION_KEY to a dedicated Fernet key in production")
        if settings.session_encryption_key == settings.jwt_secret:
            raise RuntimeError("SESSION_ENCRYPTION_KEY must be different from JWT_SECRET")
        validate_session_encryption_key()
        if (
            _is_placeholder_secret(settings.admin_session_secret)
            or settings.admin_session_secret == settings.jwt_secret
        ):
            raise RuntimeError(
                "Set ADMIN_SESSION_SECRET to a random secret of at least 32 characters, different from JWT_SECRET"
            )
        if settings.dev_auth_bypass:
            raise RuntimeError("Set DEV_AUTH_BYPASS=false in production")
        if not settings.sql_agent_database_url.strip():
            raise RuntimeError(
                "Set SQL_AGENT_DATABASE_URL to a dedicated read-only catalog account in production"
            )
    for directory in [settings.data_dir, settings.media_dir, settings.uploads_dir, settings.barcodes_dir, settings.reports_dir]:
        Path(directory).mkdir(parents=True, exist_ok=True)

    # Schema migrations run once before the server starts (container command / scripts/dev.sh),
    # never here: every worker would race to apply them.
    last_qdrant_error = None
    for attempt in range(30):
        try:
            await asyncio.to_thread(ensure_collection)
            last_qdrant_error = None
            break
        except Exception as exc:
            last_qdrant_error = exc
            await asyncio.sleep(2)
    if last_qdrant_error is not None:
        raise RuntimeError("Qdrant did not become ready after 60 seconds") from last_qdrant_error

    async with AsyncExitStack() as stack:
        checkpointer = await stack.enter_async_context(
            AsyncPostgresSaver.from_conn_string(settings.langgraph_database_url)
        )
        store = await stack.enter_async_context(
            AsyncPostgresStore.from_conn_string(settings.langgraph_database_url)
        )
        await checkpointer.setup()
        await store.setup()
        app.state.checkpointer = checkpointer
        app.state.memory_store = store
        app.state.product_graph = build_product_graph(checkpointer, store)
        try:
            yield
        finally:
            await shutdown_internal_chat_event_hub()
            await shutdown_dashboard_event_hub()
            from app.services.product_import import close_media
            await close_media()
            try:  # jobs running in the API process (no Redis) get a moment to finish
                from app.services.background_jobs import drain
                await drain(timeout=20)
            except Exception:
                pass
            await engine.dispose()


app = FastAPI(
    title="AI Warehouse API",
    version="1.0.0",
    description="Product search by image/barcode with LangGraph, persistent chats and user memory.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    **cors_options(),  # strict FRONTEND_ORIGINS in production/staging (app/core/origins.py)
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
    expose_headers=["Content-Disposition"],  # file names of downloads (accounting Excel files)
)

app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(admin.realtime_router)
app.include_router(chat.router)
app.include_router(memory.router)
app.include_router(products.router)
app.include_router(product_import.router)
app.include_router(store_imports.router)
app.include_router(withdrawals.router)
app.include_router(stock_out_orders.router)
app.include_router(receipts.router)
app.include_router(accounting.router)
app.include_router(batch_copies.router)
app.include_router(dev_assistant.router)
app.include_router(internal_chat.router)

settings.media_dir.mkdir(parents=True, exist_ok=True)
app.mount("/media", StaticFiles(directory=settings.media_dir), name="media")


@app.get("/health", tags=["Health"])
async def health():
    return {
        "status": "ok",
        "service": "ai-warehouse-backend",
        "providers": {
            "chat": settings.chat_provider,
            "chat_model": settings.chat_model,
            "vision": settings.vision_provider,
            "vision_model": settings.vision_model,
            "vision_structured_output_model": settings.cloudflare_structured_output_model,
            "image_generation": settings.image_generation_provider,
            "image_generation_model": settings.image_generation_model,
            "image_generation_fallback": settings.image_generation_fallback_provider,
            "image_search": settings.image_search_backend,
        },
        # True = the Cython-compiled kernel is loaded; False = the pure-Python fallback runs.
        "speedups": speedups_status(),
    }
