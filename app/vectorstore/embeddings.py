import hashlib
import math
import re
import threading
from typing import Protocol


class Embedder(Protocol):
    """Turns text into vectors so similar meanings end up close together."""

    dimension: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class FastEmbedEmbedder:
    """Run a small embedding model locally with ONNX. Free, no API key.

    The model downloads on first use and is cached afterwards, so loading is
    lazy: importing this module stays fast and tests never trigger it.
    """

    def __init__(self, model_name: str, dimension: int) -> None:
        self.dimension = dimension
        self._model_name = model_name
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from fastembed import TextEmbedding

                    self._model = TextEmbedding(model_name=self._model_name)

        return self._model

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._load().embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        # query_embed adds the instruction prefix BGE models expect for queries.
        return next(iter(self._load().query_embed(text))).tolist()


_TOKEN_PATTERN = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    "a an and are as at be by for from has have how i in is it of on or "
    "that the this to was what when which who will with you your".split()
)


class HashEmbedder:
    """A deterministic bag-of-words embedder for tests and offline demos.

    Each word is hashed to a position in the vector, so texts that share
    words get similar vectors. It has no understanding of meaning, which is
    exactly why it is fast, free and perfectly repeatable in tests.
    """

    def __init__(self, dimension: int = 256) -> None:
        self.dimension = dimension

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension

        for token in _TOKEN_PATTERN.findall(text.lower()):
            if token in _STOPWORDS:
                continue

            digest = hashlib.md5(token.encode("utf-8")).digest()
            position = int.from_bytes(digest[:4], "big") % self.dimension
            vector[position] += 1.0

        norm = math.sqrt(sum(value * value for value in vector))

        if norm == 0:
            vector[0] = 1.0
            return vector

        return [value / norm for value in vector]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)
