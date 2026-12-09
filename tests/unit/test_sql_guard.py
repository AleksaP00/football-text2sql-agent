import pytest

from text2sql.schema import VIEWS
from text2sql.sql_guard import check_sql

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM v_matches",
        "  select * from V_Teams  ",
        "SELECT * FROM public.v_teams",
        "SELECT 1;",
        "SELECT * FROM v_teams; -- trailing comment",
        "WITH t AS (SELECT team FROM v_team_matches) SELECT * FROM t",
        "WITH a AS (SELECT * FROM v_teams), b AS (SELECT * FROM a) SELECT * FROM b",
        "WITH RECURSIVE n AS (SELECT 1 AS i UNION ALL SELECT i + 1 FROM n WHERE i < 3) "
        "SELECT * FROM n",
        "SELECT * FROM (SELECT league FROM v_leagues) AS sub",
        "SELECT league FROM v_leagues UNION SELECT league FROM v_matches",
        "SELECT * FROM v_teams t JOIN v_matches m ON m.home_team = t.team_name",
        "SELECT * FROM v_leagues, LATERAL (SELECT 1) AS one",
        "SELECT team_name FROM v_teams WHERE team_name ILIKE '%barcelona%'",
        "SELECT ROUND(AVG(home_goals), 2), COUNT(*) FROM v_matches GROUP BY season",
        "SELECT RANK() OVER (ORDER BY overall_rating DESC NULLS LAST) FROM v_player_ratings",
        "SELECT * FROM v_teams WHERE team_name = 'DROP TABLE'",
    ],
)
def test_accepts_read_queries(sql: str) -> None:
    result = check_sql(sql)

    assert result.ok, result.reason
    assert result.reason is None


@pytest.mark.parametrize(
    "sql",
    [
        # not a SELECT
        "DROP TABLE v_matches",
        "dRoP vIeW v_teams",
        "DELETE FROM v_teams",
        "UPDATE v_teams SET team_name = 'x'",
        "INSERT INTO v_teams (team_id) VALUES (1)",
        "TRUNCATE v_teams",
        "CREATE TABLE intruder (id int)",
        "ALTER ROLE agent_ro SUPERUSER",
        "GRANT SELECT ON match TO agent_ro",
        "SET default_transaction_read_only = off",
        "EXPLAIN ANALYZE DELETE FROM v_teams",
        "COPY v_teams TO '/tmp/teams.csv'",
        "VALUES (1)",
        # a write hidden inside a SELECT
        "WITH gone AS (DELETE FROM v_teams RETURNING *) SELECT * FROM gone",
        "SELECT * INTO copy_of_teams FROM v_teams",
        "SELECT * FROM v_teams FOR UPDATE",
    ],
)
def test_rejects_everything_but_reading(sql: str) -> None:
    result = check_sql(sql)

    assert not result.ok
    assert result.reason == "Only SELECT queries are allowed."


@pytest.mark.parametrize(
    "sql",
    [
        "",
        "   ",
        "-- only a comment",
        "SELECT 1; DROP TABLE v_matches",
        "SELECT 1; SELECT 2",
        "SELECT * FROM v_teams; /* hidden */ DELETE FROM v_teams",
    ],
)
def test_requires_exactly_one_statement(sql: str) -> None:
    result = check_sql(sql)

    assert not result.ok
    assert result.reason == "Send exactly one SQL statement."


