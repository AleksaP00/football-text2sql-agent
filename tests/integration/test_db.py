"""Query execution against the real database. Needs `make up` and `make load`."""

from collections.abc import Iterator

import pytest
from sqlalchemy.exc import OperationalError

from text2sql.config import get_settings
from text2sql.db import Database

pytestmark = pytest.mark.integration

MAX_ROWS = 5


def agent_url() -> str:
    return get_settings().agent_database_url.get_secret_value()


@pytest.fixture(scope="module")
def db() -> Iterator[Database]:
    database = Database(agent_url(), max_rows=MAX_ROWS, statement_timeout=1)
    yield database
    database.dispose()


def test_returns_columns_and_rows(db: Database) -> None:
    result = db.execute_readonly("SELECT count(*) AS matches FROM v_matches")

    assert result.error is None
    assert result.columns == ("matches",)
    assert result.rows == ((25_979,),)
    assert result.row_count == 1
    assert not result.truncated


@pytest.mark.parametrize(("available", "truncated"), [(MAX_ROWS, False), (MAX_ROWS + 1, True)])
def test_keeps_at_most_max_rows(db: Database, available: int, truncated: bool) -> None:
    result = db.execute_readonly(f"SELECT * FROM generate_series(1, {available})")

    assert result.row_count == len(result.rows) == MAX_ROWS
    assert result.truncated is truncated


def test_percent_and_colon_are_not_treated_as_parameters(db: Database) -> None:
    result = db.execute_readonly(
        "SELECT ':name' AS label, 7 % 4 AS rest, count(*)::int AS teams "
        "FROM v_teams WHERE team_name ILIKE '%barcelona%'"
    )

    assert result.error is None
    assert result.rows == ((":name", 3, 1),)


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("SELECT goals FROM v_matches", 'column "goals" does not exist'),
        ("SELECT 1 / (team_id - team_id) FROM v_teams", "division by zero"),
        ("SELECT pg_sleep(3)", "statement timeout"),
        ("SELECT * FROM match", "permission denied"),
        ("SELECT 1; SELECT 2", "cannot insert multiple commands"),
        ("DELETE FROM v_teams", "syntax error"),
    ],
)
def test_query_errors_are_returned_not_raised(db: Database, sql: str, message: str) -> None:
    result = db.execute_readonly(sql)

    assert result.error is not None
    assert message in result.error
    assert result.rows == ()


def test_works_again_after_a_failed_query(db: Database) -> None:
    db.execute_readonly("SELECT nonsense")

    assert db.execute_readonly("SELECT 1").rows == ((1,),)


def test_unreachable_database_raises() -> None:
    database = Database("postgresql+psycopg://nobody:nothing@127.0.0.1:1/none")

    with pytest.raises(OperationalError):
        database.execute_readonly("SELECT 1")
