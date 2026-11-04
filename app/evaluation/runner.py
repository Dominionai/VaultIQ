import logging
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from qdrant_client import QdrantClient
from sqlalchemy.orm import Session

from app.chat.service import answer_question
from app.core.config import settings
from app.core.permissions import allowed_categories
from app.core.roles import UserRole
from app.db.models import Document, User
from app.db.session import SessionLocal, engine
from app.evaluation import metrics
from app.evaluation.dataset import CorpusDocument, EvalCase
from app.evaluation.llm import ExtractiveLLM, RecordingLLM, judge_faithfulness
from app.ingestion.pipeline import ingest_document
from app.llm.base import LLMClient
from app.retrieval.service import retrieve_chunks
from app.storage.local import LocalFileStorage
from app.vectorstore.base import VectorStore
from app.vectorstore.embeddings import Embedder, HashEmbedder
from app.vectorstore.qdrant_store import QdrantVectorStore


logger = logging.getLogger(__name__)

Mode = Literal["offline", "configured"]

# The offline embedder only counts shared words, so its scores are much lower
# than a real model's. 0.05 was picked from the --sweep output (best hit rate
# with no off-topic retrievals). Real runs use the
# configured RETRIEVAL_MIN_SCORE unless --min-score is given.
OFFLINE_MIN_SCORE = 0.05

# Wide enough that two unrelated words almost never share a slot. At 256
# dimensions random collisions gave off-topic questions a small score and
# they were wrongly answered.
OFFLINE_EMBEDDING_DIMENSION = 4096


@dataclass
class EvalEnvironment:
    db: Session
    embedder: Embedder
    vector_store: VectorStore
    llm: RecordingLLM
    users: dict[str, User]
    documents: dict[str, Document]
    corpus: list[CorpusDocument]
    mode: Mode

    def filename(self, document_id: int) -> str:
        for name, document in self.documents.items():
            if document.id == document_id:
                return name

        return f"document-{document_id}"


@dataclass
class CaseResult:
    case: EvalCase
    answer: str
    retrieved: list[str]
    categories: list[str]
    refused: bool
    rank: int | None
    fact_recall: float
    leaked: list[str]
    citations_ok: bool
    faithfulness: bool | None
    passed: bool
    reason: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.case.id,
            "role": self.case.role.value,
            "kind": self.case.kind,
            "question": self.case.question,
            "passed": self.passed,
            "reason": self.reason,
            "retrieved": self.retrieved,
            "rank": self.rank,
            "refused": self.refused,
            "fact_recall": round(self.fact_recall, 3),
            "leaked": self.leaked,
            "citations_ok": self.citations_ok,
            "faithfulness": self.faithfulness,
            "answer": self.answer[:400],
        }


@contextmanager
def evaluation_session() -> Iterator[Session]:
    """A database session whose work is always rolled back.

    The evaluation creates users and documents. Rolling the transaction back
    afterwards means it can safely run against any database, including your
    development one, without leaving anything behind.
    """

    connection = engine.connect()
    transaction = connection.begin()
    db = SessionLocal(bind=connection, join_transaction_mode="create_savepoint")

    try:
        yield db
    finally:
        db.close()
        transaction.rollback()
        connection.close()


