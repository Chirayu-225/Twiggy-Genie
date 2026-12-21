"""Settings read from environment variables or the .env file at the repo root."""

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8-sig", extra="ignore")

    database_url: str = ""
    public_url: str = "http://localhost:8000"  # PUBLIC_URL: the live link, without a trailing slash
    sim_stage_seconds: int = 20  # SIM_STAGE_SECONDS: seconds per order status stage

    # LLM providers (OpenAI-compatible chat completions). SecretStr keeps keys out of logs and reprs.
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    groq_api_key: SecretStr = SecretStr("")
    groq_model: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    llm_timeout_seconds: float = 30
    llm_max_retry_wait_seconds: float = 20
    llm_price_input_per_million: float = 0  # free tiers cost 0
    llm_price_output_per_million: float = 0

    # Genie agent
    mcp_internal_url: str = "http://localhost:8000/mcp"
    agent_max_steps: int = 8

    @property
    def sqlalchemy_url(self) -> str:
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is empty. Set it in .env")
        # Supabase shows "postgresql://". SQLAlchemy needs the psycopg 3 driver name.
        for prefix in ("postgresql://", "postgres://"):
            if self.database_url.startswith(prefix):
                return "postgresql+psycopg://" + self.database_url[len(prefix):]
        return self.database_url


settings = Settings()