@pytest.mark.parametrize("sql", ["SELECT * FROM", "SELECT 'unfinished", "SELECT ((1)"])
def test_rejects_invalid_sql(sql: str) -> None:
    result = check_sql(sql)

    assert not result.ok
    assert result.reason == "The SQL could not be parsed."


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM match",
        "SELECT * FROM public.match",
        'SELECT * FROM "V_Teams"',
        "SELECT * FROM other.v_teams",
        "SELECT * FROM other.public.v_teams",
        "SELECT * FROM pg_user",
        "SELECT * FROM pg_catalog.pg_shadow",
        "SELECT * FROM information_schema.tables",
        "TABLE match",
        "SELECT * FROM ONLY match",
        "SELECT (SELECT count(*) FROM player) FROM v_teams",
        "SELECT * FROM v_teams WHERE team_id IN (SELECT id FROM team)",
        "SELECT * FROM (v_teams CROSS JOIN match)",
        "SELECT league FROM v_leagues UNION SELECT name FROM league",
        "WITH t AS (SELECT * FROM player) SELECT * FROM t",
        # a CTE name must not unlock the raw table of the same name elsewhere
        "WITH match AS (SELECT * FROM match) SELECT * FROM match",
        "SELECT * FROM match, (WITH match AS (SELECT 1) SELECT * FROM match) AS sub",
        "WITH a AS (SELECT * FROM team), team AS (SELECT 1) SELECT * FROM a",
    ],
)
def test_rejects_tables_that_are_not_views(sql: str) -> None:
    result = check_sql(sql)

    assert not result.ok
    assert result.reason is not None
    assert all(view in result.reason for view in VIEWS)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT pg_sleep(60)",
        "SELECT PG_SLEEP(60)",
        'SELECT "pg_sleep"(60)',
        "SELECT pg_catalog.pg_sleep(60)",
        "SELECT * FROM v_teams WHERE pg_sleep(60) IS NULL",
        "SELECT * FROM pg_sleep(60)",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT pg_terminate_backend(1)",
        "SELECT lo_import('/etc/passwd')",
        "SELECT * FROM v_teams, LATERAL dblink('dbname=x', 'SELECT 1') AS t(a int)",
        "SELECT set_config('statement_timeout', '0', false)",
        "SELECT current_setting('data_directory')",
        "SELECT query_to_xml('SELECT * FROM match', true, true, '')",
    ],
)
def test_rejects_forbidden_functions(sql: str) -> None:
    result = check_sql(sql)

    assert not result.ok
    assert result.reason is not None
    assert "is not allowed" in result.reason


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM generate_series(1, 1000000000)",
        "SELECT * FROM unnest(ARRAY[1, 2]) AS u",
        "SELECT * FROM v_teams CROSS JOIN generate_series(1, 1000) AS g",
    ],
)
def test_rejects_functions_as_row_sources(sql: str) -> None:
    result = check_sql(sql)

    assert not result.ok
    assert result.reason == "Functions cannot be used in FROM. Read from the views."


def test_adds_limit_one_row_above_the_maximum() -> None:
    assert check_sql("SELECT * FROM v_teams").sql == "SELECT * FROM v_teams LIMIT 201"
    assert check_sql("SELECT * FROM v_teams", max_rows=10).sql.endswith("LIMIT 11")


def test_adds_limit_to_the_whole_union() -> None:
    result = check_sql("SELECT league FROM v_leagues UNION SELECT league FROM v_matches")

    assert result.sql.endswith("FROM v_matches LIMIT 201")


@pytest.mark.parametrize("limit", ["LIMIT 5", "LIMIT 1000", "FETCH FIRST 5 ROWS ONLY"])
def test_keeps_the_existing_limit(limit: str) -> None:
    sql = f"SELECT * FROM v_teams {limit}"

    assert check_sql(sql).sql == sql


def test_limit_in_a_subquery_does_not_count() -> None:
    result = check_sql("SELECT * FROM (SELECT * FROM v_teams LIMIT 5) AS s")

    assert result.sql.endswith("AS s LIMIT 201")


def test_comments_are_removed() -> None:
    result = check_sql("SELECT * /* a */ FROM v_teams -- b")

    assert result.sql == "SELECT * FROM v_teams LIMIT 201"


def test_rejected_query_is_returned_unchanged() -> None:
    assert check_sql("DROP TABLE v_matches").sql == "DROP TABLE v_matches"
