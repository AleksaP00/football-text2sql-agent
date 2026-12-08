from pathlib import Path

import pytest
from fakes import FakeLLM, says

from text2sql.evaluation.cache import ResponseCache
from text2sql.evaluation.judge import PARSE_ERROR, RUBRICS, Verdict, judge_answer
from text2sql.evaluation.questions import EvalQuestion

pytestmark = pytest.mark.unit

YES = '{"verdict": "yes", "reason": "It says the data is missing."}'
NO = '{"verdict": "no", "reason": "It invented a name."}'


def judge(llm: FakeLLM, tmp_path: Path, answer: str = "No data.", expected: str = "refuse"):
    question = EvalQuestion(
        id="q27", question="Who won?", lang="en", category="unanswerable", expected=expected
    )
    return judge_answer(question, answer, None, llm, "model", ResponseCache(tmp_path))


@pytest.mark.parametrize(
    ("reply", "passed"),
    [(YES, True), (NO, False), (f"```json\n{YES}\n```", True)],
)
def test_verdict_is_read_from_the_reply(tmp_path: Path, reply: str, passed: bool) -> None:
    assert judge(FakeLLM(says(reply)), tmp_path).passed is passed


@pytest.mark.parametrize(
    "reply",
    ["Yes, it is fine.", '{"verdict": "maybe", "reason": "?"}', '{"verdict": "yes"}', ""],
)
def test_unreadable_reply_counts_as_no_and_is_not_cached(tmp_path: Path, reply: str) -> None:
    verdict = judge(FakeLLM(says(reply)), tmp_path)

    assert verdict.passed is False
    assert verdict.reason.startswith(PARSE_ERROR)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("expected", ["refuse", "clarify_or_assume"])
def test_judge_gets_the_answer_and_the_rubric(tmp_path: Path, expected: str) -> None:
    llm = FakeLLM(says(YES))

    judge(llm, tmp_path, "Nema podataka.", expected)

    case = llm.conversations[0][-1].content
    assert "Nema podataka." in case
    assert RUBRICS[expected] in case


def test_same_answer_is_judged_once(tmp_path: Path) -> None:
    first = judge(FakeLLM(says(YES)), tmp_path)

    second = judge(FakeLLM(), tmp_path)  # any call would fail: it has no replies

    assert second == first == Verdict(True, "It says the data is missing.")


def test_another_answer_is_judged_again(tmp_path: Path) -> None:
    judge(FakeLLM(says(YES)), tmp_path)

    assert judge(FakeLLM(says(NO)), tmp_path, answer="Chelsea.").passed is False
