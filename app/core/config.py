from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Runtime
    environment: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    # Database
    database_url: str

    # Authentication
    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30

    # Redis: rate limiting, token revocation and the answer cache
    redis_url: str = "redis://localhost:6379/0"

    # Qdrant: the vector store. Use ":memory:" for throwaway local runs.
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str | None = None
    qdrant_collection: str = "vaultiq_chunks"

    # File storage. "local" writes to disk, "s3" is ready for AWS.
    storage_backend: Literal["local", "s3"] = "local"
    storage_local_dir: str = "storage"
    s3_bucket: str | None = None
    s3_region: str | None = None
    max_upload_bytes: int = 10 * 1024 * 1024

    # Embeddings. "fastembed" runs a small model locally for free.
    # "hash" is a lightweight deterministic embedder meant for tests.
    embedding_backend: Literal["fastembed", "hash"] = "fastembed"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dimension: int = 384

    # Chunking
    chunk_size: int = 1000
    chunk_overlap: int = 150

    # Retrieval
    retrieval_top_k: int = 5
    retrieval_min_score: float = 0.25

    # LLM (Groq exposes an OpenAI-compatible API)
    groq_api_key: str | None = None
    # llama-3.3-70b-versatile was shut down by Groq on 2026-08-16.
    groq_model: str = "openai/gpt-oss-120b"
    # Only for reasoning models (low / medium / high). Leave blank for other models.
    groq_reasoning_effort: str | None = "low"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    llm_timeout_seconds: float = 30.0
    # Generous because reasoning models spend part of this on thinking.
    llm_max_tokens: int = 2000

    # Abuse protection and caching
    rate_limit_login_per_minute: int = 10
    rate_limit_chat_per_minute: int = 20
    answer_cache_ttl_seconds: int = 300

    # Comma-separated list of allowed browser origins
    cors_origins: str = "http://localhost:3000"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


settings = Settings()
