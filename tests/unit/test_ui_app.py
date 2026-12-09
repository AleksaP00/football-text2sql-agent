"""Runs the page without a browser, with the API call replaced by a fake."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import Button

import client

pytestmark = pytest.mark.unit

APP = str(Path(__file__).parents[2] / "ui" / "app.py")
ANSWER = client.Answer(
    text="Two teams.",
    sql="SELECT team FROM v_team_matches",
    columns=["team", "team"],
    rows=[["Arsenal", "Chelsea"]],
    steps=2,
    input_tokens=100,
    output_tokens=20,
    latency_ms=1500,
    request_id="abc123",
)


@pytest.fixture
def questions(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    asked: list[str] = []

    def fake_ask(question: str, base_url: str) -> client.Answer:
        asked.append(question)
        return ANSWER

    monkeypatch.setattr(client, "ask_api", fake_ask)
    return asked


def start() -> AppTest:
    return AppTest.from_file(APP, default_timeout=30).run()


def ask_button(page: AppTest) -> Button:
    return next(button for button in page.button if button.label == "Ask")


def test_example_button_only_fills_the_text_box(questions: list[str]) -> None:
    page = start()
    example = page.button[0]

    example.click().run()

    assert page.text_input[0].value == example.label
    assert questions == []
    assert not page.dataframe


def test_ask_after_choosing_an_example_shows_answer_table_and_sql(questions: list[str]) -> None:
    page = start()
    example = page.button[0]
    example.click().run()

    ask_button(page).click().run()

    assert not page.exception
    assert questions == [example.label]
    assert "Two teams." in [item.value for item in page.markdown]
    assert list(page.dataframe[0].value.columns) == ["team", "team_2"]
    assert page.code[0].value == ANSWER.sql
    assert "abc123" in page.caption[-1].value


def test_empty_question_is_not_sent(questions: list[str]) -> None:
    page = start()

    ask_button(page).click().run()

    assert questions == []
    assert page.warning[0].value == "Type a question first."


def test_api_error_is_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_ask(question: str, base_url: str) -> client.Answer:
        raise client.ApiError(client.UNREACHABLE, "abc123")

    monkeypatch.setattr(client, "ask_api", fake_ask)
    page = start()

    page.button[0].click().run()
    ask_button(page).click().run()

    assert not page.exception
    assert client.UNREACHABLE in page.error[0].value
    assert "abc123" in page.error[0].value
    assert not page.dataframe
