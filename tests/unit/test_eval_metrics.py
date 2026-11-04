import pytest

from app.evaluation import metrics
from app.llm.prompts import NO_ANSWER_MESSAGE


def test_first_rank_is_one_based_and_finds_the_earliest_match():
    assert metrics.first_rank(["a.md", "b.md", "c.md"], {"b.md", "c.md"}) == 2


def test_first_rank_is_none_when_nothing_matches():
    assert metrics.first_rank(["a.md"], {"z.md"}) is None
    assert metrics.first_rank([], {"z.md"}) is None


def test_hit_rate_counts_ranks_within_k():
    ranks = [1, 3, None, 6]

    assert metrics.hit_rate(ranks, 5) == 0.5
    assert metrics.hit_rate(ranks, 1) == 0.25
    assert metrics.hit_rate(ranks, 10) == 0.75


def test_hit_rate_of_nothing_is_zero():
    assert metrics.hit_rate([], 5) == 0.0


def test_mrr_rewards_earlier_ranks():
    assert metrics.mean_reciprocal_rank([1, 2, None, 4]) == pytest.approx((1 + 0.5 + 0 + 0.25) / 4)
    assert metrics.mean_reciprocal_rank([1, 1]) == 1.0
    assert metrics.mean_reciprocal_rank([]) == 0.0


def test_fact_recall_is_case_insensitive_and_partial():
    text = "The band is $78,000 to $96,000 per YEAR."

    assert metrics.fact_recall(text, ["$78,000", "$96,000"]) == 1.0
    assert metrics.fact_recall(text, ["$78,000", "$100,000"]) == 0.5
    assert metrics.fact_recall(text, ["year"]) == 1.0


def test_fact_recall_with_no_required_facts_is_perfect():
    assert metrics.fact_recall("anything", []) == 1.0


def test_leaked_facts_lists_only_what_appears():
    assert metrics.leaked_facts(
        "Revenue was $48.6 million.", ["$48.6 million", "$7.9 million"]
    ) == ["$48.6 million"]
    assert metrics.leaked_facts("nothing here", ["$7.9 million"]) == []


def test_citations_are_extracted_in_order():
    assert metrics.extract_citations("Yes [2], and also [1][3].") == [2, 1, 3]
    assert metrics.extract_citations("no citations") == []


@pytest.mark.parametrize(
    ("answer", "sources", "refused", "expected"),
    [
        ("Leave is 21 days [1].", 2, False, True),
        ("Leave is 21 days [1][2].", 2, False, True),
        ("Leave is 21 days.", 2, False, False),
        ("Leave is 21 days [3].", 2, False, False),
        ("Leave is 21 days [0].", 2, False, False),
        ("I couldn't find that.", 0, True, True),
    ],
)
def test_citation_validity(answer, sources, refused, expected):
    assert metrics.citations_valid(answer, sources, refused=refused) is expected


@pytest.mark.parametrize(
    ("answer", "sources", "expected"),
    [
        ("Some answer [1].", 0, True),
        (NO_ANSWER_MESSAGE, 2, True),
        ("I could not find this in the documents.", 2, True),
        ("The documents have no information on that.", 2, True),
        ("Leave is 21 days [1].", 2, False),
    ],
)
def test_refusal_detection(answer, sources, expected):
    assert metrics.is_refusal(answer, sources) is expected


def test_rate_handles_an_empty_denominator():
    assert metrics.rate(3, 4) == 0.75
    assert metrics.rate(0, 0) == 0.0
