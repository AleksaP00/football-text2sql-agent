"""Check SQL before it reaches the database."""

import re
from dataclasses import dataclass

_READ_QUERY_START = re.compile(r"\s*(select|with)\b", re.IGNORECASE)


@dataclass(frozen=True)
class GuardResult:
    """Decision of the guard: the SQL to run, or the reason for rejecting it."""

    ok: bool
    sql: str
    reason: str | None = None


def check_sql(sql: str) -> GuardResult:
    """Accept only queries that start with SELECT or WITH."""
    if _READ_QUERY_START.match(sql):
        return GuardResult(ok=True, sql=sql)
    return GuardResult(ok=False, sql=sql, reason="Only SELECT queries are allowed.")
