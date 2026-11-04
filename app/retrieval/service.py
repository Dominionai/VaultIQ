import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import (
    DocumentCategory,
    allowed_categories,
    can_access_document,
)
from app.db.models import Document
from app.vectorstore.base import SearchHit, VectorStore
from app.vectorstore.embeddings import Embedder


logger = logging.getLogger(__name__)

# Fetch a few extra hits so that removing unusable ones still leaves top_k.
_OVERFETCH = 3


def retrieve_chunks(
    db: Session,
    *,
    role: str,
    question: str,
    embedder: Embedder,
    vector_store: VectorStore,
    top_k: int,
    min_score: float,
) -> list[SearchHit]:
    """Find the document chunks that answer a question and the role may read.

    Access is enforced in two independent layers:

    1. Qdrant only searches the categories the role is allowed to see.
    2. Every hit is then checked again against Postgres, which is the source
       of truth. A hit survives only if its document is still active and its
       current category is readable by the role.

    Layer 2 means a stale vector (a deleted document whose cleanup failed, or
    a category that changed after indexing) can never reach the model.
    """

    categories = [category.value for category in allowed_categories(role)]

    if not categories:
        return []

    hits = vector_store.search(
        embedder.embed_query(question),
        categories=categories,
        limit=top_k + _OVERFETCH,
        min_score=min_score,
    )

    if not hits:
        return []

    rows = db.execute(
        select(Document.id, Document.category).where(
            Document.id.in_({hit.document_id for hit in hits}),
            Document.is_active.is_(True),
        )
    ).all()

    readable_ids: set[int] = set()

    for document_id, category in rows:
        try:
            readable = can_access_document(role, DocumentCategory(category))
        except ValueError:
            readable = False

        if readable:
            readable_ids.add(document_id)

    verified = [hit for hit in hits if hit.document_id in readable_ids]

    if len(verified) != len(hits):
        logger.warning(
            "Dropped %s retrieved chunks that failed the database access check",
            len(hits) - len(verified),
        )

    return verified[:top_k]
