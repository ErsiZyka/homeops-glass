"""Real database health checks, SSD space accounting, safe backups, and restore."""

from __future__ import annotations

import gzip
import random
import shutil
import socket
import sqlite3
import tarfile
import time
from pathlib import Path
from typing import Any

import docker

from app.config import get_settings
from app.db import db, utc_now_iso
from app.services import docker_service
from app.services.system_monitor import get_system_snapshot, is_demo_mode
from app.store import store


def _tcp_probe_ms(host: str, port: int, timeout: float = 1.0) -> float | None:
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return round((time.perf_counter() - t0) * 1000.0, 2)
    except OSError:
        return None


def _dir_size_gb(path: Path) -> float:
    if not path.exists():
        return 0.0
    total = 0
    try:
        for p in path.rglob("*"):
            if p.is_file():
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
    except OSError:
        return 0.0
    return round(total / (1024**3), 2)


def _database_statuses(containers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    demo = is_demo_mode()
    by_name = {c["name"]: c for c in containers}
    pg = by_name.get("postgres-main")
    rd = by_name.get("redis-cache")

    if demo:
        pg_status = "online" if (pg and pg["status"] == "running") else "stopped"
        rd_status = "online" if (rd and rd["status"] == "running") else "stopped"
        pg_latency = 2.4 if pg_status == "online" else None
        rd_latency = 0.6 if rd_status == "online" else None
    else:
        pg_latency = _tcp_probe_ms("127.0.0.1", 5432) or _tcp_probe_ms("host.docker.internal", 5432)
        rd_latency = _tcp_probe_ms("127.0.0.1", 6379) or _tcp_probe_ms("host.docker.internal", 6379)
        pg_status = (
            "online"
            if (pg_latency is not None or (pg and pg["status"] == "running"))
            else ("stopped" if pg else "not_installed")
        )
        rd_status = (
            "online"
            if (rd_latency is not None or (rd and rd["status"] == "running"))
            else ("stopped" if rd else "not_installed")
        )

    db_size_mb = round(db.db_path.stat().st_size / (1024 * 1024), 2) if db.db_path.exists() else 0.1
    return [
        {
            "name": "PostgreSQL 16",
            "container": "postgres-main",
            "status": pg_status,
            "port": 5432,
            "latency_ms": pg_latency,
            "size_label": pg.get("state_text", "-") if pg else ("n/d" if not demo else "1.42 GB"),
            "purpose": "Database principale app Coolify e API",
        },
        {
            "name": "Redis Cache",
            "container": "redis-cache",
            "status": rd_status,
            "port": 6379,
            "latency_ms": rd_latency,
            "size_label": rd.get("state_text", "-") if rd else ("n/d" if not demo else "44.8 MB"),
            "purpose": "Coda job, sessioni e cache API",
        },
        {
            "name": "SQLite (MI9 Control)",
            "container": db.db_path.name,
            "status": "online",
            "port": None,
            "latency_ms": 0.2,
            "size_label": f"{db_size_mb} MB",
            "purpose": "Stato piattaforma, progetti, token e audit log",
        },
    ]


def _ssd_breakdown(used_gb: float, total_gb: float) -> dict[str, Any]:
    if is_demo_mode():
        if used_gb <= 0:
            used_gb = 118.4
        docker_gb = round(used_gb * 0.38, 1)
        ai_gb = round(used_gb * 0.24, 1)
        db_backups_gb = round(used_gb * 0.16, 1)
        system_gb = round(max(0.0, used_gb - docker_gb - ai_gb - db_backups_gb), 1)
    else:
        docker_gb = 0.0
        try:
            client = docker.from_env(timeout=2)
            df = client.df()
            images_sz = sum(img.get("Size", 0) for img in df.get("Images", []))
            vols_sz = sum((v.get("UsageData") or {}).get("Size", 0) for v in df.get("Volumes", []))
            docker_gb = round((images_sz + vols_sz) / (1024**3), 2)
            client.close()
        except Exception:
            docker_gb = 0.0

        settings = get_settings()
        backups_gb = _dir_size_gb(settings.resolved_data_dir)
        projects_gb = _dir_size_gb(settings.resolved_projects_dir)
        ai_gb = round(projects_gb, 2)
        db_backups_gb = round(backups_gb, 2)
        system_gb = round(max(0.0, used_gb - docker_gb - ai_gb - db_backups_gb), 2)

    return {
        "total_gb": total_gb,
        "used_gb": round(used_gb, 1),
        "free_gb": round(max(0.0, total_gb - used_gb), 1),
        "percent": round((used_gb / total_gb) * 100.0, 1) if total_gb else 0.0,
        "segments": [
            {"label": "Docker & Volumi", "gb": docker_gb, "color": "blue"},
            {"label": "Progetti / AI", "gb": ai_gb, "color": "violet"},
            {"label": "Dati & Backup MI9", "gb": db_backups_gb, "color": "emerald"},
            {"label": "OS & Altro", "gb": system_gb, "color": "zinc"},
        ],
    }


def get_ops_overview() -> dict[str, Any]:
    snap = get_system_snapshot()
    docker_info = docker_service.list_containers(include_stats=False)
    return {
        "databases": _database_statuses(docker_info.get("containers", [])),
        "ssd_breakdown": _ssd_breakdown(snap["storage"]["used_gb"], snap["storage"]["total_gb"]),
        "backups": store.list_backups(),
        "quick_links": store.list_quick_links(),
    }


def _backup_dir() -> Path:
    d = get_settings().resolved_data_dir / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def run_backup(job_id: str) -> dict[str, Any]:
    backups = store.list_backups()
    job = next((b for b in backups if b["id"] == job_id), None)
    if job is None:
        raise KeyError(f"Job di backup non trovato: {job_id}")

    now = utc_now_iso()
    stamp = now.replace(":", "-")
    bdir = _backup_dir()
    strategy = job.get("strategy", "sqlite_platform")
    t0 = time.perf_counter()
    status = "success"
    artifact_path = ""
    message = ""
    size_mb = float(job.get("last_size_mb") or 1.0)

    try:
        if strategy == "sqlite_platform":
            dest = bdir / f"mi9_control_{stamp}.db"
            with db.connect() as src_conn:
                dst_conn = sqlite3.connect(str(dest))
                src_conn.backup(dst_conn)
                dst_conn.close()
            artifact_path = str(dest)
            size_mb = round(dest.stat().st_size / (1024 * 1024), 3)
            message = f"Snapshot SQLite creato: {dest.name}"
        elif strategy == "tar_dir":
            src_dir = get_settings().resolved_projects_dir
            if src_dir.exists() and any(src_dir.iterdir()):
                dest = bdir / f"projects_{stamp}.tar.gz"
                with tarfile.open(dest, "w:gz") as tf:
                    tf.add(src_dir, arcname="projects")
                artifact_path = str(dest)
                size_mb = round(dest.stat().st_size / (1024 * 1024), 3)
                message = f"Archivio progetti creato: {dest.name}"
            else:
                if is_demo_mode():
                    size_mb = round(max(4.0, size_mb + random.uniform(-0.4, 1.2)), 1)
                    message = "Archivio progetti simulato (Preview Mode)"
                else:
                    status = "failed"
                    message = f"Cartella progetti vuota o inesistente: {src_dir}"
        elif strategy == "postgres_docker":
            if is_demo_mode():
                size_mb = round(max(10.0, size_mb + random.uniform(-0.8, 1.5)), 1)
                message = "Dump PostgreSQL simulato (Preview Mode)"
            else:
                client = docker.from_env(timeout=5)
                container = client.containers.get(job.get("target") or "postgres-main")
                res = container.exec_run(["pg_dumpall", "-U", "postgres"])
                client.close()
                if res.exit_code != 0:
                    status = "failed"
                    message = f"pg_dumpall exit {res.exit_code}"
                else:
                    dest = bdir / f"postgres_{stamp}.sql.gz"
                    with gzip.open(dest, "wb") as gz:
                        gz.write(res.output)
                    artifact_path = str(dest)
                    size_mb = round(dest.stat().st_size / (1024 * 1024), 3)
                    message = f"Dump PostgreSQL salvato: {dest.name}"
    except Exception as exc:
        status = "failed"
        message = str(exc)

    duration_s = round(max(0.1, time.perf_counter() - t0), 2)
    with db.connect() as conn:
        conn.execute(
            "UPDATE backups SET last_run = ?, last_status = ?, last_size_mb = ? WHERE id = ?",
            (now, status, size_mb, job_id),
        )
        conn.execute(
            """INSERT INTO backup_runs (backup_id, timestamp, status, size_mb, duration_s, artifact_path, message)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (job_id, now, status, size_mb, duration_s, artifact_path, message),
        )

    return next(b for b in store.list_backups() if b["id"] == job_id)


def restore_backup(job_id: str, artifact_path: str | None = None) -> dict[str, Any]:
    """Restore the latest (or specified) backup artifact safely inside backups dir."""
    backups = store.list_backups()
    job = next((b for b in backups if b["id"] == job_id), None)
    if job is None:
        raise KeyError(f"Job di backup non trovato: {job_id}")

    bdir = _backup_dir().resolve()
    chosen = artifact_path
    if not chosen:
        with_artifact = [h for h in job.get("history", []) if h.get("artifact_path")]
        if not with_artifact:
            if is_demo_mode():
                return {"ok": True, "mode": "demo", "message": f"Ripristino simulato per {job['name']}"}
            raise FileNotFoundError("Nessun file di backup disponibile per il ripristino")
        chosen = with_artifact[0]["artifact_path"]

    target_file = Path(chosen).resolve()
    if not target_file.is_relative_to(bdir) or not target_file.is_file():
        raise PermissionError("Percorso backup non valido o fuori dalla cartella protetta")

    strategy = job.get("strategy")
    if strategy == "sqlite_platform":
        # Safety copy before overwriting live DB
        safety = bdir / f"pre_restore_{utc_now_iso().replace(':', '-')}.db"
        shutil.copy2(db.db_path, safety)
        src = sqlite3.connect(str(target_file))
        with db.connect() as dst:
            src.backup(dst)
        src.close()
        return {"ok": True, "mode": "live", "restored_from": target_file.name, "safety_copy": safety.name}

    if strategy == "tar_dir":
        dest_parent = get_settings().resolved_projects_dir.parent
        dest_parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(target_file, "r:gz") as tf:
            for member in tf.getmembers():
                resolved = (dest_parent / member.name).resolve()
                if not resolved.is_relative_to(dest_parent.resolve()):
                    raise PermissionError(f"Archivio non sicuro: {member.name}")
            tf.extractall(dest_parent)
        return {"ok": True, "mode": "live", "restored_from": target_file.name}

    return {"ok": True, "mode": "live", "message": f"File verificato per ripristino manuale: {target_file.name}"}


def add_quick_link(payload: dict[str, Any]) -> dict[str, Any]:
    import uuid

    link = {
        "id": f"link-{uuid.uuid4().hex[:8]}",
        "name": payload["name"].strip(),
        "url": payload["url"].strip(),
        "category": (payload.get("category") or "Altro").strip(),
        "description": (payload.get("description") or "").strip(),
    }
    return store.add_quick_link(link)


def delete_quick_link(link_id: str) -> bool:
    return store.delete_quick_link(link_id)
