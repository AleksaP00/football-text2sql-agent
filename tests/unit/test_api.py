import logging
from collections.abc import Iterator, Sequence
from decimal import Decimal

import pytest
from fakes import COUNT_RESULT, COUNT_SQL, FakeDatabase, FakeLLM, asks_for, says
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from text2sql.api import MAX_QUESTION_LENGTH, app, get_db, get_llm, get_system_prompt
from text2sql.config import get_settings
from text2sql.db import Database, QueryResult
from text2sql.llm.base import LLMError, LLMResponse, Message, ToolSpec

pytestmark = pytest.mark.unit

SECRET = "password=hunter2"


class BrokenLLM:
    def __init__(self, error: Exception) -> None:
        self._error = error

    def generate(self, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> LLMResponse:
        raise self._error


class UnreachableDatabase(FakeDatabase):
    def execute_readonly(self, sql: str) -> QueryResult:
        raise OperationalError(sql, None, Exception(SECRET))


@pytest.fixture
def client() -> Iterator[TestClient]:
    # Without "with" the lifespan does not run, so no settings or API key are needed
    app.dependency_overrides[get_system_prompt] = lambda: "rules"
    use(FakeLLM(), FakeDatabase({}))
    yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.clear()


def use(llm: object, db: Database) -> None:
    app.dependency_overrides[get_llm] = lambda: llm
    app.dependency_overrides[get_db] = lambda: db


def ask(client: TestClient, question: str = "How many matches?"):
    return client.post("/api/v1/ask", json={"question": question})


def test_answers_with_sql_and_rows(client: TestClient) -> None:
    llm = FakeLLM(asks_for(COUNT_SQL), says("There are 25979 matches."))
    use(llm, FakeDatabase({COUNT_SQL: COUNT_RESULT}))

    response = ask(client, "  How many matches?  ")

    assert response.status_code == 200
    body = response.json()
    assert body.pop("latency_ms") >= 0
    assert body == {
        "answer": "There are 25979 matches.",
        "sql": COUNT_SQL,
        "columns": ["matches"],
        "rows": [[25979]],
        "steps": 2,
        "input_tokens": 30,
        "output_tokens": 12,
    }
    assert llm.conversations[0][1].content == "How many matches?"


def test_decimals_are_returned_as_numbers(client: TestClient) -> None:
    result = QueryResult(("average",), ((Decimal("3.15"),),), 1)
    use(FakeLLM(asks_for(COUNT_SQL), says("3.15")), FakeDatabase({COUNT_SQL: result}))

    assert ask(client).json()["rows"] == [[3.15]]


@pytest.mark.parametrize("question", ["", "   ", "x" * (MAX_QUESTION_LENGTH + 1)])
def test_rejects_empty_and_too_long_questions(client: TestClient, question: str) -> None:
    llm = FakeLLM()
    use(llm, FakeDatabase({}))

    response = ask(client, question)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert "body.question" in response.json()["error"]["message"]
    assert llm.conversations == []


def test_accepts_the_longest_question(client: TestClient) -> None:
    use(FakeLLM(says("ok")), FakeDatabase({}))

    assert ask(client, "x" * MAX_QUESTION_LENGTH).status_code == 200


@pytest.mark.parametrize("body", [{}, {"question": 5}])
def test_rejects_a_malformed_body(client: TestClient, body: dict) -> None:
    response = client.post("/api/v1/ask", json=body)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (LLMError(SECRET), 502, "llm_unavailable"),
        (RuntimeError(SECRET), 500, "internal_error"),
    ],
)
def test_errors_do_not_leak_details(
    client: TestClient,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    status: int,
    code: str,
) -> None:
    use(BrokenLLM(error), FakeDatabase({}))
    caplog.set_level(logging.ERROR)

    response = ask(client)

    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert SECRET not in response.text
    assert "Traceback" not in response.text
    assert any(record.exc_info for record in caplog.records)  # the trace is in the log


def test_unreachable_database_during_a_question(client: TestClient) -> None:
    use(FakeLLM(asks_for(COUNT_SQL)), UnreachableDatabase({}))

    response = ask(client)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_unavailable"
    assert SECRET not in response.text


def test_health_ok(client: TestClient) -> None:
    use(FakeLLM(), FakeDatabase({"SELECT 1": QueryResult(("?column?",), ((1,),), 1)}))

    response = client.get("/health")

    assert (response.status_code, response.json()) == (200, {"status": "ok"})


@pytest.mark.parametrize(
    "db",
    [UnreachableDatabase({}), FakeDatabase({"SELECT 1": QueryResult(error=SECRET)})],
)
def test_health_reports_a_broken_database(client: TestClient, db: Database) -> None:
    use(FakeLLM(), db)

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_unavailable"
    assert SECRET not in response.text


def test_unknown_address_uses_the_same_error_shape(client: TestClient) -> None:
    response = client.get("/nothing")

    assert response.status_code == 404
    assert response.json() == {"error": {"code": "http_error", "message": "Not Found"}}


def test_startup_creates_the_shared_objects(monkeypatch: pytest.MonkeyPatch) -> None:
    values = {
        "ADMIN_DATABASE_URL": "postgresql+psycopg://admin:x@localhost:1/db",
        "AGENT_DATABASE_URL": "postgresql+psycopg://agent_ro:x@localhost:1/db",
        "AGENT_DB_PASSWORD": "x",
        "GEMINI_API_KEY": "not-a-real-key",
        "LLM_MODEL": "some-model",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr("text2sql.api.setup_logging", lambda **_: None)
    get_settings.cache_clear()
    try:
        # Nothing connects yet: both clients are lazy
        with TestClient(app):
            assert isinstance(app.state.db, Database)
            assert "v_matches" in app.state.system_prompt
    finally:
        get_settings.cache_clear()
