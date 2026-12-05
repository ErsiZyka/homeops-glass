"""Telegram bots, Python scripts, and automation workload management (persistent + real logs)."""

from __future__ import annotations

import json
import uuid
from typing import Any

from app.db import db, utc_now_iso
from app.services import docker_service, orchestrator, processes_service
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
    orchestrator.sync_scheduler_jobs()
    return next(w for w in list_workloads() if w["id"] == wid)


def delete_workload(workload_id: str) -> bool:
    orchestrator.stop_background_script(workload_id)
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM workloads WHERE id = ?", (workload_id,))
        deleted = cur.rowcount > 0
    if deleted:
        orchestrator.sync_scheduler_jobs()
    return deleted


async def perform_action(workload_id: str, action: str) -> dict[str, Any]:
    if action not in {"start", "stop", "restart", "run"}:
        raise ValueError(f"Azione non supportata: {action}")

    target_item = next((w for w in list_workloads() if w["id"] == workload_id), None)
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
        await processes_service.control_systemd_service(target_item["target"], action)
        next_status = "stopped" if action == "stop" else "running"
        extra_logs.append(f"[{now}] systemd {action} eseguito su {target_item['target']}")
    elif target_item["runtime"] == "script":
        if action == "stop":
            orchestrator.stop_background_script(workload_id)
            next_status = "stopped"
            extra_logs.append(f"[{now}] Script '{target_item['name']}' fermato.")
        else:
            # Attempt real persistent background execution if the file exists, else demo preview if in demo mode
            try:
                if action == "restart":
                    orchestrator.stop_background_script(workload_id)
                pid = orchestrator.start_background_script(
                    workload_id,
                    target_item["target"],
                    resource_limits=target_item.get("resource_limits"),
                )
                return next(w for w in list_workloads() if w["id"] == workload_id)
            except FileNotFoundError:
                if not demo:
                    raise
                next_status = "running" if action in {"start", "restart"} else "idle"
                extra_logs.append(f"[{now}] Preview: esecuzione '{target_item['target']}' ({action})")
    else:
        if action == "stop":
            next_status = "stopped"
            extra_logs.append(f"[{now}] Servizio '{target_item['name']}' fermato.")
        else:
            next_status = "running"
            extra_logs.append(f"[{now}] Servizio '{target_item['name']}' -> {action}.")

    updated_logs = (target_item.get("logs", []) + extra_logs)[-80:]
    with db.connect() as conn:
        conn.execute(
            "UPDATE workloads SET status = ?, last_run = ?, logs_json = ? WHERE id = ?",
            (next_status, now, json.dumps(updated_logs), workload_id),
        )
    return next(w for w in list_workloads() if w["id"] == workload_id)


async def get_logs(workload_id: str) -> dict[str, Any]:
    item = next((w for w in list_workloads() if w["id"] == workload_id), None)
    if item is None:
        raise KeyError(f"Workload non trovato: {workload_id}")

    # Real logs per runtime
    if item["runtime"] == "docker":
        try:
            dlogs = docker_service.get_container_logs(item["target"], tail=120)
            return {"id": item["id"], "name": item["name"], "lines": dlogs["lines"]}
        except Exception:
            pass
    elif item["runtime"] == "systemd" and not is_demo_mode():
        try:
            slogs = await processes_service.get_systemd_logs(item["target"], lines=120)
            return {"id": item["id"], "name": item["name"], "lines": slogs["lines"]}
        except Exception:
            pass
    elif item["runtime"] == "script":
        file_lines = orchestrator.read_workload_log_tail(workload_id, tail=120)
        if file_lines:
            return {"id": item["id"], "name": item["name"], "lines": file_lines}

    return {"id": item["id"], "name": item["name"], "lines": item.get("logs", [])}
