"""Stand-ins for the LLM and the database, shared by the unit tests."""

from collections.abc import Sequence

from text2sql.db import Database, QueryResult
from text2sql.llm.base import LLMResponse, Message, ToolCall, ToolSpec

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
