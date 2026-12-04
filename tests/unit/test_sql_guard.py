import pytest

from text2sql.sql_guard import check_sql

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "sql",
    ["SELECT 1", "  select * from v_teams", "\nWITH t AS (SELECT 1) SELECT * FROM t"],
)
def test_accepts_read_queries(sql: str) -> None:
    result = check_sql(sql)

    assert result.ok
    assert result.sql == sql
    assert result.reason is None


@pytest.mark.parametrize(
    "sql",
    ["", "DELETE FROM v_teams", "drop view v_teams", "SELECTED", "UPDATE v_teams SET x = 1"],
)
def test_rejects_everything_else(sql: str) -> None:
    result = check_sql(sql)

    assert not result.ok
    assert result.reason
