"""Persistent background runner, crash supervisor with circuit breaker, log rotation, and APScheduler."""

from __future__ import annotations

import json
import logging
import os
import platform
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

import psutil
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.config import get_settings
from app.db import db, utc_now_iso
from app.security import decrypt_secret_dict, redact_secrets
from app.services import alerts_service, backups_db

logger = logging.getLogger("mi9.orchestrator")

MAX_LOG_BYTES = 10 * 1024 * 1024  # 10 MB per workload log
_TAIL_READ_BYTES = 131072  # 128 KB max read into RAM
_MAX_CRASHES_PER_WINDOW = 5
_CRASH_WINDOW_SECONDS = 300.0

_proc_lock = threading.RLock()
_scheduler_lock = threading.RLock()
_RUNNING_PROCS: dict[str, subprocess.Popen[bytes]] = {}
_CRASH_HISTORY: dict[str, deque[float]] = defaultdict(deque)
_NEXT_RESTART_AT: dict[str, float] = {}
_scheduler: AsyncIOScheduler | None = None


def _logs_dir() -> Path:
    d = get_settings().resolved_data_dir / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def workload_log_file(workload_id: str) -> Path:
    safe_id = "".join(c for c in workload_id if c.isalnum() or c in {"-", "_"}) or "workload"
    return _logs_dir() / f"{safe_id}.log"


def _rotate_log_if_needed(lf: Path) -> None:
    try:
        if lf.exists() and lf.stat().st_size > MAX_LOG_BYTES:
            rotated = lf.with_suffix(".log.1")
            if rotated.exists():
                rotated.unlink(missing_ok=True)
            lf.replace(rotated)
    except OSError:
        pass


def read_workload_log_tail(workload_id: str, tail: int = 120) -> list[str]:
    """Read only the last bytes from EOF to prevent OOM in 512m containers."""
    lf = workload_log_file(workload_id)
    if not lf.exists():
        return []
    try:
        size = lf.stat().st_size
        with open(lf, "rb") as fh:
            if size > _TAIL_READ_BYTES:
                fh.seek(size - _TAIL_READ_BYTES)
                chunk = fh.read()
                lines = chunk.decode("utf-8", errors="replace").splitlines()
                # Drop potentially split first line when seeking mid-file
                lines = lines[1:] if len(lines) > 1 else lines
            else:
                lines = fh.read().decode("utf-8", errors="replace").splitlines()
        return [redact_secrets(line) for line in lines[-tail:]]
    except OSError:
        return []


def _build_sanitized_env(env_overrides: dict[str, str] | None = None) -> dict[str, str]:
    """Build minimal allowlisted environment for child workloads (NEVER inherit SECRET_KEY/admin tokens)."""
    env: dict[str, str] = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "PYTHONUNBUFFERED": "1",
    }
    if os.name == "nt":
        for key in ("SYSTEMROOT", "COMSPEC", "TEMP", "TMP", "PATHEXT", "WINDIR"):
            if key in os.environ:
                env[key] = os.environ[key]
    if env_overrides:
        env.update({str(k): str(v) for k, v in env_overrides.items()})
    return env


def _projects_root() -> Path:
    root = get_settings().resolved_projects_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _resolve_script_cmd(target: str) -> tuple[list[str], Path]:
    """Resolve user-created script targets strictly confined inside resolved_projects_dir."""
    clean = target.strip()
    if not clean:
        raise ValueError("Comando script vuoto")
    proj_root = _projects_root()
    direct = Path(clean)
    if direct.exists() and direct.is_file():
        parts = [clean]
    else:
        parts = shlex.split(clean, posix=(os.name != "nt"))
        if not parts:
            raise ValueError("Comando script vuoto")

    raw_script = Path(parts[0].strip('"').strip("'"))
    script_path = raw_script if raw_script.is_absolute() else (proj_root / raw_script)
    if script_path.is_symlink():
        real_target = script_path.resolve()
        if not real_target.is_relative_to(proj_root):
            raise PermissionError(f"Symlink fuori da {proj_root}: {target}")
        resolved = real_target
    else:
        resolved = script_path.resolve()
    if not resolved.is_relative_to(proj_root):
        raise PermissionError(f"Percorso script fuori dalla directory progetti ({proj_root}): {target}")
    if not resolved.is_file():
        raise FileNotFoundError(f"Script non trovato: {resolved}")
    if resolved.suffix.lower() != ".py":
        raise PermissionError("Solo script .py possono essere avviati come workload script generici")

    py_exe = sys.executable or ("python3" if platform.system().lower() == "linux" else "python")
    return [py_exe, str(resolved)], resolved.parent


