"""Thread-safe JSON persistence and telemetry ring buffer."""

from __future__ import annotations

import json
import threading
from collections import deque
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import get_settings


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _default_state() -> dict[str, Any]:
    now = utc_now_iso()
    return {
        "projects": [
            {
                "id": "proj-portfolio",
                "name": "Sito Portfolio & API",
                "slug": "portfolio-web",
                "type": "web",
                "runtime": "coolify",
                "path": "/srv/projects/portfolio-web",
                "url": "http://localhost:3000",
                "coolify_uuid": "app-portfolio-web",
                "docker_container": "web-portfolio-api",
                "status": "running",
                "deployed_by": "coolify",
                "updated_at": now,
                "description": "Sito web personale e backend FastAPI pubblicati tramite Coolify.",
            },
            {
                "id": "proj-tg-alert",
                "name": "Bot Alert Server",
                "slug": "tg-bot-server",
                "type": "telegram_bot",
                "runtime": "docker",
                "path": "/srv/projects/tg-bot-server",
                "url": "",
                "coolify_uuid": "",
                "docker_container": "tg-bot-server",
                "status": "running",
                "deployed_by": "agent",
                "updated_at": now,
                "description": "Bot Telegram 24/7 per alert CPU, temperature e spazio SSD su MI9.",
            },
            {
                "id": "proj-nightly-bkp",
                "name": "Pipeline Backup Notturno",
                "slug": "backup-nightly",
                "type": "python_script",
                "runtime": "script",
                "path": "/srv/projects/backup-nightly",
                "url": "",
                "coolify_uuid": "",
                "docker_container": "",
                "status": "idle",
                "deployed_by": "agent",
                "updated_at": now,
                "description": "Script Python automatizzato per dump PostgreSQL e volumi locali.",
            },
        ],
        "workloads": [
            {
                "id": "tg-bot-server",
                "name": "Bot Alert Server",
                "category": "telegram_bot",
                "runtime": "docker",
                "target": "tg-bot-server",
                "schedule": "Sempre attivo (24/7)",
                "description": "Notifiche Telegram su stato CPU, temperatura, spazio SSD e riavvii container.",
                "status": "running",
                "last_run": now,
                "auto_restart": True,
                "logs": [
                    "[INFO] Connesso alle API Telegram (polling attivo)",
                    "[INFO] Monitoraggio soglia SSD > 80% attivo",
                    "[OK] Heartbeat inviato al canale admin",
                ],
            },
            {
                "id": "tg-bot-ai",
                "name": "Bot Assistente AI",
                "category": "telegram_bot",
                "runtime": "docker",
                "target": "tg-bot-ai",
                "schedule": "Sempre attivo (24/7)",
                "description": "Bot Telegram collegato a Ollama locale per risposte rapide e riassunti.",
                "status": "running",
                "last_run": now,
                "auto_restart": True,
                "logs": [
                    "[INFO] Endpoint Ollama configurato su host locale",
                    "[INFO] Modello predefinito: qwen2.5:3b-instruct",
                    "[OK] In attesa di messaggi utenti autorizzati",
                ],
            },
            {
                "id": "py-backup-db",
                "name": "Backup DB Notturno",
                "category": "python_script",
                "runtime": "script",
                "target": "scripts/backup_nightly.py",
                "schedule": "Ogni notte 03:00",
                "description": "Dump compresso PostgreSQL + volumi bot con rotazione a 14 giorni.",
                "status": "idle",
                "last_run": now,
                "auto_restart": False,
                "logs": [
                    "[INFO] Ultima esecuzione completata in 12.4s",
                    "[OK] Archivio postgres_main_latest.sql.gz verificato (184 MB)",
                ],
            },
            {
                "id": "py-monitor-api",
                "name": "Monitor Siti & API",
                "category": "automation",
                "runtime": "systemd",
                "target": "mi9-site-monitor.service",
                "schedule": "Ogni 5 minuti",
                "description": "Controlla endpoint HTTP/HTTPS ospitati su Coolify e latenza API.",
                "status": "running",
                "last_run": now,
                "auto_restart": True,
                "logs": [
                    "[OK] https://api.miodominio.it -> 200 (18 ms)",
                    "[OK] https://coolify.miodominio.it -> 200 (11 ms)",
                ],
            },
        ],
        "backups": [
            {
                "id": "bkp-postgres",
                "name": "PostgreSQL Principale",
                "database_type": "PostgreSQL 16",
                "schedule": "03:00 ogni giorno",
                "command": "docker exec postgres-main pg_dumpall -U postgres | gzip > /backups/pg_latest.sql.gz",
                "last_run": now,
                "last_status": "success",
                "last_size_mb": 184.6,
                "retention_days": 14,
                "history": [
                    {"timestamp": now, "status": "success", "size_mb": 184.6, "duration_s": 11.2}
                ],
            },
            {
                "id": "bkp-coolify",
                "name": "Configurazione Coolify & Env",
                "database_type": "Coolify / SQLite + Env",
                "schedule": "03:30 ogni giorno",
                "command": "tar -czf /backups/coolify_data.tar.gz /data/coolify",
                "last_run": now,
                "last_status": "success",
                "last_size_mb": 62.1,
                "retention_days": 30,
                "history": [
                    {"timestamp": now, "status": "success", "size_mb": 62.1, "duration_s": 4.8}
                ],
            },
            {
                "id": "bkp-bots",
                "name": "Database Bot Telegram",
                "database_type": "SQLite",
                "schedule": "Ogni 6 ore",
                "command": "sqlite3 /data/bots/state.db '.backup /backups/bots_state.db'",
                "last_run": now,
                "last_status": "success",
                "last_size_mb": 14.3,
                "retention_days": 7,
                "history": [
                    {"timestamp": now, "status": "success", "size_mb": 14.3, "duration_s": 0.9}
                ],
            },
        ],
        "quick_links": [
            {
                "id": "link-coolify",
                "name": "Coolify Pannello",
                "url": "http://localhost:8000",
                "category": "Coolify",
                "description": "Pannello deploy container, domini e certificati SSL",
            },
            {
                "id": "link-api",
                "name": "API Gateway / Docs",
                "url": "http://localhost:8080/docs",
                "category": "API",
                "description": "Documentazione Swagger/OpenAPI servizi esposti",
            },
            {
                "id": "link-web",
                "name": "Sito Web Principale",
                "url": "http://localhost:3000",
                "category": "Siti Web",
                "description": "Frontend pubblico ospitato sul Mini PC",
            },
        ],
        "hardware_checklist": [
            {
                "id": "ram-type-freq",
                "label": "Tipologia e frequenza RAM",
                "expected": "Verificare DDR5 / LPDDR5 e frequenza (es. 5600 MT/s, dual-channel)",
                "verified": False,
                "notes": "",
            },
            {
                "id": "ethernet-ports",
                "label": "Porte Ethernet e velocità",
                "expected": "Verificare numero porte RJ45 e velocità (1 GbE / 2.5 GbE)",
                "verified": False,
                "notes": "",
            },
            {
                "id": "wifi-bt",
                "label": "Connettività Wi-Fi / Bluetooth",
                "expected": "Verificare chipset (es. Wi-Fi 6 / 6E) o disattivazione per uso LAN 24/7",
                "verified": False,
                "notes": "",
            },
            {
                "id": "m2-slots",
                "label": "Numero slot M.2 disponibili",
                "expected": "Verificare slot NVMe liberi per eventuale SSD secondario dati/backup",
                "verified": False,
                "notes": "",
            },
            {
                "id": "max-expansion",
                "label": "Capacità massima espansione RAM/SSD",
                "expected": "Verificare limite RAM (es. 64 GB SO-DIMM) e supporto SSD 2/4 TB",
                "verified": False,
                "notes": "",
            },
        ],
    }


