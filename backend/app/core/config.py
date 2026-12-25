"""Application configuration.

All configuration comes from environment variables (optionally a .env file in
development). Critical settings are validated at startup; in production the
application refuses to start with insecure or missing values.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["development", "test", "production"]

_INSECURE_SECRETS = {"", "changeme", "change-me", "secret", "dev", "placeholder"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    # --- runtime ---------------------------------------------------------
    environment: Environment = "development"
    app_name: str = "ReguLens"
    log_level: str = "INFO"
    log_json: bool = True
    public_base_url: str = "http://localhost:3000"

    # --- secrets ---------------------------------------------------------
    secret_key: SecretStr = Field(..., description="HMAC key for CSRF tokens and signing")

    # --- database --------------------------------------------------------
    database_url: SecretStr = Field(..., description="postgresql+psycopg://user:pass@host:port/db")
    db_pool_size: int = 10
    db_max_overflow: int = 10
    age_graph_name: str = "regulens"
    graph_enabled: bool = True

    # --- vector store ----------------------------------------------------
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: SecretStr | None = None
    qdrant_collection: str = "regulens_chunks"

    # --- retrieval / models ---------------------------------------------
    embedding_backend: Literal["local", "http", "hash"] = "local"
    embedding_model: str = "BAAI/bge-m3"
    embedding_dim: int = 1024
    embedding_http_url: str | None = None
    embedding_http_api_key: SecretStr | None = None
    reranker_backend: Literal["local", "http", "none"] = "local"
    reranker_model: str = "BAAI/bge-reranker-base"
    reranker_http_url: str | None = None
    retrieval_bm25_k: int = 40
    retrieval_dense_k: int = 40
    retrieval_rerank_k: int = 16
    retrieval_final_k: int = 8
    retrieval_rrf_k: int = 60

    # --- LLM providers ---------------------------------------------------
    llm_provider: Literal["openai_compatible", "gemini", "ollama", "none"] = "ollama"
    llm_model: str = "qwen2.5:7b-instruct"
    llm_base_url: str | None = "http://localhost:11434"
    llm_api_key: SecretStr | None = None
    llm_timeout_seconds: float = 120.0
    llm_max_output_tokens: int = 1800
    llm_temperature: float = 0.1
    agent_token_budget: int = 24000
    agent_recursion_limit: int = 16
    agent_timeout_seconds: float = 240.0

    # --- auth / sessions -------------------------------------------------
    session_cookie_name: str = "regulens_session"
    csrf_cookie_name: str = "regulens_csrf"
    session_idle_minutes: int = 120
    session_absolute_hours: int = 24
    cookie_secure: bool = False
    cookie_domain: str | None = None
    password_reset_ttl_minutes: int = 30
    email_verification_ttl_hours: int = 24
    login_max_failures: int = 8
    login_lockout_minutes: int = 15
    # Off: new accounts can sign in straight away, no verification email is sent.
    require_email_verification: bool = False

    # --- HTTP security ---------------------------------------------------
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    trusted_hosts: list[str] = Field(default_factory=lambda: ["*"])
    max_request_bytes: int = 2 * 1024 * 1024
    max_upload_bytes: int = 25 * 1024 * 1024
    max_pdf_pages: int = 1500
    rate_limit_per_minute: int = 300
    assistant_rate_limit_per_minute: int = 20

    # --- email -----------------------------------------------------------
    email_backend: Literal["smtp", "file", "console"] = "file"
    email_from: str = "ReguLens <no-reply@regulens.local>"
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = False
    email_file_dir: Path = Path("storage/outbox")

    # --- storage / ingestion --------------------------------------------
    storage_dir: Path = Path("storage")
    ingestion_allowed_hosts: list[str] = Field(
        default_factory=lambda: [
            "rbi.org.in",
            "www.rbi.org.in",
            "rbidocs.rbi.org.in",
            "m.rbi.org.in",
            "sebi.gov.in",
            "www.sebi.gov.in",
            "irdai.gov.in",
            "www.irdai.gov.in",
        ]
    )
    ingestion_user_agent: str = "ReguLensBot/0.1 (+regulatory research; respects robots.txt)"
    ingestion_min_delay_seconds: float = 3.0
    ingestion_max_download_bytes: int = 40 * 1024 * 1024
    ingestion_timeout_seconds: float = 45.0
    ocr_enabled: bool = True
    worker_poll_seconds: float = 2.0
    # Automatic sync: the worker checks these regulators' official feeds every N hours and indexes
    # new documents into the shared corpus. 0 disables. RBI is off by default: its PDF host answers
    # automated clients with a bot challenge, which ReguLens does not bypass.
    auto_sync_hours: float = 6.0
    auto_sync_authorities: list[str] = Field(default_factory=lambda: ["SEBI"])
    auto_sync_limit: int = 30
    # RBI alerts: list new RBI circulars (with official PDF links) in the chat for manual download.
    rbi_alerts: bool = True
    # Watch folder: PDFs saved under <folder>/RBI, /SEBI or /IRDAI are indexed automatically. Unset = off.
    watch_folder: Path | None = None
    worker_stale_lock_minutes: int = 30

    @field_validator("cors_origins", "trusted_hosts", "ingestion_allowed_hosts", mode="before")
    @classmethod
    def _split_csv(cls, v: object) -> object:
        if isinstance(v, str):
            if v.strip().startswith("["):
                import json

                return json.loads(v)
            return [p.strip() for p in v.split(",") if p.strip()]
        return v

    @model_validator(mode="after")
    def _validate_security(self) -> Settings:
        key = self.secret_key.get_secret_value()
        if self.environment == "production":
            problems: list[str] = []
            if key.lower() in _INSECURE_SECRETS or len(key) < 32:
                problems.append("SECRET_KEY must be a random value of at least 32 characters")
            if not self.cookie_secure:
                problems.append("COOKIE_SECURE must be true in production")
            if any(o == "*" for o in self.cors_origins):
                problems.append("CORS_ORIGINS must not contain '*' in production")
            if any(not o.startswith("https://") for o in self.cors_origins):
                problems.append("CORS_ORIGINS must use https:// in production")
            if self.embedding_backend == "hash":
                problems.append("EMBEDDING_BACKEND=hash is a test-only backend")
            if self.email_backend != "smtp":
                problems.append("EMAIL_BACKEND must be smtp in production")
            if "regulens_dev" in self.database_url.get_secret_value():
                problems.append("DATABASE_URL uses the development password")
            if problems:
                raise ValueError("Insecure production configuration: " + "; ".join(problems))
        elif len(key) < 16:
            raise ValueError("SECRET_KEY must be at least 16 characters")
        return self

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def sqlalchemy_url(self) -> str:
        return self.database_url.get_secret_value()


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
