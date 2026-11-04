"""Choose RETRIEVAL_MIN_SCORE from data, without calling the language model.

Run it with the embedding model you actually use:

    uv run python -m app.evaluation.calibrate
    docker compose exec api python -m app.evaluation.calibrate

Why this exists: similarity scores depend on the embedding model. A cutoff that
works for one model lets almost everything through (or blocks real answers) on
another. This command searches every golden question once with no cutoff and
shows where answerable questions score compared with off-topic ones.
"""

import argparse
import json
import statistics
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.evaluation import metrics
from app.evaluation.dataset import (
    DEFAULT_DATASET,
    DEFAULT_DOCS_DIR,
    EvalCase,
    load_cases,
    load_corpus,
)
from app.evaluation.runner import (
    Mode,
    build_environment,
    evaluation_session,
)
from app.retrieval.service import retrieve_chunks


# Thresholds tried: 0.00, 0.01 ... 0.90
GRID = [round(step / 100, 2) for step in range(0, 91)]

# How much hit rate we accept losing to reject more off-topic questions.
HIT_RATE_TOLERANCE = 0.02

# The recommended cutoff sits this far below the edge, so real questions that
# score a little lower than our sample questions are not rejected.
SAFETY_MARGIN = 0.03


@dataclass(frozen=True)
class ScoredCase:
    """One golden question and everything search returned for it, with no cutoff."""

    case_id: str
    kind: str
    expected: frozenset[str]
    hits: list[tuple[str, float]]  # (document filename, similarity score), best first

    @property
    def top_score(self) -> float:
        return self.hits[0][1] if self.hits else 0.0


def collect(env, cases: list[EvalCase], top_k: int) -> list[ScoredCase]:
    """Search every question once with the cutoff switched off."""

    scored = []

    for case in cases:
        hits = retrieve_chunks(
            env.db,
            role=case.role.value,
            question=case.question,
            embedder=env.embedder,
            vector_store=env.vector_store,
            top_k=top_k,
            min_score=0.0,
        )
        scored.append(
            ScoredCase(
                case_id=case.id,
                kind=case.kind,
                expected=frozenset(case.source_documents),
                hits=[(env.filename(hit.document_id), hit.score) for hit in hits],
            )
        )

    return scored


def measure(rows: list[ScoredCase], threshold: float, top_k: int) -> dict[str, float]:
    """Quality at one cutoff, computed from the stored scores."""

    ranks: list[int | None] = []
    accepted = {"unanswerable": 0, "restricted": 0}
    totals = {"unanswerable": 0, "restricted": 0}

    for row in rows:
        names = [name for name, score in row.hits if score >= threshold]

        if row.kind == "answerable":
            ranks.append(metrics.first_rank(names, set(row.expected)))
        else:
            totals[row.kind] += 1
            accepted[row.kind] += 1 if names else 0

    return {
        "min_score": threshold,
        "hit_rate": round(metrics.hit_rate(ranks, top_k), 3),
        "mrr": round(metrics.mean_reciprocal_rank(ranks), 3),
        "off_topic_passed": round(
            metrics.rate(accepted["unanswerable"], totals["unanswerable"]), 3
        ),
        "restricted_passed": round(metrics.rate(accepted["restricted"], totals["restricted"]), 3),
    }


def score_summary(rows: list[ScoredCase], kind: str) -> dict[str, float] | None:
    """How the best match scored for one kind of question."""

    scores = sorted(row.top_score for row in rows if row.kind == kind)

    if not scores:
        return None

    return {
        "count": len(scores),
        "min": round(scores[0], 3),
        "median": round(statistics.median(scores), 3),
        "max": round(scores[-1], 3),
    }


def recommend(rows: list[ScoredCase], top_k: int) -> dict[str, Any]:
    """Pick RETRIEVAL_MIN_SCORE from the scores of real and off-topic questions.

    If every off-topic question scores below every real one, the cutoff goes in the
    middle of that gap: far enough above the junk to block it, far enough below the
    real answers that a differently worded real question is not wrongly refused.
    Questions about another role's data are reported but not used to choose, because
    they are close to readable documents by nature, and the model declines them anyway.

    If the scores overlap, there is no clean gap: take the highest cutoff that still
    keeps (almost) every real answer, and step back a little without letting in more
    off-topic or other-role questions than that edge does.
    """

    sweep = [measure(rows, threshold, top_k) for threshold in GRID]
    best_hit_rate = max(row["hit_rate"] for row in sweep)

    keeps_answers = [row for row in sweep if row["hit_rate"] >= best_hit_rate - HIT_RATE_TOLERANCE]
    edge_row = max(keeps_answers, key=lambda row: row["min_score"])
    edge = edge_row["min_score"]

    def let_in(row: dict[str, float]) -> float:
        return row["off_topic_passed"] + row["restricted_passed"]

    margin_rows = [
        row
        for row in sweep
        if edge - SAFETY_MARGIN <= row["min_score"] <= edge and let_in(row) <= let_in(edge_row)
    ]
    chosen = round(min(row["min_score"] for row in margin_rows), 2)

    answerable = score_summary(rows, "answerable")
    off_topic = score_summary(rows, "unanswerable")
    separable = bool(answerable and off_topic and off_topic["max"] < answerable["min"])

    if separable:
        middle = round((off_topic["max"] + answerable["min"]) / 2, 2)

        # Only trust the middle if real answers are still found there.
        if measure(rows, middle, top_k)["hit_rate"] >= best_hit_rate - HIT_RATE_TOLERANCE:
            chosen = middle

    return {
        "recommended": chosen,
        "edge": edge,
        "at_recommended": measure(rows, chosen, top_k),
        "separable": separable,
        "sweep": sweep,
    }


