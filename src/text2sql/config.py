"""Application settings, read from environment variables and the local .env file."""

from functools import lru_cache

from pydantic import PositiveInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration in one place. Field names match env variables (case-insensitive)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,  # "MAX_ROWS=" means "use the default"
        extra="ignore",  # .env also holds POSTGRES_* variables used only by docker compose
    )

    admin_database_url: SecretStr
    agent_database_url: SecretStr
    agent_db_password: SecretStr

    # Optional so that loading data works without an API key
    gemini_api_key: SecretStr | None = None
    llm_model: str | None = None
    llm_rpm_limit: PositiveInt = 10

    max_rows: PositiveInt = 200
    statement_timeout: PositiveInt = 5  # seconds


@lru_cache
def get_settings() -> Settings:
    """Return the settings, reading the environment only on the first call."""
    # The required fields come from the environment, which the type checker cannot see
    return Settings()  # pyright: ignore[reportCallIssue]
