"""Application configuration loaded securely from the root .env file."""

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ROOT_ENV_PATH = PROJECT_ROOT / ".env"
STORAGE_UPLOADS_DIR = PROJECT_ROOT / "backend" / "storage" / "uploads"

_PLACEHOLDER_PREFIXES = ("YOUR_", "gsk_YOUR_", "hsk_YOUR_", "CHANGE_ME")


def _is_real_secret(secret: SecretStr | None) -> bool:
    if secret is None:
        return False
    value = secret.get_secret_value().strip()
    if not value:
        return False
    return not any(value.startswith(prefix) for prefix in _PLACEHOLDER_PREFIXES)


class Settings(BaseSettings):
    """Centralized settings for FastAPI, MySQL, Groq, and Hindsight Cloud."""

    model_config = SettingsConfigDict(
        env_file=str(ROOT_ENV_PATH),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    APP_NAME: str = "Compliance & Audit Agent"
    APP_ENV: str = "development"
    CORS_ORIGINS: str = "http://localhost:5173"

    # MySQL
    MYSQL_HOST: str = "localhost"
    MYSQL_PORT: int = 3306
    MYSQL_USER: str = "root"
    MYSQL_PASSWORD: SecretStr = SecretStr("")
    MYSQL_DATABASE: str = "compliance_audit_db"

    # Groq
    GROQ_API_KEY: SecretStr = SecretStr("")
    GROQ_MODEL: str = "openai/gpt-oss-120b"

    # Hindsight Cloud
    HINDSIGHT_BASE_URL: str = "https://api.hindsight.ai"
    HINDSIGHT_API_KEY: SecretStr = SecretStr("")
    HINDSIGHT_BANK_ID: str = "compliance-org-main"

    @property
    def cors_origins_list(self) -> List[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def mysql_sqlalchemy_url(self) -> URL:
        return URL.create(
            drivername="mysql+pymysql",
            username=self.MYSQL_USER,
            password=self.MYSQL_PASSWORD.get_secret_value(),
            host=self.MYSQL_HOST,
            port=self.MYSQL_PORT,
            database=self.MYSQL_DATABASE,
            query={"charset": "utf8mb4"},
        )

    @property
    def mysql_configured(self) -> bool:
        return bool(self.MYSQL_HOST and self.MYSQL_USER and self.MYSQL_DATABASE) and _is_real_secret(
            self.MYSQL_PASSWORD
        )

    @property
    def groq_configured(self) -> bool:
        return _is_real_secret(self.GROQ_API_KEY)

    @property
    def hindsight_configured(self) -> bool:
        return bool(self.HINDSIGHT_BASE_URL and self.HINDSIGHT_BANK_ID) and _is_real_secret(
            self.HINDSIGHT_API_KEY
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
