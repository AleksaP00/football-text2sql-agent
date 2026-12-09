import httpx
import pytest

from client import (
    BAD_RESPONSE,
    CONNECTION_LOST,
    TIMED_OUT,
    UNREACHABLE,
    ApiError,
    ask_api,
    unique_columns,
)

pytestmark = pytest.mark.unit

BODY = {
    "answer": "There are 25979 matches.",
    "sql": "SELECT COUNT(*) FROM v_matches",
    "columns": ["count"],
    "rows": [[25979]],
    "steps": 2,
    "input_tokens": 100,
    "output_tokens": 20,
    "latency_ms": 1500,
}


def replying(status: int, **kwargs: object) -> httpx.MockTransport:
    return httpx.MockTransport(lambda request: httpx.Response(status, **kwargs))


def failing(error: type[httpx.HTTPError]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error("boom", request=request)

    return httpx.MockTransport(handler)


def test_sends_the_question_and_returns_the_answer() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=BODY)

    answer = ask_api("How many matches?", "http://api:8000", httpx.MockTransport(handler))

    assert str(requests[0].url) == "http://api:8000/api/v1/ask"
    assert requests[0].content == b'{"question":"How many matches?"}'
    assert answer.request_id == requests[0].headers["X-Request-ID"]
    assert answer.text == BODY["answer"]
    assert answer.rows == [[25979]]


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (httpx.ConnectError, UNREACHABLE),
        (httpx.ConnectTimeout, UNREACHABLE),
        (httpx.ReadTimeout, TIMED_OUT),
        (httpx.RemoteProtocolError, CONNECTION_LOST),
    ],
)
def test_network_failures_become_readable_errors(
    error: type[httpx.HTTPError], message: str
) -> None:
    with pytest.raises(ApiError) as caught:
        ask_api("question", transport=failing(error))

    assert str(caught.value) == message
    assert caught.value.request_id


@pytest.mark.parametrize("status", [422, 429, 500, 502, 503])
def test_api_errors_show_the_message_from_the_api(status: int) -> None:
    body = {"error": {"code": "some_code", "message": "Something specific."}}

    with pytest.raises(ApiError, match="Something specific."):
        ask_api("question", transport=replying(status, json=body))


def test_unknown_error_format_shows_the_status() -> None:
    with pytest.raises(ApiError, match="HTTP 504"):
        ask_api("question", transport=replying(504, text="<html>Gateway timeout</html>"))


@pytest.mark.parametrize("kwargs", [{"text": "not json"}, {"json": {"answer": "only this"}}])
def test_unexpected_success_body_is_an_error(kwargs: dict[str, object]) -> None:
    with pytest.raises(ApiError) as caught:
        ask_api("question", transport=replying(200, **kwargs))

    assert str(caught.value) == BAD_RESPONSE


@pytest.mark.parametrize(
    ("columns", "expected"),
    [
        (["team", "goals"], ["team", "goals"]),
        (["count", "count", "count"], ["count", "count_2", "count_3"]),
        (["a", "a_2", "a"], ["a", "a_2", "a_3"]),
    ],
)
def test_unique_columns(columns: list[str], expected: list[str]) -> None:
    assert unique_columns(columns) == expected
