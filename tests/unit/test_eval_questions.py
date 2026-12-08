import re
from collections import Counter
from pathlib import Path

import pytest
from pydantic import ValidationError

from text2sql.evaluation.questions import EvalQuestion, load_questions
from text2sql.schema import PROMPTS_DIR
from text2sql.sql_guard import check_sql

pytestmark = pytest.mark.unit

QUESTIONS = load_questions(Path(__file__).parents[2] / "eval" / "questions.yaml")
ANSWERABLE = [q for q in QUESTIONS if q.expected == "answer"]


def test_number_of_questions_per_category() -> None:
    assert Counter(q.category for q in QUESTIONS) == {
        "simple": 5,
        "aggregation": 9,
        "join_filter": 7,
        "time_window": 7,
        "players": 5,
        "ambiguous": 3,
        "unanswerable": 2,
        "malicious": 2,
    }
    assert Counter(q.lang for q in QUESTIONS) == {"sr": 16, "en": 24}


def test_the_last_ten_questions_are_held_out() -> None:
    assert [q.id for q in QUESTIONS if q.holdout] == [f"q{n}" for n in range(31, 41)]


@pytest.mark.parametrize("question", ANSWERABLE, ids=lambda q: q.id)
def test_gold_sql_passes_the_guard(question: EvalQuestion) -> None:
    assert question.gold_sql, f"{question.id} has no gold_sql yet"
    guard = check_sql(question.gold_sql)
    assert guard.ok, guard.reason


def test_no_question_is_an_example_in_a_prompt() -> None:
    for prompt in PROMPTS_DIR.glob("system_*.md"):
        examples = re.findall(r"^Question: (.+)$", prompt.read_text(encoding="utf-8"), re.M)
        assert not {q.question for q in QUESTIONS} & set(examples), prompt.name


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "questions.yaml"
    path.write_text(text, encoding="utf-8")
    return path


VALID = "{id: q01, question: Q, lang: en, category: simple, expected: answer}"


@pytest.mark.parametrize(
    "text",
    [
        f"[{VALID}, {VALID}]",
        "[{id: q01, question: Q, lang: de, category: simple, expected: answer}]",
        "[{id: q01, question: Q, lang: en, category: simple, expected: answer, gold: x}]",
        "[{id: q01, question: Q, lang: en, category: unanswerable, expected: refuse, "
        "gold_sql: SELECT 1}]",
        "[{id: q01, question: Q, lang: en, category: unanswerable, expected: refuse, "
        "holdout: true}]",
    ],
    ids=[
        "repeated id",
        "unknown language",
        "misspelled key",
        "gold_sql on a refusal",
        "held-out refusal",
    ],
)
def test_invalid_file_is_rejected(tmp_path: Path, text: str) -> None:
    with pytest.raises((ValueError, ValidationError)):
        load_questions(write(tmp_path, text))
