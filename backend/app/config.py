"""Application configuration loaded from environment variables and .env."""

from functools import lru_cache
from pathlib import Path
import platform
import re
from typing import Literal
from urllib.parse import urlparse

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
    admin_password_hash: str = ""
    secret_key: str = "change-this-to-a-long-random-string-at-least-32-chars"
    demo_mode: Literal["auto", "true", "false"] = "auto"

    ollama_url: str = "http://host.docker.internal:11434"
    coolify_url: str = "http://host.docker.internal:8000"
    coolify_api_token: str = ""

    agent_api_key: str = "changeme-agent-key"
    projects_dir: str = "/srv/projects"
    allowed_file_roots: str = ""

    terminal_enabled: bool = True
    terminal_shell: str = "/bin/bash"
    ssh_host: str = ""
    ssh_port: int = 22
    ssh_user: str = ""
    ssh_key_path: str = ""
    ssh_known_hosts: str = ""

    alert_telegram_bot_token: str = ""
    alert_telegram_chat_id: str = ""

    data_dir: str = str(PROJECT_ROOT / "data")
    server_name: str = "HomeOps-Ubuntu"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    static_dir: str = ""
    cookie_secure: bool = False
    dashboard_port: int = 8088
    max_upload_mb: int = 50
    enable_bootstrap_agent_key: bool = True
    allowed_systemd_units: str = "mi9-*.service,ollama.service"

    model_config = SettingsConfigDict(
        env_file=_resolve_env_file(),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def is_live_mode(self) -> bool:
        if self.demo_mode == "false":
            return True
        if self.demo_mode == "true":
            return False
        return platform.system().lower() == "linux"

    @property
    def is_default_password(self) -> bool:
        has_hash = bool(self.admin_password_hash.strip())
        default_pw = (not has_hash) and self.admin_password == "changeme-mi9"
        default_secret = self.secret_key.startswith("change-this-") or len(self.secret_key) < 24
        default_agent = self.agent_api_key == "changeme-agent-key"
        return default_pw or default_secret or default_agent

    def validate_production_security(self) -> None:
        """Fail closed in live mode when insecure default secrets or invalid URLs remain."""
        if not self.is_live_mode:
            return
        problems: list[str] = []
        if not self.admin_password_hash.strip() and self.admin_password == "changeme-mi9":
            problems.append("ADMIN_PASSWORD / ADMIN_PASSWORD_HASH usa ancora il valore predefinito")
        if self.secret_key.startswith("change-this-") or len(self.secret_key) < 24:
            problems.append("SECRET_KEY non valido o predefinito (minimo 24 caratteri casuali)")
        if self.agent_api_key == "changeme-agent-key" and self.enable_bootstrap_agent_key:
            problems.append("AGENT_API_KEY usa ancora il valore predefinito")
        for label, raw_url in (("OLLAMA_URL", self.ollama_url), ("COOLIFY_URL", self.coolify_url)):
            if raw_url.strip():
                parsed = urlparse(raw_url.strip())
                if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                    problems.append(f"{label} deve essere un URL http/https valido")
        if self.alert_telegram_bot_token.strip():
            if not re.fullmatch(r"\d+:[A-Za-z0-9_-]{20,}", self.alert_telegram_bot_token.strip()):
                problems.append("ALERT_TELEGRAM_BOT_TOKEN non ha un formato valido")
        if problems:
            raise RuntimeError(
                "Avvio bloccato in modalità produzione/live: " + "; ".join(problems)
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

    @property
    def resolved_projects_dir(self) -> Path:
        p = Path(self.projects_dir)
        if not p.is_absolute():
            p = PROJECT_ROOT / p
        return p

    @property
    def resolved_file_roots(self) -> list[Path]:
        if self.allowed_file_roots.strip():
            roots = []
            for raw in self.allowed_file_roots.split(","):
                item = raw.strip()
                if item:
                    p = Path(item)
                    if not p.is_absolute():
                        p = PROJECT_ROOT / p
                    roots.append(p.resolve())
            return roots
        backups_dir = (self.resolved_data_dir / "backups").resolve()
        backups_dir.mkdir(parents=True, exist_ok=True)
        proj = self.resolved_projects_dir
        try:
            proj.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        return [proj.resolve(), backups_dir]

    @property
    def resolved_agent_file_roots(self) -> list[Path]:
        """File manager roots permitted to AI agents (excludes backups and system dirs)."""
        proj = self.resolved_projects_dir
        try:
            proj.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        return [proj.resolve()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
