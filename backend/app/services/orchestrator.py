"""Persistent background script runner, crash supervisor, and APScheduler integration."""

from __future__ import annotations

import json
import os
import platform
import shlex
import subprocess
import threading
from pathlib import Path
from typing import Any

import psutil
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.config import PROJECT_ROOT, get_settings
from app.db import db, utc_now_iso
from app.services import alerts_service, backups_db

_proc_lock = threading.RLock()
_RUNNING_PROCS: dict[str, subprocess.Popen[bytes]] = {}
_scheduler: AsyncIOScheduler | None = None


def _logs_dir() -> Path:
    d = get_settings().resolved_data_dir / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def workload_log_file(workload_id: str) -> Path:
    return _logs_dir() / f"{workload_id}.log"


def read_workload_log_tail(workload_id: str, tail: int = 120) -> list[str]:
    lf = workload_log_file(workload_id)
    if not lf.exists():
        return []
    try:
        lines = lf.read_text(encoding="utf-8", errors="replace").splitlines()
        return lines[-tail:]
    except OSError:
        return []


def _resolve_script_cmd(target: str) -> list[str]:
    clean = target.strip()
    if not clean:
        raise ValueError("Comando script vuoto")
    direct = Path(clean)
    if direct.exists():
        parts = [clean]
    else:
        parts = shlex.split(clean, posix=(os.name != "nt"))
        if not parts:
            raise ValueError("Comando script vuoto")
    script_path = Path(parts[0].strip('"').strip("'"))
    if not script_path.is_absolute():
        script_path = PROJECT_ROOT / script_path
    resolved = script_path.resolve()
    allowed = [PROJECT_ROOT.resolve(), *[r.resolve() for r in get_settings().resolved_file_roots]]
    if not any(resolved.is_relative_to(root) for root in allowed):
        raise PermissionError(f"Percorso script fuori dalle directory consentite: {target}")
    if not resolved.exists():
        raise FileNotFoundError(f"Script non trovato: {resolved}")
    py_exe = os.sys.executable or ("python3" if platform.system().lower() == "linux" else "python")
    return [py_exe, str(resolved), *parts[1:]]


def start_background_script(
    workload_id: str,
    target: str,
    env_overrides: dict[str, str] | None = None,
    resource_limits: dict[str, Any] | None = None,
) -> int:
    """Spawn a non-blocking background Python process with stdout/stderr logged to disk."""
    cmd = _resolve_script_cmd(target)
    lf = workload_log_file(workload_id)
    env = os.environ.copy()
    if env_overrides:
        env.update({str(k): str(v) for k, v in env_overrides.items()})

    # Apply memory cap on POSIX if configured
    preexec = None
    mem_mb = (resource_limits or {}).get("mem_mb")
    if os.name == "posix" and mem_mb:
        try:
            limit_bytes = int(mem_mb) * 1024 * 1024
            import resource

            def _apply_limits() -> None:
                resource.setrlimit(resource.RLIMIT_AS, (limit_bytes, limit_bytes))

            preexec = _apply_limits
        except Exception:
            preexec = None

    with _proc_lock:
        old = _RUNNING_PROCS.get(workload_id)
        if old and old.poll() is None:
            return old.pid

        log_fh = open(lf, "ab")
        log_fh.write(f"[{utc_now_iso()}] Avvio background: {' '.join(cmd)}\n".encode("utf-8"))
        log_fh.flush()
        popen_kwargs: dict[str, Any] = {
            "stdout": log_fh,
            "stderr": subprocess.STDOUT,
            "stdin": subprocess.DEVNULL,
            "env": env,
            "cwd": str(Path(cmd[1]).parent),
        }
        if os.name == "posix":
            popen_kwargs["start_new_session"] = True
            if preexec:
                popen_kwargs["preexec_fn"] = preexec
        else:
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP

        proc = subprocess.Popen(cmd, **popen_kwargs)
        log_fh.close()
        _RUNNING_PROCS[workload_id] = proc
        with db.connect() as conn:
            conn.execute(
                "UPDATE workloads SET status = 'running', pid = ?, last_run = ? WHERE id = ?",
                (proc.pid, utc_now_iso(), workload_id),
            )
        return proc.pid


