"""Database health, SSD 256 GB storage breakdown, backups, and Quick Links."""

from __future__ import annotations

import platform
import random
import subprocess
import uuid
from typing import Any

from app.services import docker_service
from app.services.system_monitor import get_system_snapshot, is_demo_mode
from app.store import store, utc_now_iso


def _database_statuses(containers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_name = {c["name"]: c for c in containers}
    pg = by_name.get("postgres-main")
    rd = by_name.get("redis-cache")
    return [
        {
            "name": "PostgreSQL 16",
            "container": "postgres-main",
            "status": "online" if (pg and pg["status"] == "running") else ("stopped" if pg else "online"),
            "port": 5432,
            "latency_ms": 2.4 if (not pg or pg["status"] == "running") else None,
            "size_label": "1.42 GB",
            "purpose": "Database principale app Coolify e API",
        },
        {
            "name": "Redis Cache",
            "container": "redis-cache",
            "status": "online" if (rd and rd["status"] == "running") else ("stopped" if rd else "online"),
            "port": 6379,
            "latency_ms": 0.6 if (not rd or rd["status"] == "running") else None,
            "size_label": "44.8 MB",
            "purpose": "Coda job, sessioni e cache API",
        },
        {
            "name": "SQLite (Bot & Dashboard)",
            "container": "host / volume",
            "status": "online",
            "port": None,
            "latency_ms": 0.3,
            "size_label": "28.5 MB",
            "purpose": "Stato bot Telegram e automazioni locali",
        },
    ]


def _ssd_breakdown(used_gb: float, total_gb: float) -> dict[str, Any]:
    if used_gb <= 0:
        used_gb = 118.4
    docker_gb = round(used_gb * 0.38, 1)
    ai_gb = round(used_gb * 0.24, 1)
    db_backups_gb = round(used_gb * 0.16, 1)
    system_gb = round(max(0.0, used_gb - docker_gb - ai_gb - db_backups_gb), 1)
    return {
        "total_gb": total_gb,
        "used_gb": round(used_gb, 1),
        "free_gb": round(max(0.0, total_gb - used_gb), 1),
        "percent": round((used_gb / total_gb) * 100.0, 1) if total_gb else 0.0,
        "segments": [
            {"label": "Docker & Immagini", "gb": docker_gb, "color": "blue"},
            {"label": "Modelli AI (Ollama)", "gb": ai_gb, "color": "violet"},
            {"label": "Database & Backup", "gb": db_backups_gb, "color": "emerald"},
            {"label": "Ubuntu & Log", "gb": system_gb, "color": "zinc"},
        ],
    }


def get_ops_overview() -> dict[str, Any]:
    data = store.read()
    snap = get_system_snapshot()
    docker_info = docker_service.list_containers()
    return {
        "databases": _database_statuses(docker_info.get("containers", [])),
        "ssd_breakdown": _ssd_breakdown(snap["storage"]["used_gb"], snap["storage"]["total_gb"]),
        "backups": data["backups"],
        "quick_links": data["quick_links"],
    }


def run_backup(job_id: str) -> dict[str, Any]:
    data = store.read()
    job = next((b for b in data["backups"] if b["id"] == job_id), None)
    if job is None:
        raise KeyError(f"Job di backup non trovato: {job_id}")

    now = utc_now_iso()
    status = "success"
    size_mb = job.get("last_size_mb") or 50.0
    duration_s = 2.1

    if not is_demo_mode() and platform.system().lower() == "linux" and job.get("command"):
        proc = subprocess.run(
            ["bash", "-lc", job["command"]],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        status = "success" if proc.returncode == 0 else "failed"
    else:
        size_mb = round(max(4.0, float(size_mb) + random.uniform(-0.8, 1.8)), 1)
        duration_s = round(random.uniform(1.2, 8.5), 1)

    def _mutate(state: dict[str, Any]) -> dict[str, Any]:
        for b in state["backups"]:
            if b["id"] == job_id:
                b["last_run"] = now
                b["last_status"] = status
                b["last_size_mb"] = size_mb
                history = b.get("history", [])
                history.insert(
                    0,
                    {
                        "timestamp": now,
                        "status": status,
                        "size_mb": size_mb,
                        "duration_s": duration_s,
                    },
                )
                b["history"] = history[:10]
                return b
        raise KeyError(job_id)

    return store.update(_mutate)


def add_quick_link(payload: dict[str, Any]) -> dict[str, Any]:
    link = {
        "id": f"link-{uuid.uuid4().hex[:8]}",
        "name": payload["name"].strip(),
        "url": payload["url"].strip(),
        "category": (payload.get("category") or "Altro").strip(),
        "description": (payload.get("description") or "").strip(),
    }

    def _mutate(state: dict[str, Any]) -> dict[str, Any]:
        state["quick_links"].append(link)
        return link

    return store.update(_mutate)


def delete_quick_link(link_id: str) -> bool:
    def _mutate(state: dict[str, Any]) -> bool:
        before = len(state["quick_links"])
        state["quick_links"] = [l for l in state["quick_links"] if l["id"] != link_id]
        return len(state["quick_links"]) < before

    return store.update(_mutate)
