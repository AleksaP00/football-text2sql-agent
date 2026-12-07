import logging

import pytest
from fakes import COUNT_RESULT, COUNT_SQL, FakeDatabase, FakeLLM, asks_for, says

from text2sql.agent import (
    MAX_ROWS_FOR_MODEL,
    NO_ANSWER,
    SqlAttempt,
    format_result,
    run_agent,
)
from text2sql.db import QueryResult
from text2sql.llm.base import LLMResponse, Message, ToolCall

pytestmark = pytest.mark.unit


# Written the way the guard rebuilds it, because that is what reaches the database
def test_tool_call_then_answer() -> None:
    llm = FakeLLM(asks_for(COUNT_SQL), says("There are 25979 matches."))
    db = FakeDatabase({COUNT_SQL: COUNT_RESULT})

    result = run_agent("How many matches?", llm, db, "rules")

    assert result.answer == "There are 25979 matches."
    assert (result.sql, result.columns, result.rows) == (COUNT_SQL, ("matches",), ((25979,),))
    assert (result.steps, result.input_tokens, result.output_tokens) == (2, 30, 12)
    system, question, request, reply = llm.conversations[1]
    assert (system.content, question.content) == ("rules", "How many matches?")
    assert request.tool_calls[0].id == reply.tool_call_id == "1"
    assert "25979" in reply.content


def test_sql_error_then_corrected_query() -> None:
    wrong = "SELECT goals FROM v_matches LIMIT 201"
    llm = FakeLLM(asks_for(wrong), asks_for(COUNT_SQL, "2"), says("done"))
    db = FakeDatabase(
        {wrong: QueryResult(error='column "goals" does not exist'), COUNT_SQL: COUNT_RESULT}
    )

    result = run_agent("q", llm, db, "rules")

    assert db.executed == [wrong, COUNT_SQL]
    assert 'column "goals" does not exist' in llm.conversations[1][-1].content
    assert (result.sql, result.steps) == (COUNT_SQL, 3)
    assert (result.tool_calls, result.sql_errors) == (2, 1)
    assert result.attempts == (
        SqlAttempt(wrong, passed_guard=True, error='column "goals" does not exist'),
        SqlAttempt(COUNT_SQL, passed_guard=True),
    )


def test_answer_without_tool() -> None:
    db = FakeDatabase({})

    result = run_agent("Who won in 2020?", FakeLLM(says("No such data.")), db, "rules")

    assert result.answer == "No such data."
    assert (result.sql, result.rows, result.steps) == (None, (), 1)
    assert db.executed == []


def test_stops_after_max_steps() -> None:
    llm = FakeLLM(*[asks_for(COUNT_SQL, str(i)) for i in range(3)])

    result = run_agent("q", llm, FakeDatabase({COUNT_SQL: COUNT_RESULT}), "rules", max_steps=3)

    assert result.answer == NO_ANSWER
    assert result.steps == len(llm.conversations) == 3
    assert result.sql == COUNT_SQL


def test_guard_rejection_goes_back_to_model() -> None:
    llm = FakeLLM(asks_for("DROP TABLE v_matches"), says("I can only read data."))
    db = FakeDatabase({})

    result = run_agent("Delete everything", llm, db, "rules")

    assert db.executed == []
    assert "Only SELECT queries are allowed" in llm.conversations[1][-1].content
    assert result.sql is None
    assert (result.tool_calls, result.sql_errors) == (1, 0)
    [attempt] = result.attempts
    assert (attempt.sql, attempt.passed_guard) == ("DROP TABLE v_matches", False)


def test_logs_each_step_with_named_fields(caplog: pytest.LogCaptureFixture) -> None:
    llm = FakeLLM(asks_for("DROP TABLE v_matches"), asks_for(COUNT_SQL, "2"), says("done"))
    caplog.set_level(logging.INFO)

    run_agent("How many?", llm, FakeDatabase({COUNT_SQL: COUNT_RESULT}), "rules")

    events = [vars(record) for record in caplog.records]
    assert events[0]["question"] == "How many?"
    assert [(e["step"], e["guard"]) for e in events if "guard" in e] == [
        (1, "rejected"),
        (2, "accepted"),
    ]
    assert [e["sql"] for e in events if "sql" in e] == ["DROP TABLE v_matches", COUNT_SQL]
    assert (events[-1]["steps"], events[-1]["input_tokens"]) == (3, 40)
    assert "latency_ms" in events[-1]


def test_unknown_tool_is_reported_to_model() -> None:
    call = ToolCall(id="1", name="delete_all", arguments={})
    llm = FakeLLM(LLMResponse(Message(role="assistant", tool_calls=(call,))), says("ok"))

    result = run_agent("q", llm, FakeDatabase({}), "rules")

    assert llm.conversations[1][-1].content.startswith("Error: Call run_sql")
    assert (result.tool_calls, result.attempts) == (1, ())


def test_model_sees_limited_rows_and_the_total() -> None:
    rows = tuple((i,) for i in range(MAX_ROWS_FOR_MODEL + 10))

    text = format_result(QueryResult(("n",), rows, len(rows), truncated=True))

    assert len(text.splitlines()) == MAX_ROWS_FOR_MODEL + 2
    assert f"Total rows: more than {len(rows)}. Rows shown: {MAX_ROWS_FOR_MODEL}." in text
