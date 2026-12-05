"""Environment settings (design §3). Loaded from .env at the repo root. Changing them needs a restart."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class EnvSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    # LLM (A13)
    anthropic_api_key: str = ""
    llm_model: str = "claude-sonnet-5-5"
    # Sent only to models that accept it; current Claude models reject non-default sampling params.
    llm_temperature: float = 0.0
    llm_max_tokens: int = 8192
    llm_max_retries: int = 1
    llm_effort: str = "medium"  # low | medium | high | xhigh | max
    triage_min_confidence: float = Field(default=0.85, ge=0.0, le=1.0)

    # Email accounts (A19)
    app_email: str = ""
    app_email_password: str = ""
    pricing_email: str = ""
    pricing_email_password: str = ""
    shipper_email: str = ""
    shipper_email_password: str = ""
    other_email: str = ""
    other_email_password: str = ""
    email_poll_seconds: int = 30
    email_poller_enabled: bool = True

    # Storage
    database_url: str = "postgresql+psycopg://rfp:rfp@localhost:5432/rfp"
    storage_dir: Path = REPO_ROOT / "storage"

    # Langfuse (Cloud)
    langfuse_host: str = "https://cloud.langfuse.com"
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""

    # Workflow
    pricing_followup_max_attempts: int = 2
    reviewer_name: str = "RFP Response Team"

    @property
    def langfuse_enabled(self) -> bool:
        return bool(self.langfuse_public_key and self.langfuse_secret_key)


@lru_cache
def get_settings() -> EnvSettings:
    return EnvSettings()
