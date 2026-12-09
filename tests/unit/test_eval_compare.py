from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from text2sql.db import QueryResult
from text2sql.evaluation.compare import compare_results

pytestmark = pytest.mark.unit


def table(*rows: tuple[Any, ...], truncated: bool = False) -> QueryResult:
    columns = tuple(f"c{i}" for i in range(len(rows[0]) if rows else 1))
    return QueryResult(columns, rows, len(rows), truncated)


GOLD = table(("Ajax", 10), ("PSV", 7))


@pytest.mark.parametrize(
    "agent",
    [
        table(("Ajax", 10), ("PSV", 7)),
        table(("PSV", 7), ("Ajax", 10)),
        table((10, "Ajax"), (7, "PSV")),
        table(("NL", "Ajax", 34, 10), ("NL", "PSV", 34, 7)),
        table(("Ajax", Decimal("10.00")), ("PSV", 7.0)),
        QueryResult(("club", "total"), (("Ajax", 10), ("PSV", 7)), 2),
    ],
    ids=["same", "rows reordered", "columns swapped", "extra columns", "number types", "names"],
)
def test_accepts_the_same_answer(agent: QueryResult) -> None:
    assert compare_results(GOLD, agent).match


@pytest.mark.parametrize(
    "agent",
    [
        table(("Ajax", 10)),
        table(("Ajax", 10), ("PSV", 7), ("AZ", 5)),
        table(("Ajax",), ("PSV",)),
        table(("Ajax", 10), ("PSV", 8)),
        table(("Ajax", 7), ("PSV", 10)),
        table(("Ajax", 10), ("PSV", 7), truncated=True),
        QueryResult(error="column does not exist"),
    ],
    ids=[
        "missing row",
        "extra row",
        "missing column",
        "wrong value",
        "values on the wrong rows",
        "truncated",
        "failed query",
    ],
)
def test_rejects_a_different_answer(agent: QueryResult) -> None:
    comparison = compare_results(GOLD, agent)

    assert not comparison.match
    assert comparison.reason


def test_order_matters_only_when_asked() -> None:
    reordered = table(("PSV", 7), ("Ajax", 10))

    assert compare_results(GOLD, reordered).match
    assert not compare_results(GOLD, reordered, order_matters=True).match
    assert compare_results(GOLD, GOLD, order_matters=True).match


def test_duplicate_rows_are_counted() -> None:
    gold = table((1,), (1,), (2,))

    assert not compare_results(gold, table((1,), (2,), (2,))).match


def test_one_agent_column_cannot_stand_for_two_gold_columns() -> None:
    assert not compare_results(table((3, 3)), table((3,))).match
    assert compare_results(table((3, 3)), table((3, 3))).match


@pytest.mark.parametrize(
    ("gold", "agent", "match"),
    [
        (Decimal("3.1503267973856209"), 3.15, True),
        (Decimal("2.345"), 2.35, True),  # halves round up, as in SQL
        (3.14, 3.16, False),
        (0.4587, 45.87, False),  # a fraction is not a percentage
        (1, True, False),
        (None, None, True),
        (None, 0, False),
        (float("nan"), Decimal("NaN"), True),
        (float("inf"), float("inf"), True),
        (float("inf"), float("-inf"), False),
        (float("nan"), 0, False),
        (date(2014, 10, 25), date(2014, 10, 25), True),
        (date(2014, 10, 25), "2014-10-25", True),
        ("Ajax", "ajax", False),
    ],
)
def test_single_values(gold: Any, agent: Any, match: bool) -> None:
    assert compare_results(table((gold,)), table((agent,))).match is match


def test_empty_results_match() -> None:
    assert compare_results(table(), table()).match