class StateStore:
    """Thread-safe JSON persistence for user-managed dashboard items."""

    def __init__(self, state_file: Path | None = None) -> None:
        self._lock = threading.RLock()
        self._override_file = state_file
        self.telemetry_history: deque[dict[str, Any]] = deque(maxlen=60)

    @property
    def state_file(self) -> Path:
        if self._override_file is not None:
            self._override_file.parent.mkdir(parents=True, exist_ok=True)
            return self._override_file
        return get_settings().resolved_data_dir / "state.json"

    def _read_unlocked(self) -> dict[str, Any]:
        path = self.state_file
        if not path.exists():
            data = _default_state()
            self._write_unlocked(data)
            return data
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = _default_state()
            self._write_unlocked(data)
            return data
        defaults = _default_state()
        changed = False
        for key, value in defaults.items():
            if key not in raw:
                raw[key] = value
                changed = True
        if changed:
            self._write_unlocked(raw)
        return raw

    def _write_unlocked(self, data: dict[str, Any]) -> None:
        path = self.state_file
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)

    def read(self) -> dict[str, Any]:
        with self._lock:
            return deepcopy(self._read_unlocked())

    def update(self, mutator) -> dict[str, Any]:
        with self._lock:
            data = self._read_unlocked()
            result = mutator(data)
            self._write_unlocked(data)
            return deepcopy(result)

    def push_telemetry(self, point: dict[str, Any]) -> None:
        with self._lock:
            self.telemetry_history.append(point)

    def get_telemetry_history(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self.telemetry_history)


store = StateStore()
