from __future__ import annotations

from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Supabase Dock Manager"
    app_env: str = "development"
    secret_key: str = Field(default="change-this-in-production")

    data_dir: Path = BASE_DIR / "data"
    db_path: Path = BASE_DIR / "data" / "manager.sqlite3"

    default_host: str = "127.0.0.1"
    port_min: int = 18000
    port_max: int = 19999

    template_repo_url: str = "https://github.com/supabase/supabase.git"
    template_ref: str = "master"

    admin_username: str = "admin"


settings = Settings()
