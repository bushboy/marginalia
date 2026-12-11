from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env",
        extra="ignore",
    )

    database_url: str = "postgresql://marginalia:marginalia@localhost:5433/marginalia"
    llm_provider: str = "gemini"
    llm_api_key: str = ""
    llm_model: str = "unset"
    max_model_calls_per_session: int = 30
    llm_timeout_seconds: int = 45
    cors_origin: str = "http://localhost:3000"


settings = Settings()
