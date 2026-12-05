"""Telegram bots, Python scripts, and automation workload management."""

from __future__ import annotations

import platform
import shlex
import subprocess
import uuid
from pathlib import Path
from typing import Any

from app.config import PROJECT_ROOT
from app.services import docker_service
from app.services.system_monitor import is_demo_mode
from app.store import store, utc_now_iso


def list_workloads() -> list[dict[str, Any]]:
    return store.read()["workloads"]


def create_workload(payload: dict[str, Any]) -> dict[str, Any]:
    new_item = {
        "id": f"wl-{uuid.uuid4().hex[:8]}",
        "name": payload["name"].strip(),
        "category": payload["category"],
        "runtime": payload["runtime"],
        "target": payload["target"].strip(),
        "schedule": (payload.get("schedule") or "Manuale").strip(),
        "description": (payload.get("description") or "").strip(),
        "status": "idle",
        "last_run": None,
        "auto_restart": bool(payload.get("auto_restart", False)),
        "logs": [f"[{utc_now_iso()}] Servizio registrato nella dashboard"],
    }

    def _mutate(data: dict[str, Any]) -> dict[str, Any]:
        data["workloads"].append(new_item)
        return new_item

    return store.update(_mutate)


def delete_workload(workload_id: str) -> bool:
    def _mutate(data: dict[str, Any]) -> bool:
        before = len(data["workloads"])
        data["workloads"] = [w for w in data["workloads"] if w["id"] != workload_id]
        return len(data["workloads"]) < before

    return store.update(_mutate)


def _run_live_script(target: str) -> tuple[bool, list[str]]:
    parts = shlex.split(target)
    if not parts:
        return False, ["[ERR] Comando script vuoto"]
    script_path = Path(parts[0])
    if not script_path.is_absolute():
        script_path = PROJECT_ROOT / script_path
    if not script_path.exists():
        return False, [f"[ERR] Script non trovato: {script_path}"]
    cmd = ["python3" if platform.system().lower() == "linux" else "python", str(script_path), *parts[1:]]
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
        # Stateful preview / simulated execution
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

    def _mutate(data: dict[str, Any]) -> dict[str, Any]:
        for item in data["workloads"]:
            if item["id"] == workload_id:
                item["status"] = next_status
                item["last_run"] = now
                item["logs"] = (item.get("logs", []) + extra_logs)[-80:]
                return item
        raise KeyError(workload_id)

    return store.update(_mutate)


def get_logs(workload_id: str) -> dict[str, Any]:
    workloads = list_workloads()
    item = next((w for w in workloads if w["id"] == workload_id), None)
    if item is None:
        raise KeyError(f"Workload non trovato: {workload_id}")
    return {"id": item["id"], "name": item["name"], "lines": item.get("logs", [])}
