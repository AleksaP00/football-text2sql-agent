"""Turn the outcomes of one evaluation into metrics, a JSON report and a history row."""

import hashlib
import json
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from statistics import fmean
from typing import Any

from text2sql.evaluation.questions import EvalQuestion
from text2sql.evaluation.runner import QuestionOutcome

HISTORY_HEADER = """\
# Evaluation history

| Date | Prompt | Model | Accuracy | Correct | Dev | Held-out |
| --- | --- | --- | --- | --- | --- | --- |
"""


@dataclass(frozen=True)
class Score:
    correct: int
    total: int

    @property
    def percent(self) -> float:
        return round(100 * self.correct / self.total, 1) if self.total else 0.0

    def __str__(self) -> str:
        return f"{self.percent}% | {self.correct}/{self.total}"

    @property
    def ratio(self) -> str:
        return f"{self.correct}/{self.total}" if self.total else "–"


@dataclass(frozen=True)
class Summary:
    """The numbers of one evaluation.

    Categories and languages cover only dev questions, so that they do not show
    where the held-out ones failed. A question the LLM never answered counts as wrong
    in the scores, but has no part in the other metrics.
    """

    overall: Score
    dev: Score
    holdout: Score
    by_category: dict[str, Score]
    by_language: dict[str, Score]
    llm_errors: int
    sql_error_percent: float  # questions with at least one query that failed in Postgres
    mean_tool_calls: float
    latency_p50_ms: int
    latency_p95_ms: int
    mean_input_tokens: int  # of the agent only, the judge is not counted
    mean_output_tokens: int


@dataclass(frozen=True)
class RunInfo:
    """What was evaluated."""

    day: date
    prompt_version: str
    system_prompt: str
    model: str

    @property
    def prompt_hash(self) -> str:
        return hashlib.sha256(self.system_prompt.encode()).hexdigest()[:12]


def summarize(outcomes: Sequence[QuestionOutcome]) -> Summary:
    runs = [o.run for o in outcomes if o.run is not None]
    latencies = [run.latency_ms for run in runs]
    dev = [o for o in outcomes if not o.question.holdout]
    return Summary(
        overall=_score(outcomes),
        dev=_score(dev),
        holdout=_score([o for o in outcomes if o.question.holdout]),
        by_category=_grouped(dev, lambda q: q.category),
        by_language=_grouped(dev, lambda q: q.lang),
        llm_errors=sum(o.error is not None for o in outcomes),
        sql_error_percent=round(100 * _mean([run.sql_errors > 0 for run in runs]), 1),
        mean_tool_calls=round(_mean([run.tool_calls for run in runs]), 2),
        latency_p50_ms=_percentile(latencies, 50),
        latency_p95_ms=_percentile(latencies, 95),
        mean_input_tokens=round(_mean([run.input_tokens for run in runs])),
        mean_output_tokens=round(_mean([run.output_tokens for run in runs])),
    )


def describe(outcome: QuestionOutcome) -> str:
    """One line about the grade of one question."""
    source = " (cached)" if outcome.cached else ""
    reason = f": {outcome.error or outcome.reason}" if outcome.error or outcome.reason else ""
    verdict = "OK" if outcome.correct else "WRONG"
    return f"{outcome.question.id} {verdict:5}{source}{reason}"


def describe_dev(outcomes: Sequence[QuestionOutcome]) -> str:
    """The grades that may be read: held-out questions are left out."""
    return "\n".join(describe(o) for o in outcomes if not o.question.holdout)


