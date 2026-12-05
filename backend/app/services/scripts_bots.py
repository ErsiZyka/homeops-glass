"""Telegram bots, Python scripts, and automation workload management (SQLite-backed)."""

from __future__ import annotations

import json
import platform
import shlex
import subprocess
import uuid
from pathlib import Path
from typing import Any

from app.config import PROJECT_ROOT
from app.db import db, utc_now_iso
from app.services import docker_service
from app.services.system_monitor import is_demo_mode
from app.store import store


def list_workloads() -> list[dict[str, Any]]:
    return store.list_workloads()


def create_workload(payload: dict[str, Any]) -> dict[str, Any]:
    wid = f"wl-{uuid.uuid4().hex[:8]}"
    now = utc_now_iso()
    logs = [f"[{now}] Servizio registrato nella dashboard"]
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO workloads (id, name, category, runtime, target, schedule, schedule_cron, description, status, last_run, auto_restart, pid, last_exit_code, env_encrypted, resource_limits_json, logs_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'idle', NULL, ?, NULL, NULL, '', ?, ?)""",
            (
                wid,
                payload["name"].strip(),
                payload["category"],
                payload["runtime"],
                payload["target"].strip(),
                (payload.get("schedule") or "Manuale").strip(),
                (payload.get("schedule_cron") or "").strip(),
                (payload.get("description") or "").strip(),
                1 if payload.get("auto_restart", False) else 0,
                json.dumps(payload.get("resource_limits") or {}),
                json.dumps(logs),
            ),
        )
    return next(w for w in list_workloads() if w["id"] == wid)


def delete_workload(workload_id: str) -> bool:
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM workloads WHERE id = ?", (workload_id,))
        return cur.rowcount > 0


def _run_live_script(target: str) -> tuple[bool, list[str]]:
    parts = shlex.split(target)
    if not parts:
        return False, ["[ERR] Comando script vuoto"]
    script_path = Path(parts[0])
    if not script_path.is_absolute():
        script_path = PROJECT_ROOT / script_path
    resolved = script_path.resolve()
    allowed = [PROJECT_ROOT.resolve(), * [r.resolve() for r in __import__("app.config", fromlist=["get_settings"]).get_settings().resolved_file_roots]]
    if not any(resolved.is_relative_to(root) for root in allowed):
        return False, [f"[ERR] Percorso script non autorizzato: {script_path}"]
    if not resolved.exists():
        return False, [f"[ERR] Script non trovato: {resolved}"]
    cmd = ["python3" if platform.system().lower() == "linux" else "python", str(resolved), *parts[1:]]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    lines = [line for line in (proc.stdout + "\n" + proc.stderr).splitlines() if line.strip()]
    if not lines:
        lines = [f"[OK] Script terminato con exit code {proc.returncode}"]
    return proc.returncode == 0, lines[-40:]


def perform_action(workload_id: str, action: str) -> dict[str, Any]:
    if action not in {"start", "stop", "restart", "run"}:
        raise ValueError(f"Azione non supportata: {action}")

    workloads = list_workloads()
    target_item = next((w for w in workloads if w["id"] == workload_id), None)
    if target_item is None:
        raise KeyError(f"Workload non trovato: {workload_id}")

    now = utc_now_iso()
    demo = is_demo_mode()
    extra_logs: list[str] = []
    next_status = target_item["status"]

    if not demo and target_item["runtime"] == "docker" and action in {"start", "stop", "restart"}:
        docker_service.container_action(target_item["target"], action)
        next_status = "stopped" if action == "stop" else "running"
        extra_logs.append(f"[{now}] Docker action '{action}' eseguita su {target_item['target']}")
    elif not demo and target_item["runtime"] == "systemd" and action in {"start", "stop", "restart"}:
        proc = subprocess.run(
            ["systemctl", action, target_item["target"]],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode != 0:
            extra_logs.append(f"[{now}] systemctl {action} errore: {proc.stderr.strip() or proc.returncode}")
            next_status = "error"
        else:
            next_status = "stopped" if action == "stop" else "running"
            extra_logs.append(f"[{now}] systemd {action} eseguito su {target_item['target']}")
    elif not demo and target_item["runtime"] == "script" and action in {"run", "start", "restart"}:
        ok, out_lines = _run_live_script(target_item["target"])
        extra_logs.extend([f"[{now}] {line}" for line in out_lines])
        next_status = "idle" if ok else "error"
    else:
        if action == "stop":
            next_status = "stopped"
            extra_logs.append(f"[{now}] Servizio '{target_item['name']}' fermato.")
        elif action == "start":
            next_status = "running"
            extra_logs.append(f"[{now}] Servizio '{target_item['name']}' avviato e operativo.")
        elif action == "restart":
            next_status = "running"
            extra_logs.append(f"[{now}] Servizio '{target_item['name']}' riavviato con successo.")
        elif action == "run":
            next_status = "idle" if target_item["runtime"] == "script" else "running"
            extra_logs.append(f"[{now}] Esecuzione manuale '{target_item['target']}' completata (exit 0).")

    updated_logs = (target_item.get("logs", []) + extra_logs)[-80:]
    with db.connect() as conn:
        conn.execute(
            "UPDATE workloads SET status = ?, last_run = ?, logs_json = ? WHERE id = ?",
            (next_status, now, json.dumps(updated_logs), workload_id),
        )
    return next(w for w in list_workloads() if w["id"] == workload_id)


def get_logs(workload_id: str) -> dict[str, Any]:
    item = next((w for w in list_workloads() if w["id"] == workload_id), None)
    if item is None:
        raise KeyError(f"Workload non trovato: {workload_id}")
    return {"id": item["id"], "name": item["name"], "lines": item.get("logs", [])}