def _validate_runtime_argv(argv: list[str], cwd: Path) -> tuple[list[str], Path]:
    """Validate structured multi-runtime command (project venv python, uvicorn, node, http.server)."""
    proj_root = _projects_root()
    resolved_cwd = cwd.resolve()
    if not resolved_cwd.is_relative_to(proj_root) or not resolved_cwd.is_dir():
        raise PermissionError(f"Working directory fuori da projects_dir: {cwd}")
    if not argv:
        raise ValueError("Comando vuoto")
    exe = argv[0]
    exe_path = Path(exe)
    allowed_names = {"python", "python3", "python.exe", "python3.exe", "node", "node.exe", "npm", "npm.cmd"}
    if exe_path.name.lower() not in allowed_names:
        resolved_exe = exe_path.resolve()
        if not resolved_exe.is_relative_to(proj_root):
            raise PermissionError(f"Eseguibile non consentito: {exe}")
    if len(argv) >= 2:
        arg1 = Path(argv[1])
        if arg1.is_absolute() and not arg1.resolve().is_relative_to(proj_root):
            raise PermissionError(f"Argomento fuori da projects_dir: {arg1}")
    return [str(a) for a in argv], resolved_cwd


def _load_workload_env(workload_id: str) -> dict[str, str]:
    """Load decrypted project/workload env vars for auto-restart, cron, and manual actions."""
    env: dict[str, str] = {}
    slug = workload_id[3:] if workload_id.startswith("wl-") else workload_id
    with db.connect() as conn:
        proj_row = conn.execute(
            "SELECT path, env_encrypted FROM projects WHERE slug = ?", (slug,)
        ).fetchone()
        wl_row = conn.execute(
            "SELECT env_encrypted FROM workloads WHERE id = ?", (workload_id,)
        ).fetchone()
    if proj_row:
        if proj_row["env_encrypted"]:
            try:
                env.update({str(k): str(v) for k, v in decrypt_secret_dict(proj_row["env_encrypted"]).items()})
            except ValueError:
                pass
        env_file = Path(proj_row["path"]).parent / ".env"
        if not env and env_file.is_file():
            for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                if "=" in line and not line.strip().startswith("#"):
                    k, v = line.split("=", 1)
                    env[k.strip()] = v.strip()
    if wl_row and wl_row["env_encrypted"]:
        try:
            env.update({str(k): str(v) for k, v in decrypt_secret_dict(wl_row["env_encrypted"]).items()})
        except ValueError:
            pass
    return env


def start_background_script(
    workload_id: str,
    target: str,
    env_overrides: dict[str, str] | None = None,
    resource_limits: dict[str, Any] | None = None,
    argv: list[str] | None = None,
    cwd: Path | None = None,
) -> int:
    """Spawn a persistent non-blocking background process with sanitized env & rotated log file."""
    if argv is not None:
        base_cwd = cwd or _projects_root()
        cmd, run_cwd = _validate_runtime_argv(argv, base_cwd)
    else:
        cmd, run_cwd = _resolve_script_cmd(target)

    lf = workload_log_file(workload_id)
    _rotate_log_if_needed(lf)

    merged_env = _load_workload_env(workload_id)
    if env_overrides:
        merged_env.update({str(k): str(v) for k, v in env_overrides.items()})
    env = _build_sanitized_env(merged_env)
    env["HOME"] = str(run_cwd)

    with _proc_lock:
        old = _RUNNING_PROCS.get(workload_id)
        if old and old.poll() is None:
            return old.pid

        log_fh = open(lf, "ab")
        try:
            log_fh.write(
                f"[{utc_now_iso()}] Avvio background ({run_cwd.name}): {' '.join(cmd)}\n".encode("utf-8")
            )
            log_fh.flush()
            popen_kwargs: dict[str, Any] = {
                "stdout": log_fh,
                "stderr": subprocess.STDOUT,
                "stdin": subprocess.DEVNULL,
                "env": env,
                "cwd": str(run_cwd),
            }
            if os.name == "posix":
                popen_kwargs["start_new_session"] = True
            else:
                popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP

            proc = subprocess.Popen(cmd, **popen_kwargs)
        finally:
            log_fh.close()

        _RUNNING_PROCS[workload_id] = proc

    try:
        ctime = psutil.Process(proc.pid).create_time()
    except Exception:
        ctime = None

    with db.connect() as conn:
        conn.execute(
            """UPDATE workloads
               SET status = 'running', desired_state = 'running', pid = ?, pid_create_time = ?, last_run = ?
               WHERE id = ?""",
            (proc.pid, ctime, utc_now_iso(), workload_id),
        )
    return proc.pid


