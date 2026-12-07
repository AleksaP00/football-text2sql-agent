"""Decide whether the agent's query result answers the same thing as the gold result."""

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from itertools import permutations
from typing import Any

from text2sql.db import QueryResult

TWO_DECIMALS = Decimal("0.01")

Row = tuple[Any, ...]


@dataclass(frozen=True)
class Comparison:
    """The verdict, and for a mismatch why it was rejected."""

    match: bool
    reason: str = ""


def compare_results(
    gold: QueryResult, agent: QueryResult, order_matters: bool = False
) -> Comparison:
    """Execution accuracy: compare the data, never the SQL text.

    Column names are ignored and the agent may return extra columns. Every gold
    column must be matched by a different agent column, with the values staying
    on the same rows.
    """
    if agent.error is not None:
        return Comparison(False, f"query failed: {agent.error}")
    if agent.truncated:
        return Comparison(False, "result was truncated")
    if len(agent.rows) != len(gold.rows):
        return Comparison(False, f"expected {len(gold.rows)} rows, got {len(agent.rows)}")
    if len(agent.columns) < len(gold.columns):
        return Comparison(False, f"expected {len(gold.columns)} columns, got {len(agent.columns)}")

    expected = _normalize(gold.rows)
    actual = _normalize(agent.rows)
    for picked in _column_choices(len(gold.columns), len(agent.columns)):
        projected = [tuple(row[i] for i in picked) for row in actual]
        if _same_rows(expected, projected, order_matters):
            return Comparison(True)
    return Comparison(False, "values differ")


def _column_choices(needed: int, available: int) -> Iterator[tuple[int, ...]]:
    """Every way to pick a different agent column for each gold column.

    Trying them all is fine here: results have only a handful of columns.
    """
    return permutations(range(available), needed)


def _same_rows(expected: list[Row], actual: list[Row], order_matters: bool) -> bool:
    if order_matters:
        return expected == actual
    return Counter(expected) == Counter(actual)  # keeps how often each row appears


def _normalize(rows: tuple[Row, ...]) -> list[Row]:
    return [tuple(_value(value) for value in row) for row in rows]


def _value(value: Any) -> Any:
    """Make equal answers compare equal: 3, 3.0 and Decimal("3.00") are one number."""
    if value is None:
        return None
    if isinstance(value, bool):  # checked first, because True == 1 in Python
        return ("bool", value)
    if isinstance(value, int | float | Decimal):
        number = Decimal(str(value))
        if not number.is_finite():
            return str(number)
        return number.quantize(TWO_DECIMALS, rounding=ROUND_HALF_UP)
    return str(value)
