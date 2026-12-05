import logging
from collections.abc import Sequence

import pytest

from text2sql.agent import MAX_ROWS_FOR_MODEL, NO_ANSWER, format_result, run_agent
from text2sql.db import Database, QueryResult
from text2sql.llm.base import LLMResponse, Message, ToolCall, ToolSpec

pytestmark = pytest.mark.unit

# Written the way the guard rebuilds it, because that is what reaches the database
COUNT_SQL = "SELECT COUNT(*) AS matches FROM v_matches LIMIT 201"
COUNT_RESULT = QueryResult(columns=("matches",), rows=((25979,),), row_count=1)


class FakeLLM:
    """Returns prepared replies in order and remembers what it was sent."""

    def __init__(self, *replies: LLMResponse) -> None:
        self._replies = list(replies)
        self.conversations: list[list[Message]] = []

    def generate(self, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> LLMResponse:
        self.conversations.append(list(messages))
        return self._replies.pop(0)


class FakeDatabase(Database):
    """Answers from a dictionary instead of Postgres."""

    def __init__(self, results: dict[str, QueryResult]) -> None:
        self._results = results
        self.executed: list[str] = []

    def execute_readonly(self, sql: str) -> QueryResult:
        self.executed.append(sql)
        return self._results[sql]


def asks_for(sql: str, call_id: str = "1") -> LLMResponse:
    call = ToolCall(id=call_id, name="run_sql", arguments={"query": sql})
    return LLMResponse(Message(role="assistant", tool_calls=(call,)), 10, 5)


def says(text: str) -> LLMResponse:
    return LLMResponse(Message(role="assistant", content=text), 20, 7)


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

    run_agent("q", llm, FakeDatabase({}), "rules")

    assert llm.conversations[1][-1].content.startswith("Error: Call run_sql")


def test_model_sees_limited_rows_and_the_total() -> None:
    rows = tuple((i,) for i in range(MAX_ROWS_FOR_MODEL + 10))

    text = format_result(QueryResult(("n",), rows, len(rows), truncated=True))

    assert len(text.splitlines()) == MAX_ROWS_FOR_MODEL + 2
    assert f"Total rows: more than {len(rows)}. Rows shown: {MAX_ROWS_FOR_MODEL}." in text
