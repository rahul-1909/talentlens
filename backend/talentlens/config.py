"""Central, typed configuration. Every value can be set by environment variable (TL_*).

Secrets are never read from the UI or from request bodies: only from the environment
or a secret manager that injects environment variables.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ScoringWeights(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TL_WEIGHT_")

    skills: float = 0.45
    semantic: float = 0.15
    experience: float = 0.15
    rubric: float = 0.25


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TL_", env_file=".env", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    log_level: str = "INFO"

    # File security gate
    max_file_bytes: int = 5 * 1024 * 1024
    max_zip_files: int = 1000
    max_zip_uncompressed_bytes: int = 200 * 1024 * 1024
    max_zip_ratio: float = 100.0  # uncompressed/compressed, zip-bomb guard
    max_text_chars: int = 60_000

    # Redaction
    redact_education_institutions: bool = True

    # LLM gateway
    llm_provider: Literal["none", "anthropic", "openai", "fake"] = "none"
    llm_model: str = "claude-opus-5-5"
    llm_fallback_model: str | None = None
    llm_timeout_s: float = 60.0
    llm_max_retries: int = 3
    llm_max_concurrency: int = 8
    llm_budget_usd: float = 25.0
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    openai_api_key: SecretStr | None = Field(default=None, validation_alias="OPENAI_API_KEY")

    # Scoring
    weights: ScoringWeights = Field(default_factory=ScoringWeights)
    shortlist_threshold: float = 60.0
    low_confidence_threshold: float = 0.5

    # Platform: database, auth, storage, workers
    database_url: str = "sqlite:///./talentlens-dev.db"
    jwt_secret: SecretStr = SecretStr("dev-only-insecure-secret-change-me-0000")
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    max_upload_bytes: int = 50 * 1024 * 1024
    storage_backend: Literal["local", "s3", "db"] = "local"
    storage_dir: str = "./.storage"
    s3_endpoint_url: str | None = None
    s3_bucket: str = "talentlens-resumes"
    broker_url: str = "redis://localhost:6379/0"
    tasks_eager: bool = False  # run tasks in-process (tests / single-box dev)
    default_retention_days: int = 180

    # Observability
    metrics_token: SecretStr | None = None  # bearer token Prometheus must send to /metrics
    worker_metrics_port: int | None = None  # Celery workers serve /metrics here when set
    otel_endpoint: str | None = None  # OTLP/HTTP collector, e.g. http://jaeger:4318
    otel_service_name: str = "talentlens-api"
    redis_url: str | None = None  # shared rate limits across API replicas
    # Client IP for per-IP limits when the API is reachable from the internet (e.g. Render):
    # trust the web app's X-TL-Client-IP only with this shared secret, otherwise take the
    # address our own proxies appended to X-Forwarded-For, counted from the right.
    proxy_secret: SecretStr | None = None
    trusted_proxy_hops: int = 0

    @model_validator(mode="after")
    def _prod_safety(self) -> Settings:
        if self.env == "prod":
            secret = self.jwt_secret.get_secret_value()
            if len(secret) < 32 or secret.startswith("dev-only"):
                raise ValueError("TL_JWT_SECRET must be set to a random value of 32+ chars in prod")
            if self.database_url.startswith("sqlite"):
                raise ValueError("SQLite is for development only; set TL_DATABASE_URL")
            if self.tasks_eager:
                raise ValueError("TL_TASKS_EAGER must be false in prod")
            if self.metrics_token is None:
                raise ValueError("Set TL_METRICS_TOKEN in prod: /metrics must not be public")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
