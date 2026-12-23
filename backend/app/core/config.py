"""Application settings loaded from environment variables and .env files."""

from functools import lru_cache
import logging
from pathlib import Path
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger("twiggy_genie.config")

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent
DEFAULT_DATASET_DIR = PROJECT_ROOT / "data" / "extracted" / "twiggy_genie_v1"
PLACEHOLDER_JWT_PREFIX = "CHANGE_ME"


class Settings(BaseSettings):
    """Typed configuration validated at startup via Pydantic."""

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Twiggy Genie API"
    app_env: str = Field(default="dev")
    database_url: str = Field(default=f"sqlite:///{(BACKEND_DIR / 'twiggy_genie_dev.db').as_posix()}")

    jwt_secret_key: str = Field(default="CHANGE_ME_DEV_ONLY_SECRET_KEY_AT_LEAST_32_CHARS")
    jwt_algorithm: str = Field(default="HS256")
    jwt_expire_minutes: int = Field(default=1440)

    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-3.5-flash-lite")

    cors_origins: str = Field(default="http://localhost:3000,http://127.0.0.1:3000")
    rate_limit_enabled: bool = Field(default=True)
    trusted_proxy_hops: int = Field(default=1, ge=0)
    eval_token_enabled: bool = Field(default=True)
    enable_order_simulator: bool = Field(default=True)
    mcp_issuer_url: str = Field(default="https://twiggy-genie.local")
    mcp_dns_rebinding_protection: bool = Field(default=False)
    dataset_dir: Path = Field(default=DEFAULT_DATASET_DIR)

    @model_validator(mode="after")
    def _enforce_prod_secrets(self) -> "Settings":
        if self.app_env.strip().lower() == "prod":
            if (
                not self.jwt_secret_key
                or self.jwt_secret_key.startswith(PLACEHOLDER_JWT_PREFIX)
                or len(self.jwt_secret_key) < 32
            ):
                raise ValueError(
                    "In APP_ENV=prod, JWT_SECRET_KEY must be a non-placeholder secret of at least 32 characters."
                )
            if "*" in self.cors_origin_list:
                raise ValueError("In APP_ENV=prod, CORS_ORIGINS must not contain wildcard '*'.")
            if self.database_url.startswith("sqlite"):
                logger.warning("APP_ENV=prod is using SQLite; PostgreSQL is recommended for production.")
            if not self.gemini_api_key:
                logger.warning("APP_ENV=prod has no GEMINI_API_KEY configured; AI agent endpoints will return 503.")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
