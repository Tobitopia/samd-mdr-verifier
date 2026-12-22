from __future__ import annotations

from pathlib import Path
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


PACKAGE_ROOT = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """Runtime configuration loaded from environment or .env."""

    model_config = SettingsConfigDict(
        env_file=[PACKAGE_ROOT / ".env", Path(".env")],
        env_file_encoding="utf-8",
        extra="ignore",
    )

    openai_api_key: Optional[str] = None
    openai_model: str = "gpt-4o-mini"
    openai_base_url: Optional[str] = None

    data_dir: Path = PACKAGE_ROOT / "data"
    regulatory_db_path: Path = PACKAGE_ROOT / "data" / "regulatory.db"
    sample_dossier_dir: Path = PACKAGE_ROOT / "data" / "sample_dossier" / "tidepool_loop"
    mini_fmea_dossier_dir: Path = PACKAGE_ROOT / "data" / "sample_dossier" / "mini_samd_fmea_soup"
    cached_sample_report_path: Path = (
        PACKAGE_ROOT / "data" / "sample_dossier" / "tidepool_loop_audit_cache.json"
    )


settings = Settings()
