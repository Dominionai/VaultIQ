"""The calibration tool recommends RETRIEVAL_MIN_SCORE, so a wrong rule means wrong answers."""

import json

from app.evaluation.calibrate import (
    ScoredCase,
    main,
    measure,
    recommend,
    run_calibration,
    score_summary,
)
from app.evaluation.dataset import load_cases, load_corpus


def case(kind, scores, expected=("doc.md",), name="doc.md"):
    """A question whose search returned one hit per score, best first."""

    return ScoredCase(
        case_id=f"{kind}-{scores}",
        kind=kind,
        expected=frozenset(expected) if kind == "answerable" else frozenset(),
        hits=[(name, score) for score in scores],
    )


def test_measure_counts_what_gets_through_at_a_cutoff():
    rows = [
        case("answerable", [0.8]),
        case("answerable", [0.3]),
        case("unanswerable", [0.2]),
        case("restricted", [0.6]),
    ]

    at_half = measure(rows, 0.5, top_k=5)

    assert at_half["hit_rate"] == 0.5  # only the 0.8 answer survives
    assert at_half["off_topic_passed"] == 0.0
    assert at_half["restricted_passed"] == 1.0

    at_zero = measure(rows, 0.0, top_k=5)

    assert at_zero["hit_rate"] == 1.0
    assert at_zero["off_topic_passed"] == 1.0


def test_a_question_with_no_hits_scores_zero():
    assert score_summary([ScoredCase("x", "answerable", frozenset({"d"}), [])], "answerable") == {
        "count": 1,
        "min": 0.0,
        "median": 0.0,
        "max": 0.0,
    }


def test_the_recommendation_keeps_real_answers_and_blocks_what_it_can():
    # Real answers score 0.5-0.9; junk scores up to 0.3. The clean gap is 0.3-0.5.
    rows = [
        case("answerable", [0.9]),
        case("answerable", [0.7]),
        case("answerable", [0.5]),
        case("unanswerable", [0.3]),
        case("restricted", [0.2]),
    ]

    result = recommend(rows, top_k=5)

    assert result["separable"] is True
    assert 0.3 < result["recommended"] <= 0.5
    assert result["at_recommended"]["hit_rate"] == 1.0
    assert result["at_recommended"]["off_topic_passed"] == 0.0
    assert result["at_recommended"]["restricted_passed"] == 0.0


def test_the_safety_margin_never_lets_in_more_junk_than_the_edge():
    """Regression: stepping back from the edge once landed inside the junk range."""

    # Real answers go down to 0.50 and one off-topic question scores 0.48. The
    # edge (0.50) blocks it. The old rule stepped back by 0.03 to 0.47, which let
    # it through to the model, so the recommendation must stay above 0.48.
    rows = [
        case("answerable", [0.9]),
        case("answerable", [0.5]),
        case("unanswerable", [0.48]),
    ]

    result = recommend(rows, top_k=5)

    assert result["recommended"] == 0.49  # middle of 0.48 and 0.50
    assert result["at_recommended"]["off_topic_passed"] == 0.0
    assert result["at_recommended"]["hit_rate"] == 1.0


def test_junk_that_scores_like_real_answers_is_reported_as_not_separable():
    rows = [case("answerable", [0.5]), case("unanswerable", [0.6])]

    assert recommend(rows, top_k=5)["separable"] is False


def test_offline_calibration_produces_a_complete_report(db_session):
    report = run_calibration(load_cases(), load_corpus(), mode="offline", top_k=5, db=db_session)

    json.dumps(report)

    assert report["embedder"] == "HashEmbedder"
    assert report["questions"] == len(load_cases())
    assert 0.0 <= report["recommended"] <= 0.9
    assert report["at_recommended"]["hit_rate"] >= 0.95
    assert report["at_recommended"]["off_topic_passed"] == 0.0


def test_the_command_prints_a_recommendation_and_can_save_the_numbers(tmp_path, capsys, db_session):
    saved = tmp_path / "calibration.json"

    assert main(["--mode", "offline", "--json", str(saved)]) == 0

    assert "RETRIEVAL_MIN_SCORE=" in capsys.readouterr().out
    assert "recommended" in json.loads(saved.read_text())


def test_a_clean_gap_gets_a_cutoff_in_the_middle_of_it():
    # Your real numbers from BGE-small: junk tops out at 0.474, real answers start at 0.552.
    rows = [
        case("answerable", [0.552]),
        case("answerable", [0.716]),
        case("answerable", [0.864]),
        case("unanswerable", [0.432]),
        case("unanswerable", [0.474]),
        case("restricted", [0.456]),
        case("restricted", [0.596]),
    ]

    result = recommend(rows, top_k=5)

    assert result["separable"] is True
    assert result["recommended"] == 0.51
    assert result["at_recommended"]["hit_rate"] == 1.0
    assert result["at_recommended"]["off_topic_passed"] == 0.0


def test_overlapping_scores_fall_back_to_the_edge_rule():
    rows = [
        case("answerable", [0.9]),
        case("answerable", [0.6]),
        case("unanswerable", [0.7]),
    ]

    result = recommend(rows, top_k=5)

    assert result["separable"] is False
    assert 0.0 < result["recommended"] <= 0.6
