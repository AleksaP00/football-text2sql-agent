"""Check SQL before it reaches the database.

This is the second line of defense. The first one is the database itself, where the
agent_ro role has no privileges beyond reading the views.
"""

from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from text2sql.schema import VIEWS

DIALECT = "postgres"

# Nodes that change something, or that the parser did not understand (Command)
_WRITE_NODES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.TruncateTable,
    exp.Copy,
    exp.Set,
    exp.Command,
    exp.Into,  # SELECT ... INTO creates a table
    exp.Lock,  # SELECT ... FOR UPDATE locks rows
)
# Server administration, files, large objects and connections to other databases
_FORBIDDEN_PREFIXES = ("pg_", "lo_", "dblink")
# set_config and current_setting reach server settings; ts_stat runs SQL given as text
_FORBIDDEN_FUNCTIONS = frozenset(
    {"set_config", "current_setting", "ts_stat", "nextval", "setval", "currval"}
)
# query_to_xml and its relatives also run SQL given as text, past the table check
_FORBIDDEN_FRAGMENT = "_to_xml"
_ONLY_SELECT = "Only SELECT queries are allowed."


@dataclass(frozen=True)
class GuardResult:
    """Decision of the guard: the SQL to run, or the reason for rejecting it."""

    ok: bool
    sql: str
    reason: str | None = None


def check_sql(sql: str, max_rows: int = 200) -> GuardResult:
    """Accept a single SELECT that reads only the allowed views.

    An accepted query is returned as rebuilt from the parsed tree, so the database
    runs exactly what was checked. A query without a LIMIT gets one, a row above
    max_rows, so the caller can still tell that rows were cut off.
    """
    try:
        parsed = sqlglot.parse(sql, read=DIALECT)
        # Empty statements and comments after the last ";" are not statements
        statements = [s for s in parsed if s is not None and not isinstance(s, exp.Semicolon)]
        if len(statements) != 1:
            return _reject(sql, "Send exactly one SQL statement.")
        query = statements[0]
        if not isinstance(query, exp.Select | exp.SetOperation) or query.find(*_WRITE_NODES):
            return _reject(sql, _ONLY_SELECT)
        reason = _find_problem(query)
        if reason is not None:
            return _reject(sql, reason)
        if query.args.get("limit") is None:
            query = query.limit(max_rows + 1)
        return GuardResult(ok=True, sql=query.sql(dialect=DIALECT, comments=False))
    except (SqlglotError, RecursionError):
        return _reject(sql, "The SQL could not be parsed.")


def _reject(sql: str, reason: str) -> GuardResult:
    return GuardResult(ok=False, sql=sql, reason=reason)


def _find_problem(query: exp.Expr) -> str | None:
    """Return why the query reads something it may not, or None if it is fine."""
    for function in query.find_all(exp.Func):
        name = _function_name(function)
        if _is_forbidden(name):
            return f"Function {name} is not allowed."
    for source in query.find_all(exp.From, exp.Join):
        if not _is_plain_source(source.this):
            return "Functions cannot be used in FROM. Read from the views."
    for table in query.find_all(exp.Table):
        if isinstance(table.this, exp.Identifier) and not _is_allowed_table(table):
            allowed = ", ".join(VIEWS)
            return f"Table {table.name} is not available. Use only these views: {allowed}."
    return None


def _function_name(function: exp.Func) -> str:
    name = function.name if isinstance(function, exp.Anonymous) else function.sql_name()
    return name.lower()


def _is_forbidden(name: str) -> bool:
    return (
        name.startswith(_FORBIDDEN_PREFIXES)
        or name in _FORBIDDEN_FUNCTIONS
        or _FORBIDDEN_FRAGMENT in name
    )


def _is_plain_source(source: exp.Expr) -> bool:
    """A table name, a subquery or a list of values; not a function that makes rows."""
    if isinstance(source, exp.Lateral):
        source = source.this
    if isinstance(source, exp.Table):
        return isinstance(source.this, exp.Identifier)
    return isinstance(source, exp.Subquery | exp.Values)


def _is_allowed_table(table: exp.Table) -> bool:
    name = _identifier_name(table.this)
    if table.catalog:
        return False
    if table.db:
        return table.db == "public" and name in VIEWS
    return name in VIEWS or name in _visible_ctes(table)


def _identifier_name(identifier: exp.Identifier) -> str:
    """The name as Postgres reads it: lower case unless it was written in quotes."""
    return identifier.this if identifier.quoted else identifier.this.lower()


def _visible_ctes(node: exp.Expr) -> set[str]:
    """Names from WITH clauses that apply at this place in the query.

    Collecting every CTE name in the query would be wrong: a CTE called "match" in one
    subquery would make the raw table "match" look allowed everywhere else.
    """
    names: set[str] = set()
    while node.parent is not None:
        parent = node.parent
        if isinstance(parent, exp.With):
            # Inside a CTE only the earlier ones exist, plus itself if RECURSIVE
            position = parent.expressions.index(node)
            end = position + 1 if parent.args.get("recursive") else position
            names.update(_cte_name(cte) for cte in parent.expressions[:end])
        else:
            for child in parent.args.values():
                if isinstance(child, exp.With) and child is not node:
                    names.update(_cte_name(cte) for cte in child.expressions)
        node = parent
    return names


def _cte_name(cte: exp.CTE) -> str:
    return _identifier_name(cte.args["alias"].this)
