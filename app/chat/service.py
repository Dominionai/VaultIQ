import hashlib
import logging
import re
from dataclasses import asdict, dataclass, replace

from redis import Redis
from sqlalchemy.orm import Session

from app.audit.service import record_event
from app.chat.citations import cited_numbers, normalize_citations
from app.core.cache import cache_get_json, cache_set_json, get_corpus_version
from app.core.config import settings
from app.core.permissions import allowed_categories
from app.db.models import User
from app.llm.base import LLMClient
from app.llm.prompts import NO_ANSWER_MESSAGE, build_messages
from app.retrieval.service import retrieve_chunks
from app.vectorstore.base import SearchHit, VectorStore
from app.vectorstore.embeddings import Embedder


logger = logging.getLogger(__name__)

_SNIPPET_LENGTH = 300


@dataclass(frozen=True)
class ChatSource:
    document_id: int
    title: str
    category: str
    page: int | None
    score: float
    snippet: str
    # False when the answer never cites this excerpt. The model still saw it,
    # so it stays in the list (and in the audit log) and [n] keeps pointing at
    # sources[n-1]. The default keeps answers cached before this field loading.
    cited: bool = True


@dataclass(frozen=True)
class ChatResult:
    answer: str
    sources: list[ChatSource]
    cached: bool


def _to_source(hit: SearchHit) -> ChatSource:
    snippet = hit.text.strip()

    if len(snippet) > _SNIPPET_LENGTH:
        snippet = snippet[:_SNIPPET_LENGTH].rstrip() + "..."

    return ChatSource(
        document_id=hit.document_id,
        title=hit.title,
        category=hit.category,
        page=hit.page,
        score=round(hit.score, 4),
        snippet=snippet,
    )


def build_cache_key(
    *,
    corpus_version: str,
    categories: list[str],
    question: str,
) -> str:
    """Build the Redis key for a cached answer.

    The key contains the set of categories the asker may read. That is what
    keeps the cache safe: an answer produced from finance documents is stored
    under a key only finance-level readers can compute, so an employee asking
    the same question can never be served it. The corpus version makes every
    entry stale the moment any document is added, re-indexed or deleted.
    """

    normalized = re.sub(r"\s+", " ", question.strip().lower())
    raw = f"{corpus_version}|{','.join(sorted(categories))}|{normalized}"

    return "chat:answer:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def answer_question(
    db: Session,
    redis_client: Redis | None,
    *,
    user: User,
    question: str,
    history: list[dict[str, str]],
    embedder: Embedder,
    vector_store: VectorStore,
    llm: LLMClient,
    top_k: int | None = None,
    min_score: float | None = None,
) -> ChatResult:
    """Answer a question using only documents the user's role may read.

    Pass redis_client=None to turn the answer cache off (the evaluation does
    this so every question exercises real retrieval). top_k and min_score
    default to the configured values and can be overridden for tuning.
    """

    categories = [category.value for category in allowed_categories(user.role)]

    # Follow-up questions depend on earlier turns, so only stand-alone
    # questions are cached.
    cache_key = None

    if redis_client is not None and not history:
        cache_key = build_cache_key(
            corpus_version=get_corpus_version(redis_client),
            categories=categories,
            question=question,
        )
        cached = cache_get_json(redis_client, cache_key)

        if cached is not None:
            result = ChatResult(
                answer=cached["answer"],
                sources=[ChatSource(**item) for item in cached["sources"]],
                cached=True,
            )
            _audit(db, user, question, result, categories)
            return result

    hits = retrieve_chunks(
        db,
        role=user.role,
        question=question,
        embedder=embedder,
        vector_store=vector_store,
        top_k=settings.retrieval_top_k if top_k is None else top_k,
        min_score=settings.retrieval_min_score if min_score is None else min_score,
    )

    if not hits:
        # Nothing relevant that this user may see. We do not call the model:
        # it cannot invent an answer from context it was never given.
        result = ChatResult(answer=NO_ANSWER_MESSAGE, sources=[], cached=False)
        _audit(db, user, question, result, categories)
        return result

    answer = normalize_citations(llm.generate(build_messages(question, hits, history)))

    cited = cited_numbers(answer)

    result = ChatResult(
        answer=answer,
        sources=[replace(_to_source(hit), cited=(i + 1) in cited) for i, hit in enumerate(hits)],
        cached=False,
    )

    if cache_key is not None:
        cache_set_json(
            redis_client,
            cache_key,
            {
                "answer": result.answer,
                "sources": [asdict(source) for source in result.sources],
            },
            settings.answer_cache_ttl_seconds,
        )

    _audit(db, user, question, result, categories)
    return result


def _audit(
    db: Session,
    user: User,
    question: str,
    result: ChatResult,
    categories: list[str],
) -> None:
    """Record who asked what and which documents were used."""

    record_event(
        db,
        user_id=user.id,
        action="chat.query",
        resource_type="chat",
        details={
            "question": question[:500],
            "answered": bool(result.sources),
            "cached": result.cached,
            "document_ids": sorted({source.document_id for source in result.sources}),
            "categories_searched": sorted(categories),
        },
    )