def run_calibration(
    cases: list[EvalCase],
    corpus,
    *,
    mode: Mode = "configured",
    top_k: int = 5,
    db=None,
) -> dict[str, Any]:
    """Index the sample documents, score every question and recommend a cutoff."""

    def execute(session) -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as work_dir:
            env = build_environment(session, corpus, mode=mode, work_dir=Path(work_dir))

            try:
                rows = collect(env, cases, top_k)
                embedder_name = type(env.embedder).__name__
            finally:
                if mode == "configured":
                    drop = getattr(env.vector_store, "drop_collection", None)

                    if drop is not None:
                        drop()

        result = recommend(rows, top_k)
        result.update(
            {
                "mode": mode,
                "embedder": embedder_name,
                "top_k": top_k,
                "questions": len(rows),
                "scores": {
                    kind: score_summary(rows, kind)
                    for kind in ("answerable", "unanswerable", "restricted")
                },
            }
        )
        return result

    if db is not None:
        return execute(db)

    with evaluation_session() as session:
        return execute(session)


def render(report: dict[str, Any]) -> str:
    lines = [
        "",
        "  VaultIQ retrieval calibration",
        f"  embedder: {report['embedder']}   questions: {report['questions']}"
        f"   top_k: {report['top_k']}",
        "",
        "  How the best match scored (higher = more similar):",
        f"    {'questions':<22}{'count':>6}{'lowest':>9}{'median':>9}{'highest':>9}",
    ]

    labels = {
        "answerable": "answerable (real)",
        "unanswerable": "off-topic",
        "restricted": "other role's data",
    }

    for kind, label in labels.items():
        stats = report["scores"][kind]

        if stats:
            lines.append(
                f"    {label:<22}{stats['count']:>6}{stats['min']:>9}"
                f"{stats['median']:>9}{stats['max']:>9}"
            )

    lines += [
        "",
        "  What each cutoff would do:",
        f"    {'cutoff':>8}{'hit rate':>10}{'MRR':>8}"
        f"{'off-topic let in':>20}{'restricted let in':>20}",
    ]

    shown = {round(step / 20, 2) for step in range(0, 19)} | {report["recommended"]}

    for row in report["sweep"]:
        if row["min_score"] in shown:
            marker = "  <-- recommended" if row["min_score"] == report["recommended"] else ""
            lines.append(
                f"    {row['min_score']:>8}{row['hit_rate']:>10}{row['mrr']:>8}"
                f"{row['off_topic_passed']:>20}{row['restricted_passed']:>20}{marker}"
            )

    chosen = report["at_recommended"]
    lines += [
        "",
        f"  Recommended: RETRIEVAL_MIN_SCORE={report['recommended']}",
        f"  (keeps hit rate at {chosen['hit_rate']}, lets {chosen['off_topic_passed']:.0%} "
        f"of off-topic and {chosen['restricted_passed']:.0%} of other-role questions "
        "through to the model)",
    ]

    if not report["separable"]:
        lines += [
            "",
            "  Note: some off-topic questions scored as high as real ones, so no cutoff can",
            "  separate them. That is safe (the model still only sees permitted text and",
            "  declines), it just costs a model call. Raising the cutoff further would start",
            "  rejecting real questions.",
        ]

    lines += [
        "",
        "  To apply it: set RETRIEVAL_MIN_SCORE in .env, then run  docker compose up -d",
        f"  Treat this as a starting point: {report['questions']} sample questions "
        "cannot cover every phrasing.",
        "",
    ]

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluation.calibrate",
        description=(
            "Recommend RETRIEVAL_MIN_SCORE for your embedding model. Makes no language-model calls."
        ),
    )
    parser.add_argument(
        "--mode",
        choices=["configured", "offline"],
        default="configured",
        help="configured: your real embedding model (default). offline: test embeddings.",
    )
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--docs", type=Path, default=DEFAULT_DOCS_DIR)
    parser.add_argument(
        "--json", type=Path, default=None, help="also write the numbers to this file"
    )
    args = parser.parse_args(argv)

    report = run_calibration(
        load_cases(args.dataset),
        load_corpus(args.docs),
        mode=args.mode,
        top_k=args.top_k,
    )

    print(render(report))

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2), encoding="utf-8")

    return 0


if __name__ == "__main__":
    sys.exit(main())