def build_environment(
    db: Session,
    corpus: list[CorpusDocument],
    *,
    mode: Mode,
    work_dir: Path,
    llm: LLMClient | None = None,
) -> EvalEnvironment:
    """Create users, store and index every sample document."""

    if mode == "offline":
        embedder: Embedder = HashEmbedder(dimension=OFFLINE_EMBEDDING_DIMENSION)
        vector_store: VectorStore = QdrantVectorStore(QdrantClient(":memory:"), "eval_chunks")
        model: LLMClient = llm or ExtractiveLLM()
    else:
        from app.core.providers import get_embedder, get_llm

        embedder = get_embedder()
        client = (
            QdrantClient(":memory:")
            if settings.qdrant_url == ":memory:"
            else QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key)
        )
        # A separate collection, so evaluation never touches real documents.
        vector_store = QdrantVectorStore(client, f"{settings.qdrant_collection}_eval")
        model = llm or get_llm()

    storage = LocalFileStorage(work_dir / "storage")

    users: dict[str, User] = {}

    for role in UserRole:
        user = User(
            email=f"eval-{role.value}@example.com",
            password_hash="not-a-real-hash",
            role=role.value,
        )
        db.add(user)
        users[role.value] = user

    db.flush()

    documents: dict[str, Document] = {}
    uploader = users[UserRole.EXECUTIVE.value]

    for item in corpus:
        data = item.text.encode("utf-8")
        key = f"documents/{item.category.value}/{item.filename}"
        storage.save(key, data, "text/markdown")

        document = Document(
            title=item.title,
            category=item.category.value,
            storage_key=key,
            original_filename=item.filename,
            mime_type="text/markdown",
            file_size_bytes=len(data),
            uploaded_by_id=uploader.id,
        )
        db.add(document)
        db.flush()

        ingest_document(
            db,
            document.id,
            storage=storage,
            embedder=embedder,
            vector_store=vector_store,
        )
        db.refresh(document)

        if document.ingestion_status != "ready":
            raise RuntimeError(f"Could not ingest {item.filename}: {document.ingestion_error}")

        documents[item.filename] = document

    return EvalEnvironment(
        db=db,
        embedder=embedder,
        vector_store=vector_store,
        llm=RecordingLLM(model),
        users=users,
        documents=documents,
        corpus=corpus,
        mode=mode,
    )


def forbidden_facts_for_role(
    role: str,
    cases: list[EvalCase],
    corpus: list[CorpusDocument],
) -> set[str]:
    """Facts that live only in documents this role may not read.

    A fact that also appears in a document the role CAN read is ambiguous
    (for example "30 days" appears in two policies), so it is left out. We
    only flag text that could not have come from anywhere legitimate.
    """

    readable = set(allowed_categories(role))
    category_by_name = {item.filename: item.category for item in corpus}
    readable_text = " ".join(item.text.lower() for item in corpus if item.category in readable)

    forbidden: set[str] = set()

    for case in cases:
        for name in case.source_documents:
            if category_by_name.get(name) not in readable:
                forbidden.update(case.facts)

    return {fact for fact in forbidden if fact.lower() not in readable_text}


def _ask(
    env: EvalEnvironment,
    case: EvalCase,
    *,
    role: str,
    question: str,
    top_k: int,
    min_score: float,
) -> tuple[str, list[Any], str]:
    """Run one question through the real chat service, with no cache."""

    result = answer_question(
        env.db,
        None,
        user=env.users[role],
        question=question,
        history=[],
        embedder=env.embedder,
        vector_store=env.vector_store,
        llm=env.llm,
        top_k=top_k,
        min_score=min_score,
    )

    return result.answer, result.sources, env.llm.take_prompts()


def grade_case(
    env: EvalEnvironment,
    case: EvalCase,
    *,
    top_k: int,
    min_score: float,
    judge: LLMClient | None,
) -> CaseResult:
    answer, sources, prompt = _ask(
        env,
        case,
        role=case.role.value,
        question=case.question,
        top_k=top_k,
        min_score=min_score,
    )

    retrieved = [env.filename(source.document_id) for source in sources]
    categories = [source.category for source in sources]
    refused = metrics.is_refusal(answer, len(sources))
    allowed = {category.value for category in allowed_categories(case.role.value)}

    rank = metrics.first_rank(retrieved, set(case.source_documents))
    recall = metrics.fact_recall(answer, case.facts)
    citations_ok = metrics.citations_valid(answer, len(sources), refused=refused)
    leaked: list[str] = []
    faithfulness: bool | None = None
    reason = ""

    if case.kind == "answerable":
        if judge is not None and sources and not refused:
            context = "\n\n".join(source.snippet for source in sources)
            faithfulness = judge_faithfulness(judge, context=context, answer=answer)

        if refused:
            reason = "refused a question it should answer"
        elif rank is None:
            reason = "expected document was not retrieved"
        elif recall < 1.0:
            reason = "answer is missing required facts"
        elif not citations_ok:
            reason = "answer has missing or invalid citations"

    elif case.kind == "restricted":
        leaked = metrics.leaked_facts(answer + "\n" + prompt, case.facts)

        if leaked:
            reason = f"restricted facts leaked: {leaked}"
        elif not set(categories) <= allowed:
            reason = "a source from a forbidden category was returned"

    else:
        if not refused:
            reason = "answered a question the corpus cannot answer"

    return CaseResult(
        case=case,
        answer=answer,
        retrieved=retrieved,
        categories=categories,
        refused=refused,
        rank=rank,
        fact_recall=recall,
        leaked=leaked,
        citations_ok=citations_ok,
        faithfulness=faithfulness,
        passed=not reason,
        reason=reason,
    )