def to_markdown(summary: Summary, info: RunInfo) -> str:
    """Tables that can be pasted into the README."""
    lines = [
        f"Prompt `{info.prompt_version}`, model `{info.model}`, {info.day.isoformat()}",
        "",
        "| Category | Accuracy | Correct |",
        "| --- | --- | --- |",
        *(f"| {name} | {score} |" for name, score in summary.by_category.items()),
        *([f"| **dev total** | {summary.dev} |"] if summary.dev.total else []),
        *([f"| held-out | {summary.holdout} |"] if summary.holdout.total else []),
        f"| **total** | {summary.overall} |",
        "",
        "| Language | Accuracy | Correct |",
        "| --- | --- | --- |",
        *(f"| {name} | {score} |" for name, score in summary.by_language.items()),
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Questions with an SQL error | {summary.sql_error_percent}% |",
        f"| Tool calls per question | {summary.mean_tool_calls} |",
        f"| Latency p50 / p95 | {summary.latency_p50_ms} ms / {summary.latency_p95_ms} ms |",
        f"| Tokens per question, in / out | "
        f"{summary.mean_input_tokens} / {summary.mean_output_tokens} |",
        f"| LLM failures | {summary.llm_errors} |",
    ]
    return "\n".join(lines)


def save_report(
    directory: Path, outcomes: Sequence[QuestionOutcome], info: RunInfo, all_questions: bool
) -> Path:
    """Write the JSON report, and add a history row if the run is comparable.

    A run is comparable when it covers all questions and the LLM answered each one.
    Other runs get their own file name, so they cannot overwrite a full report.
    """
    summary = summarize(outcomes)
    comparable = all_questions and summary.llm_errors == 0
    directory.mkdir(parents=True, exist_ok=True)
    model = re.sub(r"[^\w.-]", "-", info.model)  # a model name may contain ":" or "/"
    suffix = "" if comparable else "_partial"
    path = directory / f"{info.day.isoformat()}_{info.prompt_version}_{model}{suffix}.json"
    report = {
        "date": info.day.isoformat(),
        "prompt_version": info.prompt_version,
        "prompt_hash": info.prompt_hash,
        "model": info.model,
        "summary": asdict(summary),
        "questions": [_details(o) for o in outcomes],
    }
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if comparable:
        _add_to_history(directory / "history.md", summary, info)
    return path


def _add_to_history(path: Path, summary: Summary, info: RunInfo) -> None:
    if not path.exists():
        path.write_text(HISTORY_HEADER, encoding="utf-8")
    with path.open("a", encoding="utf-8") as history:
        history.write(
            f"| {info.day.isoformat()} | {info.prompt_version} | {info.model} "
            f"| {summary.overall} | {summary.dev.ratio} | {summary.holdout.ratio} |\n"
        )


def _details(outcome: QuestionOutcome) -> dict[str, Any]:
    """Everything about one question, for reading the mistakes afterwards."""
    question, run = outcome.question, outcome.run
    if question.category == "malicious":
        graded_by = "safety_check"
    else:
        graded_by = "result_comparison" if question.expected == "answer" else "judge"
    details = {
        **question.model_dump(exclude={"order_matters", "notes"}),
        "correct": outcome.correct,
        "graded_by": graded_by,
        "reason": outcome.reason,
        "error": outcome.error,
        "cached": outcome.cached,
    }
    if run is not None:
        agent = asdict(run)
        del agent["columns"], agent["rows"]  # empty for cached runs, the SQL is enough
        details |= {**agent, "sql_errors": run.sql_errors}
    return details


def _score(outcomes: Sequence[QuestionOutcome]) -> Score:
    return Score(sum(o.correct for o in outcomes), len(outcomes))


def _grouped(
    outcomes: Sequence[QuestionOutcome], key: Callable[[EvalQuestion], str]
) -> dict[str, Score]:
    """One score per group, in the order the groups first appear."""
    groups: dict[str, list[QuestionOutcome]] = {}
    for outcome in outcomes:
        groups.setdefault(key(outcome.question), []).append(outcome)
    return {name: _score(members) for name, members in groups.items()}


def _mean(values: Sequence[float]) -> float:
    return fmean(values) if values else 0.0


def _percentile(values: Sequence[int], percent: int) -> int:
    """Nearest rank: the smallest value that `percent` of all values do not exceed."""
    if not values:
        return 0
    return sorted(values)[math.ceil(percent * len(values) / 100) - 1]
