"""Application settings, read from environment variables and the local .env file."""

from functools import lru_cache

from pydantic import Field, PositiveInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration in one place. Field names match env variables (case-insensitive)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,  # "MAX_ROWS=" means "use the default"
        extra="ignore",  # .env also holds POSTGRES_* variables used only by docker compose
    )

    agent_database_url: SecretStr

    # Only scripts/load_data.py needs these. The API container does not get them,
    # so a hacked API has no admin password to find
    admin_database_url: SecretStr | None = None
    agent_db_password: SecretStr | None = None

    # Optional so that loading data works without an API key
    gemini_api_key: SecretStr | None = None
    llm_model: str | None = None
    llm_rpm_limit: PositiveInt = 10
    # Which prompts/system_<version>.md the API and "make ask" use
    prompt_version: str = Field("v2", pattern=r"^v\d+$")

    max_rows: PositiveInt = 200
    statement_timeout: PositiveInt = 5  # seconds


class ApiSettings(BaseSettings):
    """Web server options. All have defaults, because the app reads them when it is imported,
    before the database variables of Settings are needed."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", env_ignore_empty=True, extra="ignore"
    )

    # slowapi format: "<count>/<second|minute|hour|day>", counted per client IP address
    rate_limit: str = "10/minute"
    # Browser origins allowed to call the API, comma-separated (Streamlit runs on 8501)
    cors_origins: str = "http://localhost:8501"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_api_settings() -> ApiSettings:
    return ApiSettings()


@lru_cache
def get_settings() -> Settings:
    """Return the settings, reading the environment only on the first call."""
    # The required fields come from the environment, which the type checker cannot see
    return Settings()  # pyright: ignore[reportCallIssue]
