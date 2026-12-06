import json
import logging
from collections.abc import Iterator
from datetime import date

import pytest

from text2sql.logging_setup import request_id_var, setup_logging

pytestmark = pytest.mark.unit

logger = logging.getLogger("text2sql.test")


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    """setup_logging changes the global logger, so put it back after each test."""
    root = logging.getLogger()
    handlers, level = root.handlers, root.level
    yield
    root.handlers = handlers
    root.setLevel(level)


@pytest.fixture
def request_id() -> Iterator[str]:
    token = request_id_var.set("req-1")
    yield "req-1"
    request_id_var.reset(token)


def logged_lines(capsys: pytest.CaptureFixture[str]) -> list[str]:
    return capsys.readouterr().err.splitlines()


def test_line_is_json_with_request_id(capsys: pytest.CaptureFixture[str], request_id: str) -> None:
    setup_logging(json_logs=True)

    logger.info("Query returned %d rows", 3, extra={"sql": "SELECT 1", "latency_ms": 12})

    (line,) = logged_lines(capsys)
    event = json.loads(line)
    assert event["message"] == "Query returned 3 rows"
    assert (event["level"], event["logger"]) == ("INFO", "text2sql.test")
    assert event["request_id"] == request_id
    assert (event["sql"], event["latency_ms"]) == ("SELECT 1", 12)
    assert event["time"].endswith("+00:00")


def test_request_id_is_null_outside_a_request(capsys: pytest.CaptureFixture[str]) -> None:
    setup_logging(json_logs=True)

    logger.info("started")

    assert json.loads(logged_lines(capsys)[0])["request_id"] is None


def test_traceback_and_unusual_values_stay_on_one_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    setup_logging(json_logs=True)

    try:
        raise ValueError("broken")
    except ValueError:
        logger.exception("Golovi\nu gostima: šest", extra={"day": date(2015, 5, 1)})

    (line,) = logged_lines(capsys)
    event = json.loads(line)
    assert "ValueError: broken" in event["exception"]
    assert "šest" in line
    assert event["day"] == "2015-05-01"


def test_text_format_for_the_terminal(capsys: pytest.CaptureFixture[str]) -> None:
    setup_logging(json_logs=False)

    logger.info("hello", extra={"sql": "SELECT 1"})

    assert logged_lines(capsys) == ["INFO text2sql.test: hello"]


def test_server_logs_use_our_format(capsys: pytest.CaptureFixture[str]) -> None:
    server = logging.getLogger("uvicorn.access")
    server.handlers, server.propagate = [logging.NullHandler()], False

    setup_logging(json_logs=True)
    server.info("GET /health", extra={"color_message": "colored"})

    event = json.loads(logged_lines(capsys)[0])
    assert event["message"] == "GET /health"
    assert "color_message" not in event


def test_second_setup_does_not_duplicate_lines(capsys: pytest.CaptureFixture[str]) -> None:
    setup_logging(json_logs=True)
    setup_logging(json_logs=True)

    logger.info("once")

    assert len(logged_lines(capsys)) == 1