def is_workload_alive(workload_id: str) -> tuple[bool, int | None]:
    with _proc_lock:
        proc = _RUNNING_PROCS.get(workload_id)
    if proc is None:
        return False, None
    rc = proc.poll()
    return rc is None, rc


def _terminate_proc_tree(proc: subprocess.Popen[bytes]) -> int | None:
    if proc.poll() is not None:
        return proc.returncode
    if os.name == "posix":
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except OSError:
            proc.terminate()
    else:
        proc.terminate()
    try:
        return proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except OSError:
                proc.kill()
        else:
            proc.kill()
        try:
            return proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            return None


def stop_background_script(workload_id: str) -> bool:
    with _proc_lock:
        proc = _RUNNING_PROCS.pop(workload_id, None)
        _NEXT_RESTART_AT.pop(workload_id, None)

    if proc is not None:
        rc = _terminate_proc_tree(proc)
        with db.connect() as conn:
            conn.execute(
                """UPDATE workloads
                   SET status = 'stopped', desired_state = 'stopped', pid = NULL, pid_create_time = NULL, last_exit_code = ?
                   WHERE id = ?""",
                (rc, workload_id),
            )
        return True

    # Fallback check DB pid verifying create_time to prevent PID reuse kill
    with db.connect() as conn:
        row = conn.execute(
            "SELECT pid, pid_create_time FROM workloads WHERE id = ?", (workload_id,)
        ).fetchone()
        pid = row["pid"] if row else None
        stored_ctime = row["pid_create_time"] if row else None

    stopped = False
    if pid:
        try:
            p = psutil.Process(int(pid))
            if stored_ctime is None or abs(p.create_time() - float(stored_ctime)) < 3.0:
                p.terminate()
                try:
                    p.wait(timeout=3)
                except psutil.TimeoutExpired:
                    p.kill()
                    p.wait(timeout=2)
                stopped = True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass

    with db.connect() as conn:
        conn.execute(
            "UPDATE workloads SET status = 'stopped', desired_state = 'stopped', pid = NULL, pid_create_time = NULL WHERE id = ?",
            (workload_id,),
        )
    return stopped


def _build_restart_args(wid: str, target: str) -> tuple[list[str] | None, Path | None]:
    """Reconstruct runtime argv from target metadata when stored as JSON or file path."""
    clean = (target or "").strip()
    if clean.startswith("{"):
        try:
            meta = json.loads(clean)
            if isinstance(meta, dict) and isinstance(meta.get("argv"), list) and meta.get("cwd"):
                return [str(x) for x in meta["argv"]], Path(str(meta["cwd"]))
        except ValueError:
            pass
    return None, None


def supervise_workloads() -> None:
    """Check background processes for crashes, rotate logs, and auto-restart with backoff."""
    now_mono = time.monotonic()
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, name, target, runtime, status, desired_state, auto_restart, pid, resource_limits_json FROM workloads WHERE runtime = 'script'"
        ).fetchall()

    for r in rows:
        wid = r["id"]
        _rotate_log_if_needed(workload_log_file(wid))
        with _proc_lock:
            proc = _RUNNING_PROCS.get(wid)

        if proc is None:
            # Handle pending exponential-backoff restart
            retry_at = _NEXT_RESTART_AT.get(wid)
            if retry_at and now_mono >= retry_at and r["desired_state"] == "running" and r["auto_restart"]:
                _NEXT_RESTART_AT.pop(wid, None)
                try:
                    limits = json.loads(r["resource_limits_json"] or "{}")
                    argv, cwd = _build_restart_args(wid, r["target"])
                    start_background_script(wid, r["target"], resource_limits=limits, argv=argv, cwd=cwd)
                except Exception as exc:
                    logger.warning("Backoff restart failed for %s: %s", wid, exc)
            continue

        code = proc.poll()
        if code is None:
            continue

        with _proc_lock:
            if _RUNNING_PROCS.get(wid) is not proc:
                # Replaced concurrently by deploy; do not clobber new process
                continue
            _RUNNING_PROCS.pop(wid, None)

        with db.connect() as conn:
            conn.execute(
                "UPDATE workloads SET pid = NULL, pid_create_time = NULL, last_exit_code = ?, status = ? WHERE id = ?",
                (code, "idle" if code == 0 else "error", wid),
            )

        if code != 0:
            alerts_service.create_alert(
                "warning",
                f"workload:{wid}",
                f"Script '{r['name']}' terminato con errore (exit {code})",
                "Verifica i log dello script.",
            )
            if r["auto_restart"] and r["desired_state"] == "running":
                dq = _CRASH_HISTORY[wid]
                while dq and (now_mono - dq[0]) > _CRASH_WINDOW_SECONDS:
                    dq.popleft()
                dq.append(now_mono)
                if len(dq) > _MAX_CRASHES_PER_WINDOW:
                    alerts_service.create_alert(
                        "critical",
                        f"workload:{wid}",
                        f"Crash-loop bloccato per '{r['name']}'",
                        f"Troppi crash ({len(dq)} in 5 minuti): auto-restart sospeso.",
                    )
                    with db.connect() as conn:
                        conn.execute(
                            "UPDATE workloads SET desired_state = 'stopped', status = 'error' WHERE id = ?",
                            (wid,),
                        )
                    continue

                delay = min(120.0, 5.0 * (2 ** (len(dq) - 1)))
                _NEXT_RESTART_AT[wid] = now_mono + delay