def stop_background_script(workload_id: str) -> bool:
    with _proc_lock:
        proc = _RUNNING_PROCS.pop(workload_id, None)
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
            with db.connect() as conn:
                conn.execute(
                    "UPDATE workloads SET status = 'stopped', pid = NULL, last_exit_code = ? WHERE id = ?",
                    (proc.returncode, workload_id),
                )
            return True

    # Fallback check DB pid via psutil
    with db.connect() as conn:
        row = conn.execute("SELECT pid FROM workloads WHERE id = ?", (workload_id,)).fetchone()
        pid = row["pid"] if row else None
    if pid:
        try:
            p = psutil.Process(int(pid))
            p.terminate()
            p.wait(timeout=3)
        except Exception:
            pass
    with db.connect() as conn:
        conn.execute("UPDATE workloads SET status = 'stopped', pid = NULL WHERE id = ?", (workload_id,))
    return False


def supervise_workloads() -> None:
    """Check background processes for crashes and auto-restart if configured."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, name, target, runtime, status, auto_restart, pid, resource_limits_json FROM workloads WHERE runtime = 'script'"
        ).fetchall()

    for r in rows:
        wid = r["id"]
        with _proc_lock:
            proc = _RUNNING_PROCS.get(wid)
        if proc is None:
            continue
        code = proc.poll()
        if code is None:
            continue

        # Process terminated
        with _proc_lock:
            _RUNNING_PROCS.pop(wid, None)
        with db.connect() as conn:
            conn.execute(
                "UPDATE workloads SET pid = NULL, last_exit_code = ?, status = ? WHERE id = ?",
                (code, "idle" if code == 0 else "error", wid),
            )
        if code != 0:
            alerts_service.create_alert(
                "warning",
                f"workload:{wid}",
                f"Script '{r['name']}' terminato con errore (exit {code})",
                "Verifica i log dello script.",
            )
            if r["auto_restart"]:
                try:
                    limits = json.loads(r["resource_limits_json"] or "{}")
                    start_background_script(wid, r["target"], resource_limits=limits)
                except Exception:
                    pass


def sync_scheduler_jobs() -> None:
    if _scheduler is None:
        return
    for job in _scheduler.get_jobs():
        if job.id.startswith("wl-") or job.id.startswith("bkp-"):
            job.remove()

    with db.connect() as conn:
        wl_rows = conn.execute(
            "SELECT id, target, schedule_cron, resource_limits_json FROM workloads WHERE schedule_cron != '' AND runtime = 'script'"
        ).fetchall()
        bkp_rows = conn.execute(
            "SELECT id, schedule_cron FROM backups WHERE schedule_cron != ''"
        ).fetchall()

    for w in wl_rows:
        try:
            trigger = CronTrigger.from_crontab(w["schedule_cron"])
            limits = json.loads(w["resource_limits_json"] or "{}")
            _scheduler.add_job(
                start_background_script,
                trigger=trigger,
                id=f"wl-{w['id']}",
                args=[w["id"], w["target"]],
                kwargs={"resource_limits": limits},
                replace_existing=True,
            )
        except Exception:
            pass

    for b in bkp_rows:
        try:
            trigger = CronTrigger.from_crontab(b["schedule_cron"])
            _scheduler.add_job(
                backups_db.run_backup,
                trigger=trigger,
                id=f"bkp-{b['id']}",
                args=[b["id"]],
                replace_existing=True,
            )
        except Exception:
            pass


def start_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        return
    _scheduler = AsyncIOScheduler()
    _scheduler.add_job(supervise_workloads, "interval", seconds=15, id="sys-supervisor", replace_existing=True)
    _scheduler.add_job(alerts_service.evaluate_system_alerts, "interval", seconds=60, id="sys-alerts", replace_existing=True)
    sync_scheduler_jobs()
    _scheduler.start()


def shutdown_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
    _scheduler = None
    with _proc_lock:
        for wid in list(_RUNNING_PROCS.keys()):
            stop_background_script(wid)
