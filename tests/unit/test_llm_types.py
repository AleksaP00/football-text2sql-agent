import pytest

from text2sql.llm.base import LLMResponse, Message, ToolCall
from text2sql.tools import RUN_SQL


@pytest.mark.unit
def test_response_exposes_text_and_tool_calls_of_its_message() -> None:
    call = ToolCall(id="1", name="run_sql", arguments={"query": "SELECT 1"})
    response = LLMResponse(message=Message(role="assistant", content="hi", tool_calls=(call,)))

    assert response.text == "hi"
    assert response.tool_calls == (call,)


@pytest.mark.unit
def test_run_sql_requires_a_query_argument() -> None:
    assert RUN_SQL.name == "run_sql"
    assert RUN_SQL.parameters["required"] == ["query"]
    assert RUN_SQL.parameters["properties"]["query"]["type"] == "string"