def _reconcile_boot_workloads() -> None:
    """Re-launch persistent script workloads configured as running/auto_restart after reboot/restart."""
    with db.connect() as conn:
        rows = conn.execute(
            """SELECT id, name, target, desired_state, auto_restart, resource_limits_json
               FROM workloads WHERE runtime = 'script'"""
        ).fetchall()
    for r in rows:
        wid = r["id"]
        if r["desired_state"] == "running" and r["auto_restart"]:
            try:
                limits = json.loads(r["resource_limits_json"] or "{}")
                argv, cwd = _build_restart_args(wid, r["target"])
                start_background_script(wid, r["target"], resource_limits=limits, argv=argv, cwd=cwd)
            except Exception as exc:
                logger.warning("Boot reconcile failed for %s: %s", wid, exc)
                with db.connect() as conn:
                    conn.execute(
                        "UPDATE workloads SET status = 'error', pid = NULL WHERE id = ?",
                        (wid,),
                    )
        else:
            with db.connect() as conn:
                conn.execute(
                    "UPDATE workloads SET pid = NULL, pid_create_time = NULL WHERE id = ? AND status = 'running'",
                    (wid,),
                )


def _daily_maintenance() -> None:
    try:
        db.prune_old_records()
        db.checkpoint_wal()
        backups_db.enforce_all_retentions()
    except Exception as exc:
        logger.warning("Daily maintenance error: %s", exc)


def sync_scheduler_jobs() -> None:
    with _scheduler_lock:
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
                argv, cwd = _build_restart_args(w["id"], w["target"])
                _scheduler.add_job(
                    start_background_script,
                    trigger=trigger,
                    id=f"wl-{w['id']}",
                    args=[w["id"], w["target"]],
                    kwargs={"resource_limits": limits, "argv": argv, "cwd": cwd},
                    replace_existing=True,
                )
            except Exception as exc:
                logger.warning("Invalid cron for workload %s: %s", w["id"], exc)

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
            except Exception as exc:
                logger.warning("Invalid cron for backup %s: %s", b["id"], exc)


def start_scheduler() -> None:
    global _scheduler
    with _scheduler_lock:
        if _scheduler is not None and _scheduler.running:
            return
        _reconcile_boot_workloads()
        _scheduler = AsyncIOScheduler()
        _scheduler.add_job(supervise_workloads, "interval", seconds=15, id="sys-supervisor", replace_existing=True)
        _scheduler.add_job(alerts_service.evaluate_system_alerts, "interval", seconds=60, id="sys-alerts", replace_existing=True)
        _scheduler.add_job(_daily_maintenance, "cron", hour=4, minute=30, id="sys-maintenance", replace_existing=True)
        sync_scheduler_jobs()
        _scheduler.start()


def shutdown_scheduler() -> None:
    global _scheduler
    with _scheduler_lock:
        if _scheduler is not None and _scheduler.running:
            _scheduler.shutdown(wait=False)
        _scheduler = None
    with _proc_lock:
        running_ids = list(_RUNNING_PROCS.keys())
    for wid in running_ids:
        # Preserve desired_state during graceful server shutdown so boot reconciles on start
        with db.connect() as conn:
            row = conn.execute("SELECT desired_state, auto_restart FROM workloads WHERE id = ?", (wid,)).fetchone()
            prev_desired = row["desired_state"] if row else "stopped"
        stop_background_script(wid)
        if prev_desired == "running":
            with db.connect() as conn:
                conn.execute("UPDATE workloads SET desired_state = 'running' WHERE id = ?", (wid,))
