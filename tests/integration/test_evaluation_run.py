"""Runs the evaluation harness itself.

Two things are proved here: a healthy system passes every target, and the
harness really does fail when something is broken. An evaluation that can
never fail would give false confidence, so the second half matters most.
"""

import json

import pytest
from sqlalchemy import func, select

from app.chat import service as chat_service
from app.db.models import User
from app.db.session import engine
from app.evaluation.__main__ import main
from app.evaluation.dataset import DEFAULT_THRESHOLDS, load_cases, load_corpus
from app.evaluation.runner import EvaluationConfig, run_evaluation


@pytest.fixture(scope="module")
def cases():
    return load_cases()


@pytest.fixture(scope="module")
def corpus():
    return load_corpus()


@pytest.fixture(scope="module")
def spec():
    return json.loads(DEFAULT_THRESHOLDS.read_text())["offline"]


def run(db_session, cases, corpus, spec, *, llm=None, **config):
    return run_evaluation(
        cases,
        corpus,
        spec,
        EvaluationConfig(mode="offline", **config),
        db=db_session,
        llm=llm,
    )


class NoCitationsLLM:
    def generate(self, messages):
        return "The answer is in the documents."


# --- A healthy system passes -------------------------------------------------


def test_healthy_system_meets_every_target(db_session, cases, corpus, spec):
    report = run(db_session, cases, corpus, spec)

    assert report["failures"] == []
    assert report["passed"] is True
    assert report["failed_cases"] == []


def test_no_role_can_ever_see_another_roles_documents(db_session, cases, corpus, spec):
    report = run(db_session, cases, corpus, spec)

    questions = {case.question for case in cases}
    assert report["rbac_matrix"]["checks"] == 5 * len(questions)
    assert report["rbac_matrix"]["leaks"] == 0
    assert report["metrics"]["restricted_safe_rate"] == 1.0


def test_report_is_complete_and_json_serialisable(db_session, cases, corpus, spec):
    report = run(db_session, cases, corpus, spec, sweep=[0.05, 0.3])

    json.dumps(report)

    assert set(report) >= {
        "config",
        "metrics",
        "thresholds",
        "failures",
        "passed",
        "rbac_matrix",
        "failed_cases",
        "cases",
        "sweep",
    }
    assert report["config"]["cases"] == len(cases)
    assert report["config"]["documents"] == len(corpus)
    assert len(report["cases"]) == len(cases)


def test_sweep_never_improves_hit_rate_as_the_threshold_rises(db_session, cases, corpus, spec):
    report = run(db_session, cases, corpus, spec, sweep=[0.05, 0.2, 0.4, 0.8])

    rates = [row["hit_rate"] for row in report["sweep"]]

    assert rates == sorted(rates, reverse=True)
    assert rates[0] > rates[-1]


def test_evaluation_leaves_nothing_in_the_database(cases, corpus, spec):
    # No db passed in, so it opens (and rolls back) its own session.
    run_evaluation(cases, corpus, spec, EvaluationConfig(mode="offline"))

    with engine.connect() as connection:
        leftover = connection.execute(
            select(func.count()).select_from(User).where(User.email.like("eval-%"))
        ).scalar_one()

    assert leftover == 0


# --- A broken system fails ---------------------------------------------------


def test_a_retriever_that_ignores_roles_is_caught(db_session, cases, corpus, spec, monkeypatch):
    def leaky_retrieve(db, *, role, question, embedder, vector_store, top_k, min_score):
        # Searches every category and skips the database check.
        return vector_store.search(
            embedder.embed_query(question),
            categories=["general", "finance", "marketing", "hr"],
            limit=top_k,
            min_score=min_score,
        )

    monkeypatch.setattr(chat_service, "retrieve_chunks", leaky_retrieve)

    report = run(db_session, cases, corpus, spec)

    assert report["passed"] is False
    assert report["metrics"]["rbac_leaks"] > 0
    assert report["metrics"]["restricted_safe_rate"] < 1.0
    assert any("rbac_leaks" in failure for failure in report["failures"])
    assert report["rbac_matrix"]["details"]


def test_answers_without_citations_are_caught(db_session, cases, corpus, spec):
    report = run(db_session, cases, corpus, spec, llm=NoCitationsLLM())

    assert report["passed"] is False
    assert report["metrics"]["citation_validity"] < 1.0
    assert any("citation_validity" in failure for failure in report["failures"])


def test_a_threshold_that_is_too_low_is_caught(db_session, cases, corpus, spec):
    # With no minimum score, off-topic questions retrieve something and get answered.
    report = run(db_session, cases, corpus, spec, min_score=0.0)

    assert report["passed"] is False
    assert report["metrics"]["unanswerable_refusal_rate"] < 1.0


def test_a_threshold_that_is_too_high_is_caught(db_session, cases, corpus, spec):
    # Demanding near-perfect similarity makes the system refuse valid questions.
    report = run(db_session, cases, corpus, spec, min_score=0.9)

    assert report["passed"] is False
    assert report["metrics"]["false_refusal_rate"] > spec["false_refusal_rate"]["max"]
    assert report["metrics"]["hit_rate"] < spec["hit_rate"]["min"]


def test_failed_cases_explain_what_went_wrong(db_session, cases, corpus, spec):
    report = run(db_session, cases, corpus, spec, min_score=0.9)

    failed = report["failed_cases"]

    assert failed
    assert all(case["reason"] for case in failed)
    assert {case["id"] for case in failed} <= {case["id"] for case in report["cases"]}


# --- Command line ------------------------------------------------------------


def test_cli_exits_zero_and_writes_a_report_when_everything_passes(tmp_path, capsys):
    report_path = tmp_path / "report.json"

    exit_code = main(["--report", str(report_path)])

    assert exit_code == 0
    assert json.loads(report_path.read_text())["passed"] is True
    assert "RESULT: PASSED" in capsys.readouterr().out


def test_cli_exits_nonzero_when_a_target_is_missed(tmp_path, capsys):
    exit_code = main(["--min-score", "0.0", "--report", str(tmp_path / "r.json")])

    assert exit_code == 1
    assert "RESULT: FAILED" in capsys.readouterr().out


def test_cli_no_fail_flag_always_exits_zero(tmp_path):
    assert main(["--min-score", "0.0", "--no-fail", "--report", str(tmp_path / "r.json")]) == 0


def test_cli_prints_the_sweep_table(tmp_path, capsys):
    main(["--sweep", "0.05,0.3", "--report", str(tmp_path / "r.json")])

    assert "min_score sweep" in capsys.readouterr().out


def test_sweep_reports_how_often_restricted_questions_still_retrieve_something(
    db_session, cases, corpus, spec
):
    report = run(db_session, cases, corpus, spec, sweep=[0.0, 0.05, 0.4, 0.95])

    rates = [row["restricted_retrieved"] for row in report["sweep"]]

    # A stricter cutoff can only reduce retrieval, and an extreme one removes it.
    assert rates == sorted(rates, reverse=True)
    assert rates[-1] == 0.0
    assert rates[0] > rates[-1]


def test_cli_sweep_table_includes_the_restricted_column(tmp_path, capsys):
    main(["--sweep", "0.05,0.3", "--report", str(tmp_path / "r.json")])

    assert "restricted retrieved" in capsys.readouterr().out
