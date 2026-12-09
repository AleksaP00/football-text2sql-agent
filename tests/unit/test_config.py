import pytest
from pydantic import ValidationError

from text2sql.config import Settings

REQUIRED = {
    "ADMIN_DATABASE_URL": "postgresql+psycopg://admin:admin-pw@localhost:5432/football",
    "AGENT_DATABASE_URL": "postgresql+psycopg://agent_ro:agent-pw@localhost:5432/football",
    "AGENT_DB_PASSWORD": "agent-pw",
}
OPTIONAL = [
    "GEMINI_API_KEY",
    "LLM_MODEL",
    "LLM_RPM_LIMIT",
    "PROMPT_VERSION",
    "MAX_ROWS",
    "STATEMENT_TIMEOUT",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test with only the required variables set."""
    for name in OPTIONAL:
        monkeypatch.delenv(name, raising=False)
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)


def load_settings() -> Settings:
    # _env_file=None keeps the developer's real .env out of the tests
    return Settings(_env_file=None)


@pytest.mark.unit
def test_values_are_read_and_converted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_ROWS", "50")
    monkeypatch.setenv("LLM_MODEL", "some-model")

    settings = load_settings()

    assert settings.max_rows == 50
    assert settings.llm_model == "some-model"
    assert settings.agent_db_password.get_secret_value() == "agent-pw"


@pytest.mark.unit
def test_empty_values_fall_back_to_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_ROWS", "")
    monkeypatch.setenv("GEMINI_API_KEY", "")

    settings = load_settings()

    assert settings.max_rows == 200
    assert settings.gemini_api_key is None


@pytest.mark.unit
def test_missing_agent_database_url_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AGENT_DATABASE_URL")

    with pytest.raises(ValidationError):
        load_settings()


@pytest.mark.unit
def test_admin_settings_are_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    # This is how the API container starts: it gets no admin password
    monkeypatch.delenv("ADMIN_DATABASE_URL")
    monkeypatch.delenv("AGENT_DB_PASSWORD")

    settings = load_settings()

    assert settings.admin_database_url is None
    assert settings.agent_db_password is None


@pytest.mark.unit
def test_invalid_number_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_ROWS", "abc")

    with pytest.raises(ValidationError):
        load_settings()


@pytest.mark.unit
def test_secrets_are_hidden_when_printed() -> None:
    text = repr(load_settings())

    assert "agent-pw" not in text
    assert "admin-pw" not in text


@pytest.mark.unit
def test_prompt_version_defaults_to_v2_and_can_be_changed(monkeypatch: pytest.MonkeyPatch) -> None:
    assert load_settings().prompt_version == "v2"

    monkeypatch.setenv("PROMPT_VERSION", "v1")

    assert load_settings().prompt_version == "v1"


@pytest.mark.unit
@pytest.mark.parametrize("value", ["2", "latest", "../v1"])
def test_malformed_prompt_version_is_an_error(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    # The value becomes part of a file name
    monkeypatch.setenv("PROMPT_VERSION", value)

    with pytest.raises(ValidationError):
        load_settings()
