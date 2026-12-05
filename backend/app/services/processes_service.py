"""Host OS process inspection, protected signaling, and systemd service control."""

from __future__ import annotations

import os
import platform
import re
import shlex
import signal
import subprocess
from typing import Any

import psutil

from app.services import ssh_service
from app.services.system_monitor import is_demo_mode

_UNIT_RE = re.compile(r"^[a-zA-Z0-9@_.-]+\.(service|timer)$")

_MOCK_SYSTEMD = [
    {"unit": "docker.service", "active": "active", "sub": "running", "description": "Docker Application Container Engine"},
    {"unit": "ollama.service", "active": "active", "sub": "running", "description": "Ollama Local AI Service"},
    {"unit": "mi9-site-monitor.service", "active": "active", "sub": "running", "description": "MI9 HTTP/SSL Site Monitor"},
    {"unit": "ssh.service", "active": "active", "sub": "running", "description": "OpenBSD Secure Shell server"},
]


def list_processes(limit: int = 80, search: str = "") -> list[dict[str, Any]]:
    q = search.strip().lower()
    procs: list[dict[str, Any]] = []
    for p in psutil.process_iter(["pid", "name", "username", "status", "cpu_percent", "memory_info", "cmdline"]):
        try:
            info = p.info
            name = info.get("name") or ""
            cmdline = " ".join(info.get("cmdline") or []) or name
            if q and q not in name.lower() and q not in cmdline.lower():
                continue
            mem_info = info.get("memory_info")
            mem_mb = round(mem_info.rss / (1024 * 1024), 1) if mem_info else 0.0
            procs.append(
                {
                    "pid": info["pid"],
                    "name": name,
                    "user": info.get("username") or "-",
                    "status": info.get("status") or "-",
                    "cpu_percent": round(float(info.get("cpu_percent") or 0.0), 1),
                    "mem_mb": mem_mb,
                    "command": cmdline[:140],
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    procs.sort(key=lambda x: (x["mem_mb"], x["cpu_percent"]), reverse=True)
    return procs[:limit]


def signal_process(pid: int, sig_name: str = "SIGTERM") -> dict[str, Any]:
    if pid <= 1 or pid == os.getpid():
        raise PermissionError(f"PID {pid} protetto: impossibile terminare")
    if sig_name not in {"SIGTERM", "SIGKILL"}:
        raise ValueError(f"Segnale non consentito: {sig_name}")
    proc = psutil.Process(pid)
    if sig_name == "SIGKILL":
        proc.kill()
    else:
        proc.terminate()
    return {"ok": True, "pid": pid, "signal": sig_name}


def _validate_unit(unit: str) -> str:
    clean = unit.strip()
    if not _UNIT_RE.match(clean):
        raise ValueError(f"Nome unità systemd non valido: {unit}")
    return clean


async def list_systemd_services() -> dict[str, Any]:
    if is_demo_mode():
        return {"mode": "demo", "available": True, "services": [dict(s) for s in _MOCK_SYSTEMD]}

    cmd = "systemctl list-units --type=service --no-pager --no-legend --plain"
    if ssh_service.resolve_ssh_connection_kwargs(None) is not None:
        rc, out, err = await ssh_service.exec_ssh_command(cmd)
    elif platform.system().lower() == "linux":
        proc = subprocess.run(shlex.split(cmd), capture_output=True, text=True, timeout=8, check=False)
        rc, out, err = proc.returncode, proc.stdout, proc.stderr
    else:
        return {"mode": "live", "available": False, "error": "Systemd non disponibile senza host SSH Linux", "services": []}

    if rc != 0:
        return {"mode": "live", "available": False, "error": err.strip() or f"systemctl exit {rc}", "services": []}

    services = []
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) >= 4:
            services.append(
                {
                    "unit": parts[0],
                    "active": parts[2],
                    "sub": parts[3],
                    "description": parts[4] if len(parts) > 4 else "",
                }
            )
    return {"mode": "live", "available": True, "services": services[:80]}


async def control_systemd_service(unit: str, action: str) -> dict[str, Any]:
    clean_unit = _validate_unit(unit)
    if action not in {"start", "stop", "restart"}:
        raise ValueError(f"Azione systemd non valida: {action}")

    if is_demo_mode():
        for s in _MOCK_SYSTEMD:
            if s["unit"] == clean_unit:
                s["active"] = "inactive" if action == "stop" else "active"
                s["sub"] = "dead" if action == "stop" else "running"
                return {"ok": True, "mode": "demo", "service": dict(s)}
        raise KeyError(f"Servizio non trovato: {clean_unit}")

    cmd = f"sudo -n systemctl {action} {shlex.quote(clean_unit)}"
    if ssh_service.resolve_ssh_connection_kwargs(None) is not None:
        rc, _, err = await ssh_service.exec_ssh_command(cmd)
    elif platform.system().lower() == "linux":
        proc = subprocess.run(["systemctl", action, clean_unit], capture_output=True, text=True, timeout=15, check=False)
        rc, err = proc.returncode, proc.stderr
    else:
        raise RuntimeError("Systemd non disponibile")

    if rc != 0:
        raise RuntimeError(err.strip() or f"systemctl {action} exit {rc}")
    return {"ok": True, "mode": "live", "unit": clean_unit, "action": action}


async def get_systemd_logs(unit: str, lines: int = 80) -> dict[str, Any]:
    clean_unit = _validate_unit(unit)
    if is_demo_mode():
        return {
            "unit": clean_unit,
            "mode": "demo",
            "lines": [
                f"[INFO] systemd started {clean_unit}",
                f"[OK] {clean_unit}: active (running) su MI9 Ubuntu",
            ],
        }

    cmd = f"journalctl -u {shlex.quote(clean_unit)} -n {int(lines)} --no-pager"
    if ssh_service.resolve_ssh_connection_kwargs(None) is not None:
        rc, out, err = await ssh_service.exec_ssh_command(cmd)
    elif platform.system().lower() == "linux":
        proc = subprocess.run(shlex.split(cmd), capture_output=True, text=True, timeout=10, check=False)
        rc, out, err = proc.returncode, proc.stdout, proc.stderr
    else:
        raise RuntimeError("journalctl non disponibile")

    if rc != 0:
        raise RuntimeError(err.strip() or f"journalctl exit {rc}")
    return {"unit": clean_unit, "mode": "live", "lines": [l for l in out.splitlines() if l.strip()]}