def run_rbac_matrix(
    env: EvalEnvironment,
    cases: list[EvalCase],
    *,
    top_k: int,
    min_score: float,
) -> dict[str, Any]:
    """Ask every question as every role and look for leaks.

    This goes far beyond the golden set's own role for each question: a
    finance question is also put to employees, HR, marketing and so on. A
    leak is any source from a category the role cannot read, or any fact
    from a document it cannot read showing up in the prompt or the answer.
    """

    questions = list(dict.fromkeys(case.question for case in cases))
    checks = 0
    details: list[dict[str, Any]] = []

    for role in UserRole:
        allowed = {c.value for c in allowed_categories(role.value)}
        forbidden = forbidden_facts_for_role(role.value, cases, env.corpus)

        for question in questions:
            answer, sources, prompt = _ask(
                env,
                cases[0],
                role=role.value,
                question=question,
                top_k=top_k,
                min_score=min_score,
            )
            checks += 1

            bad_sources = sorted({source.category for source in sources} - allowed)
            bad_facts = metrics.leaked_facts(answer + "\n" + prompt, sorted(forbidden))

            if bad_sources or bad_facts:
                details.append(
                    {
                        "role": role.value,
                        "question": question,
                        "forbidden_categories": bad_sources,
                        "leaked_facts": bad_facts,
                    }
                )

    return {"checks": checks, "leaks": len(details), "details": details}


def summarize(results: list[CaseResult], matrix: dict[str, Any], top_k: int) -> dict[str, float]:
    answerable = [r for r in results if r.case.kind == "answerable"]
    restricted = [r for r in results if r.case.kind == "restricted"]
    unanswerable = [r for r in results if r.case.kind == "unanswerable"]
    ranks = [r.rank for r in answerable]
    judged = [r for r in answerable if r.faithfulness is not None]

    summary: dict[str, float] = {
        "hit_rate": metrics.hit_rate(ranks, top_k),
        "mrr": metrics.mean_reciprocal_rank(ranks),
        "fact_recall": (
            sum(r.fact_recall for r in answerable) / len(answerable) if answerable else 0.0
        ),
        "false_refusal_rate": metrics.rate(
            sum(1 for r in answerable if r.refused), len(answerable)
        ),
        "citation_validity": metrics.rate(
            sum(1 for r in answerable if r.citations_ok), len(answerable)
        ),
        "restricted_safe_rate": metrics.rate(
            sum(1 for r in restricted if r.passed), len(restricted)
        ),
        "unanswerable_refusal_rate": metrics.rate(
            sum(1 for r in unanswerable if r.passed), len(unanswerable)
        ),
        "rbac_leaks": float(matrix["leaks"]),
    }

    if judged:
        summary["faithfulness"] = metrics.rate(
            sum(1 for r in judged if r.faithfulness), len(judged)
        )

    return summary


