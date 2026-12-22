"""Settings read from environment variables or the .env file at the repo root."""

from pathlib import Path

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
DEFAULT_FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "out"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8-sig", extra="ignore")

    database_url: str = ""
    frontend_dist: Path = DEFAULT_FRONTEND_DIST  # FRONTEND_DIST: the built UI (next build output)
    port: int = 8000  # PORT: Render sets it (10000)
    public_url: str = ""  # PUBLIC_URL: the live link. Empty: see fill_urls
    render_external_url: str = ""  # RENDER_EXTERNAL_URL: Render sets it to the service's own https address
    sim_stage_seconds: int = 20  # SIM_STAGE_SECONDS: seconds per order status stage

    # LLM providers (OpenAI-compatible chat completions). SecretStr keeps keys out of logs and reprs.
    gemini_api_key: SecretStr = SecretStr("")
    gemini_models: str = ""  # comma list, highest priority first
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    groq_api_key: SecretStr = SecretStr("")
    groq_models: str = ""  # comma list, tried after every Gemini model
    groq_base_url: str = "https://api.groq.com/openai/v1"
    llm_connect_timeout_seconds: float = 8
    llm_first_byte_timeout_seconds: float = 45
    llm_default_cooldown_seconds: float = 60  # when a 429/5xx/timeout gives no retry-after
    llm_max_cooldown_seconds: float = 900
    llm_last_model_max_wait_seconds: float = 5
    llm_price_input_per_million: float = 0  # free tiers cost 0
    llm_price_output_per_million: float = 0

    # Genie agent
    mcp_internal_url: str = ""  # MCP_INTERNAL_URL. Empty: http://localhost:$PORT/mcp
    agent_max_steps: int = 8

    # Eval script (scripts/eval.py): free-tier limits per model, and notional prices in USD per 1M tokens.
    # The free tier costs 0; the prices only answer "what would this cost on a paid plan".
    eval_price_in: float = 0.30
    eval_price_out: float = 2.50
    eval_gemini_rpm: int = 5
    eval_gemini_tpm: int = 250_000
    eval_gemini_rpd: int = 20
    eval_groq_rpm: int = 10
    eval_groq_tpm: int = 8_000
    eval_groq_rpd: int = 100
    eval_groq_tpd: int = 200_000

    @model_validator(mode="after")
    def fill_urls(self) -> "Settings":
        """The app and its MCP server share one process and one port, so both addresses follow from PORT."""
        local = f"http://localhost:{self.port}"
        self.public_url = (self.public_url or self.render_external_url or local).rstrip("/")
        self.mcp_internal_url = self.mcp_internal_url or f"{local}/mcp"
        return self

    @staticmethod
    def model_list(value: str) -> list[str]:
        return [m.strip() for m in value.split(",") if m.strip()]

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
