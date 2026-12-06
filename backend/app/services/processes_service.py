"""Host OS process inspection, protected signaling, and hardened systemd service control."""

from __future__ import annotations

import asyncio
import fnmatch
import os
import platform
import re
import shlex
import threading
from typing import Any

import psutil

from app.config import get_settings
from app.services import ssh_service
from app.services.system_monitor import is_demo_mode

_UNIT_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9@_.-]{0,120}\.(service|timer)$")
_CRITICAL_NO_STOP_UNITS = frozenset(
    {"ssh.service", "sshd.service", "docker.service", "containerd.service", "networking.service", "systemd-networkd.service", "ufw.service"}
)

_mock_lock = threading.Lock()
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


def _check_unit_control_allowed(unit: str, action: str) -> None:
    if action == "stop" and unit.lower() in _CRITICAL_NO_STOP_UNITS:
        raise PermissionError(f"Arresto del servizio di sistema critico '{unit}' bloccato per evitare lockout")
    patterns = [p.strip() for p in get_settings().allowed_systemd_units.split(",") if p.strip()]
    if patterns and not any(fnmatch.fnmatch(unit, pat) for pat in patterns):
        raise PermissionError(f"Unità '{unit}' non inclusa nella policy ALLOWED_SYSTEMD_UNITS")


async def _run_local_cmd(argv: list[str], timeout: float = 10.0) -> tuple[int, str, str]:
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        return (
            proc.returncode or 0,
            out_b.decode("utf-8", errors="replace"),
            err_b.decode("utf-8", errors="replace"),
        )
    except FileNotFoundError:
        return 127, "", f"Comando {argv[0]} non disponibile nel container (configura profilo SSH host)"
    except asyncio.TimeoutError:
        return 124, "", f"Comando {argv[0]} scaduto dopo {timeout}s"


async def list_systemd_services() -> dict[str, Any]:
    if is_demo_mode():
        with _mock_lock:
            return {"mode": "demo", "available": True, "services": [dict(s) for s in _MOCK_SYSTEMD]}

    cmd_argv = ["systemctl", "list-units", "--type=service", "--no-pager", "--no-legend", "--plain"]
    if ssh_service.resolve_ssh_connection_kwargs(None) is not None:
        rc, out, err = await ssh_service.exec_ssh_command(" ".join(cmd_argv))
    elif platform.system().lower() == "linux":
        rc, out, err = await _run_local_cmd(cmd_argv, timeout=8.0)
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
    _check_unit_control_allowed(clean_unit, action)

    if is_demo_mode():
        with _mock_lock:
            for s in _MOCK_SYSTEMD:
                if s["unit"] == clean_unit:
                    s["active"] = "inactive" if action == "stop" else "active"
                    s["sub"] = "dead" if action == "stop" else "running"
                    return {"ok": True, "mode": "demo", "service": dict(s)}
        raise KeyError(f"Servizio non trovato: {clean_unit}")

    if ssh_service.resolve_ssh_connection_kwargs(None) is not None:
        cmd = f"sudo -n systemctl {action} -- {shlex.quote(clean_unit)}"
        rc, _, err = await ssh_service.exec_ssh_command(cmd)
    elif platform.system().lower() == "linux":
        rc, _, err = await _run_local_cmd(["systemctl", action, "--", clean_unit], timeout=15.0)
    else:
        raise RuntimeError("Systemd non disponibile")

    if rc != 0:
        raise RuntimeError(err.strip() or f"systemctl {action} exit {rc}")
    return {"ok": True, "mode": "live", "unit": clean_unit, "action": action}


async def get_systemd_logs(unit: str, lines: int = 80) -> dict[str, Any]:
    clean_unit = _validate_unit(unit)
    n_lines = max(1, min(500, int(lines)))
    if is_demo_mode():
        return {
            "unit": clean_unit,
            "mode": "demo",
            "lines": [
                f"[INFO] systemd started {clean_unit}",
                f"[OK] {clean_unit}: active (running) su MI9 Ubuntu",
            ],
        }

    if ssh_service.resolve_ssh_connection_kwargs(None) is not None:
        cmd = f"journalctl --unit={shlex.quote(clean_unit)} -n {n_lines} --no-pager"
        rc, out, err = await ssh_service.exec_ssh_command(cmd)
    elif platform.system().lower() == "linux":
        rc, out, err = await _run_local_cmd(
            ["journalctl", f"--unit={clean_unit}", "-n", str(n_lines), "--no-pager"],
            timeout=10.0,
        )
    else:
        raise RuntimeError("journalctl non disponibile")

    if rc != 0:
        raise RuntimeError(err.strip() or f"journalctl exit {rc}")
    return {"unit": clean_unit, "mode": "live", "lines": [l for l in out.splitlines() if l.strip()]}
