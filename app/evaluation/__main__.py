"""Command line entry point:  uv run python -m app.evaluation --help"""

import argparse
import json
import sys
from pathlib import Path

from app.evaluation.dataset import (
    DEFAULT_DATASET,
    DEFAULT_DOCS_DIR,
    DEFAULT_REPORT,
    DEFAULT_THRESHOLDS,
    load_cases,
    load_corpus,
)
from app.evaluation.report import render, write_report
from app.evaluation.runner import EvaluationConfig, run_evaluation


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluation",
        description=(
            "Grade VaultIQ's retrieval, role-based access control and answers "
            "against a golden question set. Exits with code 1 if any target "
            "is missed, so it can gate a CI pipeline."
        ),
    )
    parser.add_argument(
        "--mode",
        choices=["offline", "configured"],
        default="offline",
        help=(
            "offline: deterministic stand-ins, no network (default). "
            "configured: your real embedding model, Qdrant and Groq."
        ),
    )
    parser.add_argument("--top-k", type=int, default=None, help="chunks retrieved per question")
    parser.add_argument("--min-score", type=float, default=None, help="similarity threshold")
    parser.add_argument(
        "--sweep",
        nargs="?",
        const="0.05,0.1,0.2,0.3,0.4,0.5,0.6",
        default=None,
        metavar="SCORES",
        help="also measure retrieval at several comma-separated min_score values",
    )
    parser.add_argument(
        "--judge",
        action="store_true",
        help="(configured mode) grade answer faithfulness with an LLM judge",
    )
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--docs", type=Path, default=DEFAULT_DOCS_DIR)
    parser.add_argument("--thresholds", type=Path, default=DEFAULT_THRESHOLDS)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument(
        "--no-fail",
        action="store_true",
        help="always exit 0 (useful while tuning)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    cases = load_cases(args.dataset)
    corpus = load_corpus(args.docs)
    spec = json.loads(args.thresholds.read_text(encoding="utf-8"))[args.mode]

    config = EvaluationConfig(
        mode=args.mode,
        min_score=args.min_score,
        judge=args.judge,
        sweep=[float(value) for value in args.sweep.split(",")] if args.sweep else [],
    )

    if args.top_k is not None:
        config.top_k = args.top_k

    report = run_evaluation(cases, corpus, spec, config)
    write_report(report, args.report)

    print(render(report))
    print(f"\n  Full report: {args.report}")

    return 0 if report["passed"] or args.no_fail else 1


if __name__ == "__main__":
    sys.exit(main())
