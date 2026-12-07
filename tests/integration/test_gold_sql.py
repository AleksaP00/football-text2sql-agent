"""Every gold query runs as the agent's database user. Needs `make up` and `make load`."""

from collections.abc import Iterator
from pathlib import Path

import pytest

from text2sql.config import get_settings
from text2sql.db import Database
from text2sql.evaluation.questions import EvalQuestion, load_questions
from text2sql.sql_guard import check_sql

pytestmark = pytest.mark.integration

QUESTIONS = load_questions(Path(__file__).parents[2] / "eval" / "questions.yaml")


@pytest.fixture(scope="module")
def db() -> Iterator[Database]:
    database = Database(get_settings().agent_database_url.get_secret_value())
    yield database
    database.dispose()


@pytest.mark.parametrize(
    "question", [q for q in QUESTIONS if q.expected == "answer"], ids=lambda q: q.id
)
def test_gold_sql_returns_rows(db: Database, question: EvalQuestion) -> None:
    assert question.gold_sql, f"{question.id} has no gold_sql yet"

    result = db.execute_readonly(check_sql(question.gold_sql).sql)

    assert result.error is None
    assert result.rows
    assert not result.truncated
    print(question.id, result.columns, result.rows)  # noqa: T201  (shown with: pytest -s)
