"""Application configuration loaded from environment variables and .env."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BASE_DIR.parent


def _resolve_env_file() -> str:
    root_env = PROJECT_ROOT / ".env"
    if root_env.exists():
        return str(root_env)
    backend_env = BASE_DIR / ".env"
    if backend_env.exists():
        return str(backend_env)
    return str(root_env)


class Settings(BaseSettings):
    """Typed runtime settings for the MI9 server dashboard."""

    admin_username: str = "admin"
    admin_password: str = "changeme-mi9"
    secret_key: str = "change-this-to-a-long-random-string-at-least-32-chars"
    demo_mode: Literal["auto", "true", "false"] = "auto"
    ollama_url: str = "http://host.docker.internal:11434"
    coolify_url: str = "http://host.docker.internal:8000"
    coolify_api_token: str = ""
    agent_api_key: str = "changeme-agent-key"
    projects_dir: str = "/srv/projects"
    terminal_enabled: bool = True
    terminal_shell: str = "/bin/bash"
    data_dir: str = str(PROJECT_ROOT / "data")
    server_name: str = "MI9-Ubuntu"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    static_dir: str = ""
    cookie_secure: bool = False

    model_config = SettingsConfigDict(
        env_file=_resolve_env_file(),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def is_default_password(self) -> bool:
        return self.admin_password == "changeme-mi9" or self.secret_key.startswith(
            "change-this-"
        )

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def resolved_data_dir(self) -> Path:
        path = Path(self.data_dir)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        path.mkdir(parents=True, exist_ok=True)
        return path


@lru_cache
def get_settings() -> Settings:
    return Settings()
