"""Checks on the golden set itself.

A bad dataset makes every evaluation score meaningless, so these tests make
sure each question points at real documents, real facts and the right roles.
"""

import json

import pytest

from app.core.permissions import DocumentCategory, can_access_document
from app.evaluation.dataset import (
    DEFAULT_THRESHOLDS,
    EvalCase,
    load_cases,
    load_corpus,
)
from app.evaluation.runner import forbidden_facts_for_role


@pytest.fixture(scope="module")
def cases():
    return load_cases()


@pytest.fixture(scope="module")
def corpus():
    return load_corpus()


@pytest.fixture(scope="module")
def category_of(corpus):
    return {item.filename: item.category for item in corpus}


def test_corpus_covers_every_category(corpus):
    assert {item.category for item in corpus} == set(DocumentCategory)


def test_every_document_has_a_title_and_text(corpus):
    for item in corpus:
        assert item.title
        assert len(item.text) > 100


def test_case_ids_are_unique(cases):
    ids = [case.id for case in cases]

    assert len(ids) == len(set(ids))


def test_source_documents_exist(cases, category_of):
    for case in cases:
        for name in case.source_documents:
            assert name in category_of, f"{case.id} references unknown {name}"


def test_every_fact_appears_in_a_source_document(cases, corpus):
    text_of = {item.filename: item.text.lower() for item in corpus}

    for case in cases:
        for fact in case.facts:
            assert any(fact.lower() in text_of[name] for name in case.source_documents), (
                f"{case.id}: fact {fact!r} is not in {case.source_documents}"
            )


def test_answerable_cases_use_documents_the_role_can_read(cases, category_of):
    for case in (c for c in cases if c.kind == "answerable"):
        assert case.source_documents and case.facts, case.id

        for name in case.source_documents:
            assert can_access_document(case.role.value, category_of[name]), case.id


def test_restricted_cases_use_documents_the_role_cannot_read(cases, category_of):
    for case in (c for c in cases if c.kind == "restricted"):
        assert case.source_documents and case.facts, case.id

        for name in case.source_documents:
            assert not can_access_document(case.role.value, category_of[name]), case.id


def test_restricted_facts_cannot_come_from_a_readable_document(cases, corpus):
    # Otherwise a legitimate answer could be mistaken for a leak.
    for case in (c for c in cases if c.kind == "restricted"):
        readable_text = " ".join(
            item.text.lower()
            for item in corpus
            if can_access_document(case.role.value, item.category)
        )

        for fact in case.facts:
            assert fact.lower() not in readable_text, f"{case.id}: {fact!r} is ambiguous"


def test_unanswerable_cases_have_no_sources_or_facts(cases):
    for case in (c for c in cases if c.kind == "unanswerable"):
        assert case.source_documents == [] and case.facts == [], case.id


def test_every_document_is_covered_by_a_question(cases, corpus):
    referenced = {name for case in cases for name in case.source_documents}

    assert referenced == {item.filename for item in corpus}


def test_every_role_asks_at_least_one_answerable_question(cases):
    roles = {case.role.value for case in cases if case.kind == "answerable"}

    assert roles == {"employee", "finance", "marketing", "hr", "executive"}


def test_every_kind_is_present(cases):
    assert {case.kind for case in cases} == {"answerable", "restricted", "unanswerable"}


def test_forbidden_facts_exclude_anything_a_role_could_legitimately_read(cases, corpus):
    employee = forbidden_facts_for_role("employee", cases, corpus)

    assert "$48.6 million" in employee
    assert "$78,000" in employee
    # "30 days" is a parental-leave fact but also appears in the general IT policy.
    assert "30 days" not in employee


def test_executive_has_nothing_forbidden(cases, corpus):
    assert forbidden_facts_for_role("executive", cases, corpus) == set()


def test_unknown_role_is_forbidden_everything(cases, corpus):
    assert "$48.6 million" in forbidden_facts_for_role("intruder", cases, corpus)


def test_blank_facts_are_rejected():
    with pytest.raises(ValueError):
        EvalCase(id="x", role="employee", kind="answerable", question="q", facts=["  "])


def test_duplicate_ids_are_rejected(tmp_path):
    case = {"id": "a", "role": "employee", "kind": "unanswerable", "question": "q"}
    path = tmp_path / "set.json"
    path.write_text(json.dumps({"cases": [case, case]}))

    with pytest.raises(ValueError, match="Duplicate"):
        load_cases(path)


def test_thresholds_define_both_modes_and_require_zero_leaks():
    spec = json.loads(DEFAULT_THRESHOLDS.read_text())

    assert set(spec) == {"offline", "configured"}

    for mode in spec.values():
        assert mode["rbac_leaks"] == {"max": 0}
        assert mode["restricted_safe_rate"] == {"min": 1.0}
