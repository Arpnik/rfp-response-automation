"""Environment settings (design §3). Loaded from .env at the repo root. Changing them needs a restart."""

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, field_validator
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

    # Mail servers come from each address's domain (A19, §8.9). These overrides are only needed for a
    # domain without a preset, and win over the preset when set; 0 or "" means "use the preset".
    email_smtp_host: str = ""
    email_smtp_port: int = 0
    email_smtp_security: str = ""  # ssl | starttls
    email_imap_host: str = ""
    email_imap_port: int = 0
    email_spam_folder: str = ""

    # Email accounts (A19)
    app_email: str = ""
    app_email_password: str = ""
    pricing_email: str = ""
    pricing_email_password: str = ""
    email_poll_seconds: int = 30
    email_poller_enabled: bool = True
    # Dev only: lets the simulator inject emails through POST /dev/inject-email without a mailbox.
    dev_email_injection: bool = True

    # Storage
    database_url: str = "postgresql+psycopg://rfp:rfp@localhost:5432/rfp"
    storage_dir: Path = REPO_ROOT / "storage"
    # File size limits. Uploads over max_file_mb are refused; an inbound email with a larger attachment is
    # held for a person to review. Outbound attachments together must stay under max_email_attachments_mb.
    max_file_mb: float = Field(default=25, gt=0)
    max_email_attachments_mb: float = Field(default=25, gt=0)

    @property
    def max_file_bytes(self) -> int:
        return int(self.max_file_mb * 1024 * 1024)

    # Langfuse (Cloud)
    # LANGFUSE_HOST, or LANGFUSE_BASE_URL (the name newer Langfuse docs use). Must match the project's region.
    langfuse_host: str = Field(
        default="https://cloud.langfuse.com",
        validation_alias=AliasChoices("LANGFUSE_HOST", "LANGFUSE_BASE_URL", "langfuse_host"),
    )
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_project_id: str = ""  # optional: lets the UI link each step straight to its trace

    # Local trace log: used instead of Langfuse when its keys are missing (or Langfuse can't start).
    # JSON lines, rotated by size: traces.log, traces.log.1, ... traces.log.<backups>.
    trace_log_dir: Path = REPO_ROOT / "logs"
    trace_log_max_mb: float = Field(default=10, gt=0)
    trace_log_backups: int = Field(default=5, ge=0)

    # Workflow
    pricing_followup_max_attempts: int = 2
    reviewer_name: str = "RFP Response Team"

    @field_validator("email_smtp_port", "email_imap_port", mode="before")
    @classmethod
    def _blank_port_means_preset(cls, v: object) -> object:
        return 0 if v is None or (isinstance(v, str) and not v.strip()) else v

    @property
    def langfuse_enabled(self) -> bool:
        return bool(self.langfuse_public_key and self.langfuse_secret_key)


@lru_cache
def get_settings() -> EnvSettings:
    return EnvSettings()
