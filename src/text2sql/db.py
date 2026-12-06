"""Run SQL written by the model, always as the read-only database user."""

from dataclasses import dataclass
from typing import Any

import psycopg
from sqlalchemy import Connection, create_engine
from sqlalchemy.exc import DBAPIError

# The agent_ro role has CONNECTION LIMIT 5, so the pool must never ask for more
POOL_SIZE = 2
MAX_OVERFLOW = 3
CONNECT_TIMEOUT = 5  # seconds; without it an unreachable server can hang a request


@dataclass(frozen=True)
class QueryResult:
    """Rows of a successful query, or the error message of a failed one."""

    columns: tuple[str, ...] = ()
    rows: tuple[tuple[Any, ...], ...] = ()
    row_count: int = 0  # number of rows in `rows`
    truncated: bool = False  # True if the query had more rows than we kept
    error: str | None = None


class Database:
    """A small pool of read-only connections."""

    max_rows: int = 200

    def __init__(self, url: str, max_rows: int = 200, statement_timeout: int = 5) -> None:
        self.max_rows = max_rows
        self._engine = create_engine(
            url,
            pool_size=POOL_SIZE,
            max_overflow=MAX_OVERFLOW,
            pool_pre_ping=True,  # replace connections broken by a database restart
            connect_args={
                "options": f"-c statement_timeout={statement_timeout}s",
                "connect_timeout": CONNECT_TIMEOUT,
            },
        )

    def execute_readonly(self, sql: str) -> QueryResult:
        """Run one query in a read-only transaction that is always rolled back.

        A mistake in the query is returned in `error`, so the model can fix it.
        A database that cannot be reached raises, because no new SQL would help.
        """
        with self._engine.connect() as connection:
            try:
                return self._fetch(connection, sql)
            except DBAPIError as error:
                if error.connection_invalidated:
                    raise
                return QueryResult(error=_describe(error))

    def dispose(self) -> None:
        """Close all pooled connections."""
        self._engine.dispose()

    def _fetch(self, connection: Connection, sql: str) -> QueryResult:
        options = connection.execution_options(
            postgresql_readonly=True,
            stream_results=True,  # server-side cursor: only fetched rows reach Python
            no_parameters=True,  # keep "%" and ":" in the query as ordinary characters
        )
        with options.exec_driver_sql(sql) as result:
            # One extra row tells us whether something was cut off
            fetched = result.fetchmany(self.max_rows + 1)
            columns = tuple(result.keys())
        rows = tuple(tuple(row) for row in fetched[: self.max_rows])
        return QueryResult(columns, rows, len(rows), truncated=len(fetched) > self.max_rows)


def _describe(error: DBAPIError) -> str:
    """Postgres message and hint, without SQLAlchemy and cursor noise."""
    original = error.orig
    if not isinstance(original, psycopg.Error) or original.diag.message_primary is None:
        return str(original).strip()
    message, hint = original.diag.message_primary, original.diag.message_hint
    return f"{message} Hint: {hint}" if hint else message
