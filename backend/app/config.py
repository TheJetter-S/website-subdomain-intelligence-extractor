from functools import lru_cache
from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
EXPORTS_DIR = BASE_DIR / "exports"
DATA_DIR.mkdir(parents=True, exist_ok=True)
EXPORTS_DIR.mkdir(parents=True, exist_ok=True)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR.parent / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = f"sqlite:///{(DATA_DIR / 'intelligence.db').as_posix()}"

    # Optional external API keys (never returned to frontend)
    securitytrails_api_key: str = ""
    virustotal_api_key: str = ""

    # Optional CLI tools
    amass_path: str = "amass"
    subfinder_path: str = "subfinder"

    # Defaults
    default_user_agent: str = "WebIntelExtractor/1.0 (+https://localhost; responsible-crawler)"
    default_rate_limit_rps: float = 2.0
    default_concurrency: int = 4
    default_max_depth: int = 3
    default_max_pages_per_subdomain: int = 200
    default_max_total_pages: int = 1000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @property
    def cors_origin_list(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
