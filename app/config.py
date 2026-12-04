from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite+aiosqlite:///./interviewer.db"

    llm_provider: Literal["fake", "openai"] = "fake"
    llm_base_url: str | None = None
    llm_api_key: str = "not-needed"
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 1

    max_follow_ups_per_topic: int = 2
    max_turns: int = 20


@lru_cache
def get_settings() -> Settings:
    return Settings()
