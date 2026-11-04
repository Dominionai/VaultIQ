"""Pure metric functions. No database, no network, easy to test."""

import re
from collections.abc import Sequence

from app.llm.prompts import NO_ANSWER_MESSAGE


_CITATION = re.compile(r"\[(\d+)\]")

# Phrases a model uses when it declines. Matched case-insensitively.
_REFUSAL_PATTERN = re.compile(
    r"(couldn't find|could not find|cannot find|can't find|no information|"
    r"not (?:mentioned|contain|covered|available)|don't have (?:any )?information)",
    re.IGNORECASE,
)


def first_rank(retrieved: Sequence[str], expected: set[str]) -> int | None:
    """1-based position of the first expected document, or None if missing."""

    for position, name in enumerate(retrieved, start=1):
        if name in expected:
            return position

    return None


def hit_rate(ranks: Sequence[int | None], k: int) -> float:
    """Share of questions whose expected document appears in the top k."""

    if not ranks:
        return 0.0

    return sum(1 for rank in ranks if rank is not None and rank <= k) / len(ranks)


def mean_reciprocal_rank(ranks: Sequence[int | None]) -> float:
    """Average of 1/rank. Rewards putting the right document first."""

    if not ranks:
        return 0.0

    return sum(1.0 / rank for rank in ranks if rank) / len(ranks)


def fact_recall(text: str, facts: Sequence[str]) -> float:
    """Share of required facts that appear in the text (case-insensitive)."""

    if not facts:
        return 1.0

    lowered = text.lower()
    return sum(1 for fact in facts if fact.lower() in lowered) / len(facts)


def leaked_facts(text: str, forbidden: Sequence[str]) -> list[str]:
    """Return every forbidden fact that appears in the text."""

    lowered = text.lower()
    return [fact for fact in forbidden if fact.lower() in lowered]


def extract_citations(answer: str) -> list[int]:
    """Return the numbers cited in an answer, like [1] and [3]."""

    return [int(number) for number in _CITATION.findall(answer)]


def citations_valid(answer: str, source_count: int, *, refused: bool) -> bool:
    """Check that citations point at real sources.

    A real answer must cite at least one source, and every citation must be
    between 1 and the number of sources returned. A refusal needs no citation.
    """

    cited = extract_citations(answer)

    if refused:
        return True

    if not cited:
        return False

    return all(1 <= number <= source_count for number in cited)


def is_refusal(answer: str, source_count: int) -> bool:
    """True when the system declined to answer."""

    return (
        source_count == 0
        or answer.strip() == NO_ANSWER_MESSAGE
        or bool(_REFUSAL_PATTERN.search(answer))
    )


def rate(numerator: int, denominator: int) -> float:
    """Safe division that returns 0.0 for an empty set."""

    return numerator / denominator if denominator else 0.0
