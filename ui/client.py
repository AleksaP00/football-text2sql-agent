"""HTTP client the UI uses to talk to the API. No Streamlit here, so it is easy to test."""

import uuid
from dataclasses import dataclass
from typing import Any

import httpx

DEFAULT_API_URL = "http://localhost:8000"
# The API has no overall deadline for one question, so the UI sets its own
TIMEOUT_SECONDS = 120.0
CONNECT_TIMEOUT_SECONDS = 5.0

UNREACHABLE = "API is not reachable. Start it with `make up`."
TIMED_OUT = f"The API did not answer within {TIMEOUT_SECONDS:.0f} seconds. Try again."
CONNECTION_LOST = "The connection to the API failed. Try again."
BAD_RESPONSE = "The API sent a response the UI does not understand."


@dataclass(frozen=True)
class Answer:
    text: str
    sql: str | None
    columns: list[str]
    rows: list[list[Any]]
    steps: int
    input_tokens: int
    output_tokens: int
    latency_ms: int
    request_id: str


class ApiError(Exception):
    """A failed request, with a message that is safe to show to the user."""

    def __init__(self, message: str, request_id: str) -> None:
        super().__init__(message)
        self.request_id = request_id


def ask_api(
    question: str,
    base_url: str = DEFAULT_API_URL,
    transport: httpx.BaseTransport | None = None,
) -> Answer:
    """Send one question to the API. `transport` lets tests fake the network."""
    # We choose the id, so it is known even if no response ever arrives
    request_id = uuid.uuid4().hex
    timeout = httpx.Timeout(TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS)
    try:
        with httpx.Client(base_url=base_url, timeout=timeout, transport=transport) as http:
            response = http.post(
                "/api/v1/ask",
                json={"question": question},
                headers={"X-Request-ID": request_id},
            )
    except (httpx.ConnectError, httpx.ConnectTimeout) as error:
        raise ApiError(UNREACHABLE, request_id) from error
    except httpx.TimeoutException as error:
        raise ApiError(TIMED_OUT, request_id) from error
    except httpx.HTTPError as error:
        raise ApiError(CONNECTION_LOST, request_id) from error
    if response.status_code != 200:
        raise ApiError(_error_message(response), request_id)
    return _parse_answer(response, request_id)


def _error_message(response: httpx.Response) -> str:
    try:
        return str(response.json()["error"]["message"])
    except (ValueError, KeyError, TypeError):
        # Not our error format, e.g. a proxy's HTML page
        return f"The API returned HTTP {response.status_code}."


def _parse_answer(response: httpx.Response, request_id: str) -> Answer:
    try:
        body = response.json()
        return Answer(
            text=body["answer"],
            sql=body["sql"],
            columns=body["columns"],
            rows=body["rows"],
            steps=body["steps"],
            input_tokens=body["input_tokens"],
            output_tokens=body["output_tokens"],
            latency_ms=body["latency_ms"],
            request_id=request_id,
        )
    except (ValueError, KeyError, TypeError) as error:
        raise ApiError(BAD_RESPONSE, request_id) from error


def unique_columns(columns: list[str]) -> list[str]:
    """Number repeated names: SQL allows two columns called `count`, a table widget does not."""
    names: list[str] = []
    for column in columns:
        name, number = column, 1
        while name in names:
            number += 1
            name = f"{column}_{number}"
        names.append(name)
    return names
