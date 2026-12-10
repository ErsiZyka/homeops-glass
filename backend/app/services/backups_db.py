"""Real database health checks, cached SSD accounting, safe backups with disk guard/retention, and restore."""

from __future__ import annotations

import gzip
import hashlib
import os
import random
import shutil
import socket
import sqlite3
import tarfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import docker

from app.config import get_settings
from app.db import db, utc_now_iso
from app.security import redact_secrets, safe_extract_archive, validate_http_url
from app.services import docker_service
from app.services.system_monitor import get_system_snapshot, is_demo_mode
from app.store import store

_TAR_EXCLUDES = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", "backups"}
_ssd_cache_lock = threading.Lock()
_ssd_cache: tuple[float, dict[str, Any]] | None = None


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
            if p.is_file() and not p.is_symlink():
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
    except OSError:
        return 0.0
    return round(total / (1024**3), 2)


def _sqlite_latency_ms() -> float:
    t0 = time.perf_counter()
    try:
        with db.connect() as conn:
            conn.execute("SELECT 1").fetchone()
        return round((time.perf_counter() - t0) * 1000.0, 2)
    except Exception:
        return 0.5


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
            "latency_ms": _sqlite_latency_ms(),
            "size_label": f"{db_size_mb} MB",
            "purpose": "Stato piattaforma, progetti, token e audit log",
        },
    ]


