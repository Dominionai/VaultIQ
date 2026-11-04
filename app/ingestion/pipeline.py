import logging
from collections.abc import Callable
from contextlib import AbstractContextManager

from redis import Redis
from sqlalchemy.orm import Session

from app.core.cache import bump_corpus_version
from app.core.config import settings
from app.db.models import Document, IngestionStatus
from app.ingestion.chunking import build_chunks
from app.ingestion.parsers import EmptyDocumentError, ParseError, parse_document
from app.storage.base import FileStorage
from app.vectorstore.base import ChunkRecord, VectorStore
from app.vectorstore.embeddings import Embedder


logger = logging.getLogger(__name__)

EMBED_BATCH_SIZE = 64

# A factory that yields a database session and closes it afterwards.
SessionScope = Callable[[], AbstractContextManager[Session]]


def _failure_message(exc: Exception) -> str:
    """Return an error message that is safe to show to users."""

    if isinstance(exc, (EmptyDocumentError, ParseError, ValueError)):
        return str(exc)[:500]

    # Anything else may contain internals (paths, hostnames), so log it
    # for developers and show users something generic.
    return "Unexpected error while processing the document."


def ingest_document(
    db: Session,
    document_id: int,
    *,
    storage: FileStorage,
    embedder: Embedder,
    vector_store: VectorStore,
) -> None:
    """Parse, chunk, embed and index one document.

    Safe to run again on the same document: old vectors are removed before
    new ones are written, so re-indexing never leaves duplicates behind.
    The outcome is saved on the document row, so the API can show progress.
    """

    document = db.get(Document, document_id)

    if document is None or not document.is_active:
        return

    document.ingestion_status = IngestionStatus.PROCESSING.value
    document.ingestion_error = None
    db.commit()

    try:
        data = storage.read(document.storage_key)
        sections = parse_document(document.original_filename, data)
        chunks = build_chunks(
            sections,
            chunk_size=settings.chunk_size,
            overlap=settings.chunk_overlap,
        )

        if not chunks:
            raise EmptyDocumentError("The document contains no usable text.")

        vectors: list[list[float]] = []

        for start in range(0, len(chunks), EMBED_BATCH_SIZE):
            batch = chunks[start : start + EMBED_BATCH_SIZE]
            vectors.extend(embedder.embed_documents([c.text for c in batch]))

        records = [
            ChunkRecord(
                document_id=document.id,
                category=document.category,
                title=document.title,
                filename=document.original_filename,
                chunk_index=chunk.index,
                page=chunk.page,
                text=chunk.text,
            )
            for chunk in chunks
        ]

        vector_store.ensure_collection(embedder.dimension)
        vector_store.delete_document(document.id)
        vector_store.upsert_chunks(records, vectors)

        document.ingestion_status = IngestionStatus.READY.value
        document.chunk_count = len(chunks)
        document.ingestion_error = None
        db.commit()

        logger.info("Ingested document %s into %s chunks", document.id, len(chunks))
    except Exception as exc:
        db.rollback()
        logger.exception("Ingestion failed for document %s", document_id)

        # Remove any half-written vectors so a failed document is not searchable.
        try:
            vector_store.delete_document(document_id)
        except Exception:
            logger.warning("Could not clean up vectors", exc_info=True)

        failed = db.get(Document, document_id)

        if failed is not None:
            failed.ingestion_status = IngestionStatus.FAILED.value
            failed.ingestion_error = _failure_message(exc)
            failed.chunk_count = 0
            db.commit()


def run_ingestion_job(
    document_id: int,
    session_scope: SessionScope,
    storage: FileStorage,
    embedder: Embedder,
    vector_store: VectorStore,
    redis_client: Redis,
) -> None:
    """Background task entry point.

    A background task runs after the response is sent, when the request's
    database session is already closed, so it opens its own session.
    """

    with session_scope() as db:
        ingest_document(
            db,
            document_id,
            storage=storage,
            embedder=embedder,
            vector_store=vector_store,
        )

    # New or changed content means every cached answer might be stale.
    bump_corpus_version(redis_client)
