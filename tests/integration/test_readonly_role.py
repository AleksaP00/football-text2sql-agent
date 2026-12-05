"""What the agent_ro role may and may not do. Needs `make up` and `make load`."""

from collections.abc import Iterator

import pytest
from psycopg import errors
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

from text2sql.config import get_settings

pytestmark = pytest.mark.integration

VIEWS = ["v_matches", "v_team_matches", "v_teams", "v_leagues", "v_player_ratings"]
RAW_TABLES = ["country", "league", "team", "match", "player", "player_attributes"]


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    engine = create_engine(get_settings().agent_database_url.get_secret_value())
    yield engine
    engine.dispose()


@pytest.fixture
def agent(engine: Engine) -> Iterator[Connection]:
    with engine.connect() as connection:
        yield connection


@pytest.mark.parametrize("view", VIEWS)
def test_can_read_views(agent: Connection, view: str) -> None:
    assert agent.execute(text(f"SELECT count(*) FROM {view}")).scalar_one() > 0


@pytest.mark.parametrize("table", RAW_TABLES)
def test_cannot_read_raw_tables(agent: Connection, table: str) -> None:
    with pytest.raises(DBAPIError) as error:
        agent.execute(text(f"SELECT * FROM {table} LIMIT 1"))

    assert isinstance(error.value.orig, errors.InsufficientPrivilege)


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM v_teams",
        "DELETE FROM match",
        "TRUNCATE match",
        "DROP VIEW v_matches",
        "DROP TABLE match",
        "CREATE TABLE intruder (id int)",
    ],
)
def test_cannot_write_even_with_read_only_switched_off(agent: Connection, statement: str) -> None:
    # These go straight to the database, as if the SQL guard had been bypassed.
    # The role can also switch read-only off itself, so missing privileges must stop the write
    agent.execute(text("SET transaction_read_only = off"))

    with pytest.raises(DBAPIError) as error:
        agent.execute(text(statement))

    assert isinstance(error.value.orig, errors.InsufficientPrivilege)


@pytest.mark.parametrize(
    ("setting", "expected"),
    [("default_transaction_read_only", "on"), ("statement_timeout", "5s")],
)
def test_role_defaults(agent: Connection, setting: str, expected: str) -> None:
    assert agent.execute(text(f"SHOW {setting}")).scalar_one() == expected


def test_connection_limit(agent: Connection) -> None:
    query = text("SELECT rolconnlimit FROM pg_roles WHERE rolname = current_user")

    assert agent.execute(query).scalar_one() == 5