def _ssd_breakdown(used_gb: float, total_gb: float) -> dict[str, Any]:
    global _ssd_cache
    now = time.monotonic()
    with _ssd_cache_lock:
        if _ssd_cache is not None and (now - _ssd_cache[0]) < 60.0:
            return dict(_ssd_cache[1])

    if is_demo_mode():
        if used_gb <= 0:
            used_gb = 118.4
        docker_gb = round(used_gb * 0.38, 1)
        ai_gb = round(used_gb * 0.24, 1)
        db_backups_gb = round(used_gb * 0.16, 1)
        system_gb = round(max(0.0, used_gb - docker_gb - ai_gb - db_backups_gb), 1)
    else:
        docker_gb = 0.0
        client = None
        try:
            client = docker.from_env(timeout=2)
            df = client.df()
            images_sz = sum(img.get("Size", 0) for img in df.get("Images", []))
            vols_sz = sum((v.get("UsageData") or {}).get("Size", 0) for v in df.get("Volumes", []))
            docker_gb = round((images_sz + vols_sz) / (1024**3), 2)
        except Exception:
            docker_gb = 0.0
        finally:
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass

        settings = get_settings()
        backups_gb = _dir_size_gb(settings.resolved_data_dir)
        projects_gb = _dir_size_gb(settings.resolved_projects_dir)
        ai_gb = round(projects_gb, 2)
        db_backups_gb = round(backups_gb, 2)
        system_gb = round(max(0.0, used_gb - docker_gb - ai_gb - db_backups_gb), 2)

    result = {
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
    with _ssd_cache_lock:
        _ssd_cache = (now, result)
    return result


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


def _check_free_disk(target_dir: Path, min_free_mb: int = 256) -> None:
    usage = shutil.disk_usage(str(target_dir))
    free_mb = usage.free / (1024 * 1024)
    pct_free = (usage.free / usage.total * 100.0) if usage.total else 100.0
    if free_mb < min_free_mb or pct_free < 5.0:
        raise RuntimeError(
            f"Spazio SSD insufficiente per eseguire il backup ({free_mb:.0f} MB / {pct_free:.1f}% liberi)"
        )


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            buf = fh.read(65536)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def _enforce_job_retention(job_id: str, retention_days: int) -> None:
    bdir = _backup_dir().resolve()
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, retention_days))
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, timestamp, artifact_path FROM backup_runs WHERE backup_id = ? AND artifact_path != '' ORDER BY id DESC",
            (job_id,),
        ).fetchall()
    for idx, r in enumerate(rows):
        if idx < 3:
            continue
        p = Path(r["artifact_path"]).resolve()
        if not p.is_relative_to(bdir) or not p.is_file():
            continue
        try:
            ts = datetime.fromisoformat(r["timestamp"].replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
        except ValueError:
            ts = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
        if ts < cutoff or idx >= 20:
            p.unlink(missing_ok=True)


def enforce_all_retentions() -> None:
    for job in store.list_backups():
        _enforce_job_retention(job["id"], int(job.get("retention_days") or 14))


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
    sha256 = ""
    message = ""
    size_mb = float(job.get("last_size_mb") or 1.0)

    try:
        _check_free_disk(bdir)
        if strategy == "sqlite_platform":
            dest = bdir / f"mi9_control_{stamp}.db"
            dst_conn = sqlite3.connect(str(dest))
            try:
                with db.connect() as src_conn:
                    src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
            artifact_path = str(dest)
            sha256 = _sha256_file(dest)
            size_mb = round(dest.stat().st_size / (1024 * 1024), 3)
            message = f"Snapshot SQLite creato: {dest.name}"
        elif strategy == "tar_dir":
            src_dir = get_settings().resolved_projects_dir.resolve()
            data_dir = get_settings().resolved_data_dir.resolve()
            if src_dir.exists() and any(src_dir.iterdir()):
                dest = bdir / f"projects_{stamp}.tar.gz"
                dest_resolved = dest.resolve()

                def _tar_filter(ti: tarfile.TarInfo) -> tarfile.TarInfo | None:
                    p = (src_dir / ti.name).resolve() if not ti.name.startswith(src_dir.name) else None
                    parts = Path(ti.name).parts
                    if any(part in _TAR_EXCLUDES for part in parts):
                        return None
                    if p == dest_resolved or p == bdir.resolve() or (data_dir / "backups").resolve() == p:
                        return None
                    if ti.issym() or ti.islnk():
                        return None
                    return ti

                with tarfile.open(dest, "w:gz") as tf:
                    tf.add(src_dir, arcname=src_dir.name, filter=_tar_filter)
                artifact_path = str(dest)
                sha256 = _sha256_file(dest)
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
                try:
                    container = client.containers.get(job.get("target") or "postgres-main")
                    exec_created = client.api.exec_create(
                        container.id, ["pg_dumpall", "-U", "postgres"], stderr=True
                    )
                    exec_id = exec_created["Id"]
                    stream = client.api.exec_start(exec_id, stream=True, demux=True)
                    dest = bdir / f"postgres_{stamp}.sql.gz"
                    bytes_written = 0
                    stderr_chunks: list[bytes] = []
                    with gzip.open(dest, "wb") as gz:
                        for stdout_chunk, stderr_chunk in stream:
                            if stdout_chunk:
                                gz.write(stdout_chunk)
                                bytes_written += len(stdout_chunk)
                            if stderr_chunk and sum(len(c) for c in stderr_chunks) < 2048:
                                stderr_chunks.append(stderr_chunk)
                    inspect = client.api.exec_inspect(exec_id)
                    exit_code = inspect.get("ExitCode")
                    if exit_code != 0 or bytes_written == 0:
                        dest.unlink(missing_ok=True)
                        status = "failed"
                        err_text = redact_secrets(b"".join(stderr_chunks).decode("utf-8", errors="replace").strip())
                        message = (
                            f"pg_dumpall fallito (exit={exit_code})"
                            + (f": {err_text[:240]}" if err_text else " o output vuoto")
                        )
                    else:
                        artifact_path = str(dest)
                        sha256 = _sha256_file(dest)
                        size_mb = round(dest.stat().st_size / (1024 * 1024), 3)
                        message = f"Dump PostgreSQL salvato: {dest.name}"
                finally:
                    client.close()
    except Exception as exc:
        status = "failed"
        message = redact_secrets(str(exc))

    duration_s = round(max(0.1, time.perf_counter() - t0), 2)
    with db.connect() as conn:
        conn.execute(
            "UPDATE backups SET last_run = ?, last_status = ?, last_size_mb = ? WHERE id = ?",
            (now, status, size_mb, job_id),
        )
        conn.execute(
            """INSERT INTO backup_runs (backup_id, timestamp, status, size_mb, duration_s, artifact_path, message, sha256)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (job_id, now, status, size_mb, duration_s, artifact_path, message, sha256),
        )
    _enforce_job_retention(job_id, int(job.get("retention_days") or 14))
    return next(b for b in store.list_backups() if b["id"] == job_id)


def restore_backup(job_id: str, artifact_path: str | None = None) -> dict[str, Any]:
    """Restore the latest (or specified) backup artifact safely inside backups dir with checksum verification."""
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
                return {"ok": True, "mode": "demo", "restored": True, "message": f"Ripristino simulato per {job['name']}"}
            raise FileNotFoundError("Nessun file di backup disponibile per il ripristino")
        chosen = with_artifact[0]["artifact_path"]

    target_file = Path(chosen).resolve()
    if not target_file.is_relative_to(bdir) or not target_file.is_file():
        raise PermissionError("Percorso backup non valido o fuori dalla cartella protetta")

    # Verify SHA-256 digest when recorded in DB
    checksum_verified = False
    with db.connect() as conn:
        run_row = conn.execute(
            "SELECT sha256 FROM backup_runs WHERE backup_id = ? AND artifact_path = ? ORDER BY id DESC LIMIT 1",
            (job_id, str(target_file)),
        ).fetchone()
        if run_row and run_row["sha256"]:
            actual = _sha256_file(target_file)
            if actual != run_row["sha256"]:
                raise PermissionError("Checksum SHA-256 del backup non corrispondente: ripristino bloccato")
            checksum_verified = True

    strategy = job.get("strategy")
    if strategy == "sqlite_platform":
        safety = bdir / f"pre_restore_{utc_now_iso().replace(':', '-')}.db"
        safety_conn = sqlite3.connect(str(safety))
        try:
            with db.connect() as cur_conn:
                cur_conn.backup(safety_conn)
        finally:
            safety_conn.close()

        src = sqlite3.connect(str(target_file))
        try:
            integrity = src.execute("PRAGMA integrity_check;").fetchone()
            if not integrity or integrity[0] != "ok":
                raise ValueError("Archivio SQLite corrotto")
            with db.connect() as dst:
                src.backup(dst)
        finally:
            src.close()
        return {"ok": True, "mode": "live", "restored": True, "checksum_verified": checksum_verified, "restored_from": target_file.name, "safety_copy": safety.name}

    if strategy == "tar_dir":
        proj_dir = get_settings().resolved_projects_dir.resolve()
        dest_parent = proj_dir.parent
        dest_parent.mkdir(parents=True, exist_ok=True)
        safe_extract_archive(
            target_file,
            target_file.name,
            dest_parent,
            required_prefix=f"{proj_dir.name}/",
        )
        return {"ok": True, "mode": "live", "restored": True, "checksum_verified": checksum_verified, "restored_from": target_file.name}

    chk_note = (
        "SHA-256 verificato"
        if checksum_verified
        else "nessun checksum SHA-256 registrato in cronologia"
    )
    return {
        "ok": True,
        "mode": "live",
        "restored": False,
        "requires_manual_restore": True,
        "checksum_verified": checksum_verified,
        "message": f"Archivio verificato ({chk_note}), richiede ripristino manuale PostgreSQL: {target_file.name}",
    }


def add_quick_link(payload: dict[str, Any]) -> dict[str, Any]:
    import uuid

    clean_url = validate_http_url(payload["url"], allow_empty=False)
    link = {
        "id": f"link-{uuid.uuid4().hex[:8]}",
        "name": payload["name"].strip(),
        "url": clean_url,
        "category": (payload.get("category") or "Altro").strip(),
        "description": (payload.get("description") or "").strip(),
    }
    return store.add_quick_link(link)


def delete_quick_link(link_id: str) -> bool:
    return store.delete_quick_link(link_id)


def create_backup_job(payload: dict[str, Any]) -> dict[str, Any]:
    import uuid
    from apscheduler.triggers.cron import CronTrigger
    from app.services import orchestrator

    cron_expr = (payload.get("schedule_cron") or "").strip()
    if cron_expr:
        try:
            CronTrigger.from_crontab(cron_expr)
        except ValueError as exc:
            raise ValueError(f"Espressione cron non valida: {cron_expr}") from exc

    job_id = f"bkp-{uuid.uuid4().hex[:8]}"
    strategy = payload.get("strategy", "sqlite_platform")
    db_type = payload.get("database_type", "sqlite")
    retention = max(1, min(365, int(payload.get("retention_days") or 14)))
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO backups (id, name, database_type, strategy, target, schedule, schedule_cron, last_status, retention_days)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'idle', ?)""",
            (
                job_id,
                payload["name"].strip(),
                db_type,
                strategy,
                (payload.get("target") or "").strip(),
                (payload.get("schedule") or ("Schedulato" if cron_expr else "Manuale")).strip(),
                cron_expr,
                retention,
            ),
        )
    orchestrator.sync_scheduler_jobs()
    return next(b for b in store.list_backups() if b["id"] == job_id)


def delete_backup_job(job_id: str) -> bool:
    from app.services import orchestrator

    with db.connect() as conn:
        cur = conn.execute("DELETE FROM backups WHERE id = ?", (job_id,))
        deleted = cur.rowcount > 0
    if deleted:
        orchestrator.sync_scheduler_jobs()
    return deleted
