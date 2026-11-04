"""Dependency providers for the app's external services.

Each provider builds its object once and shares it. Routes receive them with
Depends(), so tests can swap any of them for a fake with
app.dependency_overrides, with no network and no real services.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from functools import lru_cache

from qdrant_client import QdrantClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import session_scope
from app.llm.base import LLMClient
from app.llm.groq import GroqClient, UnconfiguredLLM
from app.storage.base import FileStorage
from app.storage.local import LocalFileStorage
from app.vectorstore.base import VectorStore
from app.vectorstore.embeddings import Embedder, FastEmbedEmbedder, HashEmbedder
from app.vectorstore.qdrant_store import QdrantVectorStore


@lru_cache
def get_storage() -> FileStorage:
    if settings.storage_backend == "s3":
        from app.storage.s3 import S3FileStorage

        if not settings.s3_bucket:
            raise RuntimeError("S3_BUCKET must be set when STORAGE_BACKEND=s3.")

        return S3FileStorage(settings.s3_bucket, settings.s3_region)

    return LocalFileStorage(settings.storage_local_dir)


@lru_cache
def get_embedder() -> Embedder:
    if settings.embedding_backend == "hash":
        return HashEmbedder(settings.embedding_dimension)

    return FastEmbedEmbedder(
        settings.embedding_model,
        settings.embedding_dimension,
    )


@lru_cache
def get_vector_store() -> VectorStore:
    if settings.qdrant_url == ":memory:":
        client = QdrantClient(":memory:")
    else:
        client = QdrantClient(
            url=settings.qdrant_url,
            api_key=settings.qdrant_api_key,
        )

    return QdrantVectorStore(client, settings.qdrant_collection)


@lru_cache
def get_llm() -> LLMClient:
    if not settings.groq_api_key:
        return UnconfiguredLLM()

    return GroqClient(
        api_key=settings.groq_api_key,
        model=settings.groq_model,
        base_url=settings.groq_base_url,
        timeout_seconds=settings.llm_timeout_seconds,
        max_tokens=settings.llm_max_tokens,
        reasoning_effort=(settings.groq_reasoning_effort or "").strip() or None,
    )


def get_session_scope() -> Callable[[], AbstractContextManager[Session]]:
    """Give background jobs a way to open their own database session."""

    return session_scope
