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
    pollinations_base_url: str = "https://gen.pollinations.ai/v1"
    pollinations_api_key: str = ""
    dev_auth_bypass: bool = False
    dev_user_email: str = "developer@ai-warehouse.local"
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

    database_url: str = "postgresql+asyncpg://aiw:aiw_password@localhost:5432/ai_warehouse"
    langgraph_database_url: str = "postgresql://aiw:aiw_password@localhost:5432/ai_warehouse"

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
    image_generation_provider: str = "sensenova"
    image_generation_model: str = "sensenova-u1.5-lite"
    image_generation_api_key: str = ""
    image_generation_base_url: str = ""
    image_generation_fallback_provider: str = "zhipu_cogview"

    sensenova_api_key: str = ""
    sensenova_base_url: str = "https://token.sensenova.cn/v1"
    sensenova_image_model: str = "sensenova-u1.5-lite"
    sensenova_response_format: str = "b64_json"
    sensenova_watermark: bool = False
    # Prompt extension is disabled by default to reduce model rewriting of SKU details.
    sensenova_prompt_extend: bool = False
    sensenova_timeout_seconds: int = Field(default=240, ge=30, le=600)
    sensenova_max_input_dimension: int = Field(default=2048, ge=512, le=4096)
    sensenova_max_concurrency: int = Field(default=1, ge=1, le=8)

    zhipu_api_key: str = ""
    zhipu_base_url: str = "https://open.bigmodel.cn/api/paas/v4"
    zhipu_cogview_model: str = "cogview-3-flash"
    zhipu_cogview_size: str = "1024x1024"
    zhipu_timeout_seconds: int = Field(default=240, ge=30, le=600)
    zhipu_max_concurrency: int = Field(default=1, ge=1, le=8)
    zhipu_background_color_tolerance: int = Field(default=38, ge=10, le=90)

    civitai_api_token: str = ""
    civitai_orchestrator_base_url: str = "https://orchestration.civitai.com"
    # Public CatalogAI origin needed only for Juggernaut XL's URL-based img2img source.
    # Private uploads are exposed through short-lived HMAC-signed single-file URLs.
    civitai_source_image_base_url: str = ""
    civitai_source_url_ttl_seconds: int = Field(default=900, ge=120, le=1800)
    civitai_poll_interval_seconds: float = Field(default=5.0, gt=0, le=30)
    # Retry transient errors only for what-if cost previews (never resubmit generation jobs).
    civitai_preview_retry_attempts: int = Field(default=3, ge=1, le=5)
    civitai_preview_retry_base_seconds: float = Field(default=1.0, ge=0.1, le=15.0)
    civitai_preview_retry_max_seconds: float = Field(default=8.0, ge=0.5, le=30.0)
    civitai_task_timeout_seconds: int = Field(default=600, ge=60, le=1800)
    civitai_image_max_dimension: int = Field(default=1024, ge=512, le=2048)
    # Hard ceiling per image. Preview costs above this amount are refused before submit.
    civitai_max_blue_buzz_per_image: float = Field(default=50.0, gt=0, le=500)
    civitai_sdxl_model_urn: str = "urn:air:sdxl:checkpoint:civitai:101055@128078"
    civitai_sdxl_strength: float = Field(default=0.55, ge=0.05, le=0.95)
    civitai_sdxl_steps: int = Field(default=20, ge=10, le=60)
    civitai_sdxl_cfg_scale: float = Field(default=7.0, ge=1.0, le=15.0)
    civitai_negative_prompt: str = (
        "blurry, low quality, distorted logo, misspelled text, deformed packaging, "
        "extra product parts, missing product parts, duplicate product, watermark"
    )
    civitai_qwen_edit_version: str = "2511"
    civitai_qwen_steps: int = Field(default=20, ge=10, le=60)
    civitai_qwen_cfg_scale: float = Field(default=2.5, ge=1.0, le=6.0)

    # Legacy adapter settings retained so old installations/tests can read their
    # existing values. They are not selected by the active image-generation factory.
    modelscope_api_token: str = ""
    modelscope_api_base_url: str = "https://api-inference.modelscope.ai"
    modelscope_poll_interval_seconds: float = Field(default=5.0, gt=0, le=30)
    modelscope_task_timeout_seconds: int = Field(default=600, ge=60, le=1800)

    ai_horde_api_key: str = ""
    ai_horde_api_base_url: str = "https://aihorde.net/api/v2"
    ai_horde_client_agent: str = "CatalogAI:1.0:your-contact-email"
    ai_horde_image_model: str = "Juggernaut XL"
    ai_horde_poll_interval_seconds: float = Field(default=5.0, ge=1, le=30)
    ai_horde_request_timeout_seconds: int = Field(default=480, ge=60, le=900)
    ai_horde_submission_retries: int = Field(default=3, ge=0, le=5)
    ai_horde_submission_retry_seconds: float = Field(default=5.0, ge=1.0, le=60.0)
    ai_horde_submission_interval_seconds: float = Field(default=2.0, ge=0.0, le=30.0)
    ai_horde_denoising_strength: float = Field(default=0.50, ge=0.05, le=0.95)
    ai_horde_steps: int = Field(default=30, ge=10, le=60)
    ai_horde_cfg_scale: float = Field(default=7.0, ge=1.0, le=15.0)
    ai_horde_sampler: str = "k_euler_a"
    ai_horde_image_max_dimension: int = Field(default=1024, ge=512, le=2048)

    # Cloudflare credentials are retained only for optional chat/vision provider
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
