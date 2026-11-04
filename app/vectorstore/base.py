from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ChunkRecord:
    """A chunk plus the metadata stored beside its vector."""

    document_id: int
    category: str
    title: str
    filename: str
    chunk_index: int
    page: int | None
    text: str


@dataclass(frozen=True)
class SearchHit:
    """A chunk returned by a similarity search."""

    document_id: int
    category: str
    title: str
    filename: str
    chunk_index: int
    page: int | None
    text: str
    score: float


class VectorStore(Protocol):
    def ensure_collection(self, dimension: int) -> None: ...

    def upsert_chunks(
        self,
        records: Sequence[ChunkRecord],
        vectors: Sequence[Sequence[float]],
    ) -> None: ...

    def delete_document(self, document_id: int) -> None: ...

    def search(
        self,
        vector: Sequence[float],
        *,
        categories: Sequence[str],
        limit: int,
        min_score: float,
    ) -> list[SearchHit]: ...

    def ping(self) -> None: ...
