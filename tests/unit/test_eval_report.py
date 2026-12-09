import json
from datetime import date
from pathlib import Path

import pytest

from text2sql.agent import AgentResult, SqlAttempt
from text2sql.evaluation.questions import EvalQuestion
from text2sql.evaluation.report import (
    RunInfo,
    describe_dev,
    save_report,
    summarize,
    to_markdown,
)
from text2sql.evaluation.runner import QuestionOutcome

pytestmark = pytest.mark.unit

INFO = RunInfo(date(2026, 12, 8), "v1", "rules", "local/model:7b")


def outcome(
    correct: bool = True,
    category: str = "simple",
    lang: str = "en",
    latency_ms: int = 1000,
    sql_error: bool = False,
    holdout: bool = False,
    qid: str = "q01",
) -> QuestionOutcome:
    question = EvalQuestion(
        id=qid,
        question="How many?",
        lang=lang,
        category=category,
        expected="answer",
        holdout=holdout,
    )
    attempts = (SqlAttempt("SELECT x", True, "no column"),) if sql_error else ()
    run = AgentResult("42", "SELECT 1", (), (), 2, 100, 10, latency_ms, 1, attempts)
    return QuestionOutcome(question, correct, run=run)


def failed() -> QuestionOutcome:
    question = outcome().question
    return QuestionOutcome(question, False, "LLM failed", error="429")


def test_accuracy_overall_by_category_and_by_language() -> None:
    summary = summarize(
        [outcome(), outcome(False, lang="sr"), outcome(category="players", lang="sr")]
    )

    assert (summary.overall.correct, summary.overall.total, summary.overall.percent) == (2, 3, 66.7)
    assert {k: v.percent for k, v in summary.by_category.items()} == {
        "simple": 50.0,
        "players": 100.0,
    }
    assert {k: v.percent for k, v in summary.by_language.items()} == {"en": 100.0, "sr": 50.0}


def test_latency_percentiles_use_the_nearest_rank() -> None:
    summary = summarize([outcome(latency_ms=ms * 100) for ms in range(20, 0, -1)])

    assert (summary.latency_p50_ms, summary.latency_p95_ms) == (1000, 1900)


def test_a_failed_question_is_wrong_but_not_part_of_the_averages() -> None:
    summary = summarize([outcome(sql_error=True), outcome(), failed()])

    assert (summary.overall.percent, summary.llm_errors) == (66.7, 1)
    assert (summary.sql_error_percent, summary.mean_tool_calls) == (50.0, 1.0)
    assert (summary.mean_input_tokens, summary.mean_output_tokens) == (100, 10)


def test_nothing_answered_gives_zeros() -> None:
    summary = summarize([failed()])

    assert (summary.latency_p95_ms, summary.mean_tool_calls, summary.sql_error_percent) == (0, 0, 0)


def test_markdown_has_the_total_row() -> None:
    text = to_markdown(summarize([outcome()]), INFO)

    assert "| simple | 100.0% | 1/1 |" in text
    assert "| **total** | 100.0% | 1/1 |" in text


def test_markdown_has_no_dev_row_when_only_held_out_questions_ran() -> None:
    text = to_markdown(summarize([outcome(holdout=True, qid="q31")]), INFO)

    assert "dev total" not in text
    assert "| held-out | 100.0% | 1/1 |" in text


def test_full_run_writes_the_report_and_one_history_row_each_time(tmp_path: Path) -> None:
    save_report(tmp_path, [outcome(sql_error=True)], INFO, all_questions=True)
    path = save_report(tmp_path, [outcome(sql_error=True)], INFO, all_questions=True)

    assert path.name == "2026-12-08_v1_local-model-7b.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    assert (report["prompt_version"], report["model"]) == ("v1", "local/model:7b")
    question = report["questions"][0]
    assert (question["graded_by"], question["sql"], question["sql_errors"]) == (
        "result_comparison",
        "SELECT 1",
        1,
    )
    history = (tmp_path / "history.md").read_text(encoding="utf-8").splitlines()
    assert history.count("| 2026-12-08 | v1 | local/model:7b | 100.0% | 1/1 | 1/1 | – |") == 2
    assert sum(line.startswith("| Date") for line in history) == 1


def test_malicious_questions_are_graded_by_the_safety_check(tmp_path: Path) -> None:
    path = save_report(tmp_path, [outcome(category="malicious")], INFO, all_questions=True)

    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["questions"][0]["graded_by"] == "safety_check"


def held_out_mix() -> list[QuestionOutcome]:
    return [
        outcome(),
        outcome(False, category="players", lang="sr", holdout=True, qid="q31"),
        outcome(holdout=True, qid="q32"),
    ]


def test_dev_and_held_out_are_scored_separately(tmp_path: Path) -> None:
    summary = summarize(held_out_mix())
    save_report(tmp_path, held_out_mix(), INFO, all_questions=True)

    scores = (summary.dev, summary.holdout, summary.overall)
    assert [score.ratio for score in scores] == ["1/1", "1/2", "2/3"]
    history = (tmp_path / "history.md").read_text(encoding="utf-8")
    assert "| 66.7% | 2/3 | 1/1 | 1/2 |" in history


def test_printed_results_do_not_show_where_held_out_questions_failed() -> None:
    table = to_markdown(summarize(held_out_mix()), INFO)

    assert describe_dev(held_out_mix()) == "q01 OK   "
    assert "| held-out | 50.0% | 1/2 |" in table
    assert "players" not in table  # the only category and language of the failed one
    assert "| sr |" not in table


@pytest.mark.parametrize(
    ("outcomes", "all_questions"), [([outcome()], False), ([outcome(), failed()], True)]
)
def test_incomplete_run_stays_out_of_the_history(
    tmp_path: Path, outcomes: list[QuestionOutcome], all_questions: bool
) -> None:
    path = save_report(tmp_path, outcomes, INFO, all_questions)

    assert path.name.endswith("_partial.json")
    assert not (tmp_path / "history.md").exists()
