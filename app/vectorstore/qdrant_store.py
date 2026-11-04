import logging
import uuid
from collections.abc import Sequence

from qdrant_client import QdrantClient
from qdrant_client.http import models

from app.vectorstore.base import ChunkRecord, SearchHit


logger = logging.getLogger(__name__)

# Point ids must be unique and stable. Building them from the document id
# and chunk index means re-indexing a document overwrites its old points
# instead of creating duplicates.
_ID_NAMESPACE = uuid.UUID("5d0e6f54-3c0e-4f7f-9a52-9d3b7c4b1a10")


def _point_id(document_id: int, chunk_index: int) -> str:
    return str(uuid.uuid5(_ID_NAMESPACE, f"{document_id}:{chunk_index}"))


class QdrantVectorStore:
    def __init__(self, client: QdrantClient, collection: str) -> None:
        self._client = client
        self._collection = collection

    def ensure_collection(self, dimension: int) -> None:
        """Create the collection and its filter indexes if they are missing."""

        if self._client.collection_exists(self._collection):
            existing = self._client.get_collection(self._collection)
            vectors = existing.config.params.vectors
            existing_size = getattr(vectors, "size", None)

            if existing_size is not None and existing_size != dimension:
                raise RuntimeError(
                    f"Collection '{self._collection}' stores {existing_size}-dim "
                    f"vectors but the embedder produces {dimension}. "
                    "Use a new collection name or re-index your documents."
                )

            return

        self._client.create_collection(
            collection_name=self._collection,
            vectors_config=models.VectorParams(
                size=dimension,
                distance=models.Distance.COSINE,
            ),
        )

        # Indexes on the fields we filter by keep role filtering fast.
        self._client.create_payload_index(
            collection_name=self._collection,
            field_name="category",
            field_schema=models.PayloadSchemaType.KEYWORD,
        )
        self._client.create_payload_index(
            collection_name=self._collection,
            field_name="document_id",
            field_schema=models.PayloadSchemaType.INTEGER,
        )

    def upsert_chunks(
        self,
        records: Sequence[ChunkRecord],
        vectors: Sequence[Sequence[float]],
    ) -> None:
        if len(records) != len(vectors):
            raise ValueError("records and vectors must have the same length.")

        if not records:
            return

        points = [
            models.PointStruct(
                id=_point_id(record.document_id, record.chunk_index),
                vector=list(vector),
                payload={
                    "document_id": record.document_id,
                    "category": record.category,
                    "title": record.title,
                    "filename": record.filename,
                    "chunk_index": record.chunk_index,
                    "page": record.page,
                    "text": record.text,
                },
            )
            for record, vector in zip(records, vectors, strict=True)
        ]

        self._client.upsert(
            collection_name=self._collection,
            points=points,
            wait=True,
        )

    def delete_document(self, document_id: int) -> None:
        if not self._client.collection_exists(self._collection):
            return

        self._client.delete(
            collection_name=self._collection,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="document_id",
                            match=models.MatchValue(value=document_id),
                        )
                    ]
                )
            ),
            wait=True,
        )

    def search(
        self,
        vector: Sequence[float],
        *,
        categories: Sequence[str],
        limit: int,
        min_score: float,
    ) -> list[SearchHit]:
        """Find the closest chunks, but only inside the allowed categories.

        The category filter runs inside Qdrant, before ranking. A chunk the
        caller may not see is never scored and never leaves the database.
        An empty category list means "no access", so we return nothing
        instead of running an unfiltered search.
        """

        if not categories:
            return []

        if not self._client.collection_exists(self._collection):
            return []

        response = self._client.query_points(
            collection_name=self._collection,
            query=list(vector),
            query_filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="category",
                        match=models.MatchAny(any=list(categories)),
                    )
                ]
            ),
            limit=limit,
            score_threshold=min_score,
            with_payload=True,
        )

        hits: list[SearchHit] = []

        for point in response.points:
            payload = point.payload or {}
            hits.append(
                SearchHit(
                    document_id=int(payload["document_id"]),
                    category=str(payload["category"]),
                    title=str(payload["title"]),
                    filename=str(payload["filename"]),
                    chunk_index=int(payload["chunk_index"]),
                    page=payload.get("page"),
                    text=str(payload["text"]),
                    score=float(point.score),
                )
            )

        return hits

    def drop_collection(self) -> None:
        """Delete the whole collection. Used to clean up evaluation runs."""

        if self._client.collection_exists(self._collection):
            self._client.delete_collection(self._collection)

    def ping(self) -> None:
        self._client.get_collections()
