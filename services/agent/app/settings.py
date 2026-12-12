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
    public_url: str = "http://localhost:3003"
    tts_provider: str = ""
    tts_model: str = ""
    tts_voice: str = ""
    crisis_message: str = ""
    feature_live_activity: bool = False
    feature_audio_brief: bool = False
    feature_trust_report: bool = False
    feature_qr_handoff: bool = False
    feature_mcp: bool = False
    feature_whatsapp_intake: bool = False


FEATURE_FLAGS = (
    "live_activity",
    "audio_brief",
    "trust_report",
    "qr_handoff",
    "mcp",
    "whatsapp_intake",
)


def feature_flags() -> dict[str, bool]:
    return {name: bool(getattr(settings, f"feature_{name}")) for name in FEATURE_FLAGS}


settings = Settings()
