from types import SimpleNamespace
from typing import Any

import pytest
from google.genai import errors, types
from tenacity.wait import wait_none

from text2sql.llm.base import LLMError, Message, ToolCall
from text2sql.llm.gemini import MAX_ATTEMPTS, GeminiProvider
from text2sql.tools import RUN_SQL

pytestmark = pytest.mark.unit


class FakeClient:
    """Stands in for genai.Client: returns or raises the prepared outcomes in order."""

    def __init__(self, *outcomes: Any) -> None:
        self._outcomes = list(outcomes)
        self.requests: list[dict[str, Any]] = []
        self.models = SimpleNamespace(generate_content=self._generate_content)

    def _generate_content(self, **request: Any) -> Any:
        self.requests.append(request)
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def make_provider(client: FakeClient) -> GeminiProvider:
    return GeminiProvider(client, "test-model", retry_wait=wait_none())


def reply(*parts: types.Part) -> types.GenerateContentResponse:
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=list(parts)))],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=100, candidates_token_count=20, thoughts_token_count=5
        ),
    )


def api_error(code: int) -> errors.APIError:
    return errors.APIError(code, {"error": {"message": "boom"}})


QUESTION = [Message(role="user", content="How many matches?")]


def test_request_has_system_prompt_tool_and_no_automatic_calling() -> None:
    client = FakeClient(reply(types.Part(text="ok")))

    make_provider(client).generate([Message(role="system", content="rules"), *QUESTION], [RUN_SQL])

    request = client.requests[0]
    config = request["config"]
    assert config.system_instruction == "rules"
    assert config.automatic_function_calling.disable is True
    declaration = config.tools[0].function_declarations[0]
    assert declaration.name == "run_sql"
    assert declaration.parameters_json_schema == RUN_SQL.parameters
    assert [content.role for content in request["contents"]] == ["user"]


def test_text_reply_and_tokens_including_thinking() -> None:
    client = FakeClient(reply(types.Part(text="hidden", thought=True), types.Part(text="42")))

    response = make_provider(client).generate(QUESTION, [])

    assert response.text == "42"
    assert response.tool_calls == ()
    assert (response.input_tokens, response.output_tokens) == (100, 25)


def test_tool_call_round_trip_keeps_thought_signature() -> None:
    call_part = types.Part(
        function_call=types.FunctionCall(id="a", name="run_sql", args={"query": "SELECT 1"}),
        thought_signature=b"signature",
    )
    client = FakeClient(reply(call_part), reply(types.Part(text="done")))
    provider = make_provider(client)

    first = provider.generate(QUESTION, [RUN_SQL])
    result = Message(role="tool", content="1 row", tool_call_id="a", tool_name="run_sql")
    provider.generate([*QUESTION, first.message, result], [RUN_SQL])

    assert first.tool_calls == (ToolCall(id="a", name="run_sql", arguments={"query": "SELECT 1"}),)
    _, model_turn, result_turn = client.requests[1]["contents"]
    assert model_turn.parts[0].thought_signature == b"signature"
    assert result_turn.role == "user"
    assert result_turn.parts[0].function_response.id == "a"
    assert result_turn.parts[0].function_response.response == {"result": "1 row"}


def test_results_of_parallel_calls_are_sent_together() -> None:
    calls = tuple(ToolCall(id=i, name="run_sql", arguments={}) for i in ("a", "b"))
    history = [
        *QUESTION,
        Message(role="assistant", tool_calls=calls),
        Message(role="tool", content="1", tool_call_id="a", tool_name="run_sql"),
        Message(role="tool", content="2", tool_call_id="b", tool_name="run_sql"),
    ]
    client = FakeClient(reply(types.Part(text="ok")))

    make_provider(client).generate(history, [RUN_SQL])

    contents = client.requests[0]["contents"]
    assert [content.role for content in contents] == ["user", "model", "user"]
    assert [part.function_response.id for part in contents[2].parts] == ["a", "b"]


@pytest.mark.parametrize("code", [429, 500, 503])
def test_retries_rate_limit_and_server_errors(code: int) -> None:
    client = FakeClient(api_error(code), reply(types.Part(text="ok")))

    assert make_provider(client).generate(QUESTION, []).text == "ok"
    assert len(client.requests) == 2


def test_gives_up_after_max_attempts() -> None:
    client = FakeClient(*[api_error(429)] * MAX_ATTEMPTS)

    with pytest.raises(LLMError):
        make_provider(client).generate(QUESTION, [])
    assert len(client.requests) == MAX_ATTEMPTS


def test_does_not_retry_a_bad_request() -> None:
    client = FakeClient(api_error(400))

    with pytest.raises(LLMError):
        make_provider(client).generate(QUESTION, [])
    assert len(client.requests) == 1


def test_network_failure_becomes_llm_error() -> None:
    client = FakeClient(TimeoutError("timed out"))

    with pytest.raises(LLMError, match="timed out"):
        make_provider(client).generate(QUESTION, [])


def test_missing_key_or_model_is_an_error() -> None:
    settings = SimpleNamespace(gemini_api_key=None, llm_model="test-model")

    with pytest.raises(LLMError, match="GEMINI_API_KEY"):
        GeminiProvider.from_settings(settings)  # type: ignore[arg-type]


def test_empty_reply_is_an_error() -> None:
    client = FakeClient(types.GenerateContentResponse(candidates=[]))

    with pytest.raises(LLMError):
        make_provider(client).generate(QUESTION, [])
