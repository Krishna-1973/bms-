from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment configuration. Secrets (database password, S3 keys) come from the environment or .env only."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    log_json: bool = True

    database_url: str = "postgresql+psycopg://bvd:bvd@localhost:5432/bvd"

    # document and report storage: "s3" (MinIO or any S3-compatible service) or "local" (a directory)
    storage_backend: Literal["local", "s3"] = "local"
    storage_dir: Path = Path("storage")
    s3_endpoint_url: str | None = None
    s3_bucket: str = "bvd-documents"
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    s3_region: str = "us-east-1"

    # background jobs; eager runs tasks in-process (development, tests)
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"
    celery_eager: bool = True

    cors_origins: str = "http://localhost:8080,http://127.0.0.1:8080,http://localhost:8000,http://127.0.0.1:8000"
    max_upload_mb: int = Field(40, ge=1, le=500)
    # Host header allow-list (comma-separated). Empty = localhost / 127.0.0.1 / [::1] only.
    trusted_hosts: str = "localhost,127.0.0.1,[::1]"

    # shared key other applications send in X-API-Key (see core/auth.py); unset = no key required
    api_key: str | None = Field(default=None, min_length=16)
    # requests from this machine (loopback) do not need the key
    api_key_local_exempt: bool = True

    # the demonstration building (Citadines sample) can only be loaded when this is on
    enable_demo: bool = True

    # PDF reports: "auto" uses headless Chromium (Playwright) when installed, else WeasyPrint; "off" renders HTML only
    pdf_engine: Literal["auto", "chromium", "weasyprint", "off"] = "auto"
    pdf_timeout_s: float = Field(90, gt=0)

    # serve the static frontend from this directory at / (single-process local run); nginx serves it in Docker
    frontend_dir: Path | None = None

    # local AI (Ollama). Nothing is assumed installed: the server and models are probed at startup and on /ai/status.
    ai_enabled: bool = True
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3.5:27b"
    ollama_fallback_model: str = "qwen3.5:9b"
    ollama_embedding_model: str = "bge-m3"
    ollama_num_ctx: int = Field(8192, ge=1024, le=262144)
    ollama_timeout_s: float = Field(300, gt=0)
    # keep the chat model loaded between calls (Ollama's own default unloads it after 5 minutes)
    ollama_keep_alive: str = "30m"
    # keep the embedding model off the GPU between uses so it never takes memory the chat model needs: on a small GPU
    # (4-8 GB) the two do not fit together and Ollama then runs part of the chat model on the CPU, several times slower.
    # Search queries embed on the CPU; document indexing uses the GPU and unloads the embedding model right after.
    ollama_embed_on_cpu: bool = True
    # most tokens one answer may generate: bounds the time of a runaway answer (a 4B model on a laptop GPU writes
    # about 8 tokens a second); a longer answer is cut, rejected as incomplete JSON and retried shorter
    ollama_num_predict: int = Field(2048, ge=128, le=32768)

    # Optional cloud chat model (Groq, OpenAI-compatible). AI_PROVIDER=groq with GROQ_API_KEY sends every AI step (manual
    # reading, findings, narrative, chat) to Groq; the document text in those prompts leaves this computer. The local
    # Ollama model stays the automatic fallback, and embeddings (search) stay local. Unset: everything stays local.
    ai_provider: Literal["ollama", "groq"] = "ollama"
    groq_api_key: str | None = None
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "qwen/qwen3.8-27b"
    groq_timeout_s: float = Field(120, gt=0)
    # how long to wait in total for Groq rate limits (HTTP 429 retry-after) before using the local model instead
    groq_max_wait_s: float = Field(120, ge=0)
    ai_max_retries: int = Field(2, ge=0, le=5)
    ai_temperature: float = Field(0.1, ge=0, le=2)
    # requirements (strategies / clauses) enriched per analysis run, most important first
    ai_max_targets: int = Field(default=30, ge=1, le=400)
    retrieval_top_k: int = Field(8, ge=1, le=50)

    # OCR for scanned PDF pages (Tesseract binary; TESSERACT_CMD when it is not on PATH)
    ocr_enabled: bool = True
    tesseract_cmd: str | None = None
    ocr_language: str = "eng"
    ocr_max_pages: int = Field(80, ge=1, le=500)

    @model_validator(mode="after")
    def _check_secrets(self) -> Settings:
        if self.storage_backend == "s3" and not (self.s3_access_key and self.s3_secret_key):
            raise ValueError("STORAGE_BACKEND=s3 needs S3_ACCESS_KEY and S3_SECRET_KEY from the environment")
        if self.app_env == "production" and "*" in self.cors_list:
            raise ValueError("CORS_ORIGINS must list explicit origins in production")
        return self

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def trusted_host_list(self) -> list[str]:
        hosts = [h.strip() for h in self.trusted_hosts.split(",") if h.strip()]
        return hosts or ["localhost", "127.0.0.1", "[::1]"]

    @property
    def cloud_chat(self) -> bool:
        """Groq is the chat model (configured and AI on)."""
        return self.ai_enabled and self.ai_provider == "groq" and bool((self.groq_api_key or "").strip())

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