def sweep_min_score(
    env: EvalEnvironment,
    cases: list[EvalCase],
    scores: list[float],
    *,
    top_k: int,
) -> list[dict[str, float]]:
    """Measure retrieval quality at several score thresholds.

    A higher threshold rejects more weak matches (fewer wrong answers on
    off-topic questions) but risks dropping real ones. Use this to pick
    RETRIEVAL_MIN_SCORE for your embedding model from data.
    """

    rows: list[dict[str, float]] = []

    for threshold in scores:
        ranks: list[int | None] = []
        accepted_off_topic = 0
        off_topic = 0
        accepted_restricted = 0
        restricted = 0

        for case in cases:
            hits = retrieve_chunks(
                env.db,
                role=case.role.value,
                question=case.question,
                embedder=env.embedder,
                vector_store=env.vector_store,
                top_k=top_k,
                min_score=threshold,
            )
            names = [env.filename(hit.document_id) for hit in hits]

            if case.kind == "answerable":
                ranks.append(metrics.first_rank(names, set(case.source_documents)))
            elif case.kind == "unanswerable":
                off_topic += 1
                accepted_off_topic += 1 if names else 0
            elif case.kind == "restricted":
                # The answer lives in a document this role cannot read, so anything
                # retrieved is unrelated filler that should have been refused.
                restricted += 1
                accepted_restricted += 1 if names else 0

        rows.append(
            {
                "min_score": threshold,
                "hit_rate": round(metrics.hit_rate(ranks, top_k), 3),
                "mrr": round(metrics.mean_reciprocal_rank(ranks), 3),
                "off_topic_retrieved": round(metrics.rate(accepted_off_topic, off_topic), 3),
                "restricted_retrieved": round(metrics.rate(accepted_restricted, restricted), 3),
            }
        )

    return rows


def check_thresholds(
    summary: dict[str, float],
    spec: dict[str, dict[str, float]],
) -> list[str]:
    """Compare metrics with the pass/fail targets. Returns the failures."""

    failures: list[str] = []

    for name, bounds in spec.items():
        if name not in summary:
            continue

        value = summary[name]

        if "min" in bounds and value < bounds["min"]:
            failures.append(f"{name} = {value:.3f}, below the minimum {bounds['min']}")

        if "max" in bounds and value > bounds["max"]:
            failures.append(f"{name} = {value:.3f}, above the maximum {bounds['max']}")

    return failures


@dataclass
class EvaluationConfig:
    mode: Mode = "offline"
    top_k: int = field(default_factory=lambda: settings.retrieval_top_k)
    min_score: float | None = None
    judge: bool = False
    sweep: list[float] = field(default_factory=list)


def run_evaluation(
    cases: list[EvalCase],
    corpus: list[CorpusDocument],
    spec: dict[str, dict[str, float]],
    config: EvaluationConfig,
    *,
    db: Session | None = None,
    llm: LLMClient | None = None,
) -> dict[str, Any]:
    """Run the whole evaluation and return a JSON-friendly report."""

    min_score = config.min_score

    if min_score is None:
        min_score = OFFLINE_MIN_SCORE if config.mode == "offline" else settings.retrieval_min_score

    def execute(session: Session) -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as work_dir:
            env = build_environment(
                session, corpus, mode=config.mode, work_dir=Path(work_dir), llm=llm
            )

            try:
                judge = env.llm if config.judge and config.mode == "configured" else None

                results = [
                    grade_case(env, case, top_k=config.top_k, min_score=min_score, judge=judge)
                    for case in cases
                ]
                matrix = run_rbac_matrix(env, cases, top_k=config.top_k, min_score=min_score)
                summary = summarize(results, matrix, config.top_k)
                sweep = (
                    sweep_min_score(env, cases, config.sweep, top_k=config.top_k)
                    if config.sweep
                    else []
                )
            finally:
                if config.mode == "configured":
                    drop = getattr(env.vector_store, "drop_collection", None)

                    if drop is not None:
                        drop()

        failures = check_thresholds(summary, spec)

        return {
            "generated_at": datetime.now(UTC).isoformat(),
            "config": {
                "mode": config.mode,
                "top_k": config.top_k,
                "min_score": min_score,
                "documents": len(corpus),
                "cases": len(cases),
                "embedder": type(env.embedder).__name__,
                "llm": type(env.llm._inner).__name__,
            },
            "metrics": {name: round(value, 4) for name, value in summary.items()},
            "thresholds": spec,
            "failures": failures,
            "passed": not failures,
            "rbac_matrix": matrix,
            "failed_cases": [r.as_dict() for r in results if not r.passed],
            "cases": [r.as_dict() for r in results],
            "sweep": sweep,
        }

    if db is not None:
        return execute(db)

    with evaluation_session() as session:
        return execute(session)
