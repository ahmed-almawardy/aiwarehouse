from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_env: str = "development"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    frontend_origins: str = "http://localhost:8080,http://127.0.0.1:8080"
    # Legacy Pollinations environment values are accepted for compatibility only;
    # no active image-generation factory route uses the Pollinations adapter.
    dev_auth_bypass: bool = False
    dev_user_email: str = "developer@aiwarehouse.cod"
    jwt_secret: str = "change-me-before-production"
    admin_session_secret: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_hours: int = 168  # account-wide JWT lifetime: exactly seven days
    session_encryption_key: str = ""
    cookie_secure: bool = False
    cookie_samesite: str = "lax"
    preferred_language: str = "ar"
    product_currency: str = "EGP"
    report_timezone: str = "Africa/Cairo"
    report_artifact_ttl_days: int = Field(default=7, ge=1, le=90)
    # Voice/video call rooms (WebRTC). JSON list of RTCIceServer objects, e.g.
    # [{"urls":["turn:turn.example.com:3478"],"username":"u","credential":"p"}].
    # Empty = public STUN only; add a TURN server for users behind strict NAT/firewalls.
    call_ice_servers: str = ""

    database_url: str = "postgresql+asyncpg://aiw:aiw_password@localhost:5432/ai_warehouse"
    langgraph_database_url: str = "postgresql://aiw:aiw_password@localhost:5432/ai_warehouse"
    # Connection pool per API worker (total = workers × (size + overflow); keep below PostgreSQL max_connections).
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_timeout: float = 30.0

    # Background jobs (Celery + Redis). "celery": queue on Redis, run by the worker container.
    # "inline": run in the API process right after the request (tests, or a machine without Redis).
    background_jobs_mode: str = "celery"
    celery_broker_url: str = "redis://localhost:6379/0"
    background_job_max_retries: int = 5
    background_job_history_days: int = 90   # older history rows are pruned daily by the worker's scheduler

    # Model providers are selected independently for every capability.
    # Dev voice commands are additionally restricted by app_env/provider/model.
    chat_provider: str = "groq"
    chat_model: str = "openai/gpt-oss-120b"
    chat_api_key: str = ""
    chat_base_url: str = "https://api.groq.com/openai/v1"
    # Shared Groq credential for chat, vision, and speech unless capability-specific
    # credentials are supplied. Keep this separate from CHAT_API_KEY for clarity.
    groq_api_key: str = ""
    groq_asr_model: str = "whisper-large-v3-turbo"
    # Voice dictation is transcribed server-side; browser Web Speech network services are not used.
    cloudflare_asr_model: str = "@cf/openai/whisper-large-v3-turbo"
    openai_asr_model: str = "gpt-transcribe"
    voice_audio_max_mb: int = Field(default=15, ge=1, le=25)

    vision_provider: str = "groq"
    vision_model: str = "qwen/qwen3.8-27b"
    # Vision models return observations as text. A separate JSON-Mode-capable
    # text model converts those observations into schema-constrained objects.
    cloudflare_structured_output_model: str = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    vision_api_key: str = ""
    vision_base_url: str = ""

    # Product-image generation providers. SenseNova edits the supplied product
    # photo; Zhipu CogView-3-Flash is text-to-image only and is adapted to generate
    # background plates that are composited with a conservatively extracted source.
    image_generation_provider: str = ""
    image_generation_model: str = ""
    image_generation_api_key: str = ""
    image_generation_base_url: str = ""
    image_generation_fallback_provider: str = ""

    # configurations. The active product image-generation path does not use them.
    # Product image retrieval is local: DINOv2 + Qdrant + DISK/LightGlue.
    cloudflare_account_id: str = ""
    cloudflare_api_token: str = ""
    cloudflare_workers_ai_base_url: str = ""

    image_search_backend: str = "local_dino_disk_lightglue"
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str | None = None
    qdrant_collection: str = "product_images_dinov2_b14_v1"
    dino_model_id: str = "facebook/dinov2-base"
    dino_embedding_version: str = "dinov2-base-cls-v1"
    image_embedding_dim: int = 768
    image_search_device: str = "auto"
    image_search_prefetch_limit: int = 100
    # Final DINOv2 + DISK/LightGlue combined score required for an image result.
    # 0.88 means 88%; this is a ranking threshold, not a calibrated probability.
    image_match_threshold: float = Field(default=0.88, ge=0.0, le=1.0)
    image_index_batch_size: int = 16
    disk_max_keypoints: int = 1024
    lightglue_max_candidates: int = 20
    lightglue_min_inliers: int = 10
    lightglue_min_inlier_ratio: float = 0.20
    lightglue_depth_confidence: float = 0.95
    lightglue_width_confidence: float = 0.99
    precompute_disk_features: bool = False
    model_cache_dir: Path = Path("model_cache")
    image_feature_cache_dir: Path = Path("features/disk")

    data_dir: Path = Path("./data")
    max_upload_mb: int = 15
    # One product/variant video; nginx accepts request bodies up to 110 MB, so a video is sent in its own request.
    max_video_mb: int = Field(default=100, ge=1, le=100)
    internal_chat_attachment_max_mb: int = Field(default=100, ge=1, le=100)
    max_candidates: int = 5
    min_retrieval_score: float = 0.15

    # Natural-language SQL assistant. It uses the same configured chat model
    # as the rest of LangGraph (Groq by default, or OpenAI when explicitly configured).
    # The SQL URI must use a synchronous SQLAlchemy driver (psycopg for PostgreSQL).
    sql_agent_database_url: str = ""
    sql_agent_allowed_tables: str = "products,product_props,product_barcodes,product_images,merchants,product_merchant_stocks,stock_movements"
    sql_agent_excluded_tables: str = "users,conversations,chat_messages,user_memory_settings"
    sql_agent_max_rows: int = 100
    sql_agent_statement_timeout_ms: int = 10000
    sql_agent_max_iterations: int = 8

    @property
    def origins(self) -> list[str]:
        return [item.strip() for item in self.frontend_origins.split(",") if item.strip()]

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "private_uploads"

    @property
    def barcodes_dir(self) -> Path:
        return self.data_dir / "barcodes"

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports"

    @property
    def resolved_model_cache_dir(self) -> Path:
        return self.model_cache_dir if self.model_cache_dir.is_absolute() else self.data_dir / self.model_cache_dir

    @property
    def resolved_image_feature_cache_dir(self) -> Path:
        return self.image_feature_cache_dir if self.image_feature_cache_dir.is_absolute() else self.data_dir / self.image_feature_cache_dir

    @property
    def workers_ai_base_url(self) -> str:
        if self.cloudflare_workers_ai_base_url:
            return self.cloudflare_workers_ai_base_url.rstrip("/")
        if not self.cloudflare_account_id:
            raise RuntimeError("CLOUDFLARE_ACCOUNT_ID is required for Cloudflare Workers AI")
        return (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{self.cloudflare_account_id}/ai/v1"
        )

    @property
    def workers_ai_run_url(self) -> str:
        return self.workers_ai_base_url.removesuffix("/ai/v1") + "/ai/run"



@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
