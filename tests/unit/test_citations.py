"""Models cite in different bracket styles; the app needs one."""

import pytest

from app.chat.citations import cited_numbers, normalize_citations


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("Revenue was $48.6 million [1].", "Revenue was $48.6 million [1]."),  # already right
        ("Revenue was $48.6 million 【1】.", "Revenue was $48.6 million [1]."),  # the real case
        ("It is 21 days【2】.", "It is 21 days[2]."),
        ("Notice is 30 days 【3†L4-L6】.", "Notice is 30 days [3]."),
        ("Both apply ［1］ and 〔2〕.", "Both apply [1] and [2]."),
        ("Both apply [1, 2].", "Both apply [1][2]."),
        ("Both apply 【1, 3】.", "Both apply [1][3]."),
        ("Both apply 【1，2】.", "Both apply [1][2]."),
        ("See [1][2].", "See [1][2]."),
        ("No citations here.", "No citations here."),
        ("", ""),
    ],
)
def test_every_style_becomes_plain_brackets(written, expected):
    assert normalize_citations(written) == expected


def test_normalising_twice_changes_nothing():
    once = normalize_citations("Answer 【1】 and [2, 3].")

    assert normalize_citations(once) == once


def test_text_that_only_looks_like_a_citation_is_left_alone():
    text = "Use the [Brand Guide] and call 【Support】."

    assert normalize_citations(text) == text


def test_cited_numbers_reads_plain_brackets():
    assert cited_numbers("A [1] and B [3][3] but not [x].") == {1, 3}
    assert cited_numbers("nothing") == set()
