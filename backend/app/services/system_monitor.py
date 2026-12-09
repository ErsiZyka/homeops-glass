"""Hardware telemetry monitor for MI9 Mini PC (Ubuntu Server live & dev demo)."""

from __future__ import annotations

import math
import platform
import random
import threading
import time
from pathlib import Path
from typing import Any

import psutil

from app.config import get_settings
from app.db import utc_now_iso
from app.store import store

_net_lock = threading.Lock()
_prev_net: tuple[float, int, int] | None = None
_demo_start = time.monotonic()

MI9_SPEC_ROWS = [
    {"component": "Modello", "spec": "MI9"},
    {"component": "Processore", "spec": "AMD Ryzen 5 7640HS"},
    {"component": "Architettura", "spec": "Zen 4 (4 nm)"},
    {"component": "Core / Thread", "spec": "6 core / 12 thread"},
    {"component": "Frequenza base", "spec": "4,3 GHz"},
    {"component": "Frequenza boost", "spec": "5,0 GHz"},
    {"component": "Cache L2", "spec": "6 MB"},
    {"component": "Cache L3", "spec": "16 MB"},
    {"component": "RAM", "spec": "16 GB"},
    {"component": "SSD", "spec": "256 GB"},
    {"component": "GPU integrata", "spec": "AMD Radeon 760M"},
    {"component": "Architettura GPU", "spec": "RDNA 3"},
    {"component": "Compute Unit", "spec": "8 CU"},
    {"component": "Frequenza GPU", "spec": "2,6 GHz"},
    {"component": "TDP processore", "spec": "35–54 W"},
    {"component": "Sistema operativo previsto", "spec": "Ubuntu Server"},
]


def is_demo_mode() -> bool:
    settings = get_settings()
    if settings.demo_mode == "true":
        return True
    if settings.demo_mode == "false":
        return False
    return platform.system().lower() != "linux"


def _read_int_file(path: Path) -> int | None:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def _read_linux_cpu_model() -> str:
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.exists():
        try:
            for line in cpuinfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.lower().startswith("model name"):
                    _, val = line.split(":", 1)
                    if val.strip():
                        return val.strip()
        except OSError:
            pass
    return platform.processor() or "x86_64 CPU"


def _read_amd_igpu_sysfs() -> dict[str, Any]:
    """Read AMD Radeon 760M sysfs metrics when running on Linux."""
    drm_root = Path("/sys/class/drm")
    if not drm_root.exists():
        return {"load_percent": 0.0, "vram_used_mb": 0, "vram_total_mb": 0, "temp_c": None}

    for card_dir in sorted(drm_root.glob("card*/device")):
        busy = _read_int_file(card_dir / "gpu_busy_percent")
        if busy is None:
            continue
        vram_used = _read_int_file(card_dir / "mem_info_vram_used") or 0
        vram_total = _read_int_file(card_dir / "mem_info_vram_total") or 0
        temp_c: float | None = None
        for hwmon_temp in card_dir.glob("hwmon/hwmon*/temp1_input"):
            raw = _read_int_file(hwmon_temp)
            if raw is not None:
                temp_c = round(raw / 1000.0, 1)
                break
        return {
            "load_percent": float(busy),
            "vram_used_mb": round(vram_used / (1024 * 1024)),
            "vram_total_mb": round(vram_total / (1024 * 1024)),
            "temp_c": temp_c,
        }
    return {"load_percent": 0.0, "vram_used_mb": 0, "vram_total_mb": 0, "temp_c": None}


def _read_linux_cpu_temp() -> float | None:
    try:
        temps = psutil.sensors_temperatures()
    except (AttributeError, NotImplementedError, OSError):
        return None
    if not temps:
        return None
    for preferred in ("k10temp", "zenpower", "coretemp", "acpitz"):
        entries = temps.get(preferred)
        if entries:
            return round(entries[0].current, 1)
    for entries in temps.values():
        if entries:
            return round(entries[0].current, 1)
    return None


def _compute_net_rates() -> tuple[float, float, float, float]:
    """Return (rx_kbps, tx_kbps, total_rx_gb, total_tx_gb)."""
    global _prev_net
    counters = psutil.net_io_counters()
    now = time.monotonic()
    with _net_lock:
        if _prev_net is None:
            _prev_net = (now, counters.bytes_recv, counters.bytes_sent)
            rx_kbps, tx_kbps = 0.0, 0.0
        else:
            prev_t, prev_rx, prev_tx = _prev_net
            dt = max(now - prev_t, 0.2)
            rx_kbps = round(max(0, counters.bytes_recv - prev_rx) / dt / 1024.0, 1)
            tx_kbps = round(max(0, counters.bytes_sent - prev_tx) / dt / 1024.0, 1)
            _prev_net = (now, counters.bytes_recv, counters.bytes_sent)
    return (
        rx_kbps,
        tx_kbps,
        round(counters.bytes_recv / (1024**3), 2),
        round(counters.bytes_sent / (1024**3), 2),
    )


def _demo_snapshot() -> dict[str, Any]:
    t = time.monotonic() - _demo_start
    wave = math.sin(t * 0.45)
    wave2 = math.cos(t * 0.28)
    cpu_base = 22.0 + 7.5 * wave + random.uniform(-1.4, 1.4)
    per_thread = [
        round(max(3.0, min(95.0, cpu_base + 11.0 * math.sin(t * 0.7 + idx * 0.9) + random.uniform(-2.0, 2.0))), 1)
        for idx in range(12)
    ]
    cpu_total = round(sum(per_thread) / len(per_thread), 1)
    cpu_freq_ghz = round(4.32 + 0.38 * max(0.0, wave) + random.uniform(-0.04, 0.05), 2)
    cpu_temp = round(48.5 + 4.8 * wave + random.uniform(-0.4, 0.5), 1)
    cpu_power_w = round(16.5 + (cpu_total / 100.0) * 28.0 + random.uniform(-0.6, 0.6), 1)

    ram_total_gb = 16.0
    ram_used_gb = round(7.42 + 0.32 * wave2 + random.uniform(-0.05, 0.05), 2)
    ram_percent = round((ram_used_gb / ram_total_gb) * 100.0, 1)

    ssd_total_gb = 256.0
    ssd_used_gb = 118.4
    ssd_percent = round((ssd_used_gb / ssd_total_gb) * 100.0, 1)

    gpu_load = round(max(4.0, 18.0 + 9.0 * wave2 + random.uniform(-1.5, 1.5)), 1)
    gpu_vram_total_mb = 2048
    gpu_vram_used_mb = round(680 + 90 * wave2)
    gpu_temp = round(44.0 + 3.2 * wave2, 1)

    net_rx = round(max(12.0, 145.0 + 68.0 * math.sin(t * 0.6) + random.uniform(-10.0, 10.0)), 1)
    net_tx = round(max(8.0, 62.0 + 28.0 * math.cos(t * 0.5) + random.uniform(-6.0, 6.0)), 1)
    uptime_seconds = 14 * 86400 + 7 * 3600 + int(t)

    return {
        "timestamp": utc_now_iso(),
        "mode": "demo",
        "server_name": get_settings().server_name,
        "os": "Ubuntu 24.04.1 LTS (Preview)",
        "kernel": "6.8.0-49-generic",
        "uptime_seconds": uptime_seconds,
        "cpu": {
            "model": "AMD Ryzen 5 7640HS",
            "arch": "Zen 4 (4 nm)",
            "cores": 6,
            "threads": 12,
            "usage_percent": cpu_total,
            "per_thread": per_thread,
            "freq_ghz": cpu_freq_ghz,
            "base_ghz": 4.3,
            "boost_ghz": 5.0,
            "temp_c": cpu_temp,
            "power_w": cpu_power_w,
            "tdp_range": "35–54 W",
            "load_avg": [round(cpu_total / 25.0, 2), round(cpu_total / 27.0, 2), round(cpu_total / 30.0, 2)],
        },
        "memory": {
            "used_gb": ram_used_gb,
            "total_gb": ram_total_gb,
            "available_gb": round(ram_total_gb - ram_used_gb, 2),
            "percent": ram_percent,
        },
        "storage": {
            "mount": "/",
            "used_gb": ssd_used_gb,
            "total_gb": ssd_total_gb,
            "free_gb": round(ssd_total_gb - ssd_used_gb, 2),
            "percent": ssd_percent,
            "warning": ssd_percent >= 75.0,
        },
        "igpu": {
            "model": "AMD Radeon 760M",
            "arch": "RDNA 3 · 8 CU",
            "max_ghz": 2.6,
            "load_percent": gpu_load,
            "vram_used_mb": gpu_vram_used_mb,
            "vram_total_mb": gpu_vram_total_mb,
            "temp_c": gpu_temp,
        },
        "network": {
            "rx_kbps": net_rx,
            "tx_kbps": net_tx,
            "total_rx_gb": 48.24,
            "total_tx_gb": 19.87,
        },
    }


def _live_snapshot() -> dict[str, Any]:
    per_thread = [round(v, 1) for v in psutil.cpu_percent(interval=None, percpu=True)]
    cpu_total = round(sum(per_thread) / len(per_thread), 1) if per_thread else round(psutil.cpu_percent(), 1)
    freq = psutil.cpu_freq()
    freq_ghz = round(freq.current / 1000.0, 2) if freq and freq.current else 0.0
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    rx_kbps, tx_kbps, total_rx_gb, total_tx_gb = _compute_net_rates()
    igpu = _read_amd_igpu_sysfs()
    cpu_temp = _read_linux_cpu_temp()
    uptime_seconds = max(0, int(time.time() - psutil.boot_time()))
    try:
        load_avg = [round(x, 2) for x in psutil.getloadavg()]
    except (AttributeError, OSError):
        load_avg = [0.0, 0.0, 0.0]

    ssd_percent = round(disk.percent, 1)
    return {
        "timestamp": utc_now_iso(),
        "mode": "live",
        "server_name": get_settings().server_name,
        "os": f"{platform.system()} {platform.release()}",
        "kernel": platform.version()[:48],
        "uptime_seconds": uptime_seconds,
        "cpu": {
            "model": _read_linux_cpu_model(),
            "arch": platform.machine() or "x86_64",
            "cores": psutil.cpu_count(logical=False) or 1,
            "threads": psutil.cpu_count(logical=True) or 1,
            "usage_percent": cpu_total,
            "per_thread": per_thread,
            "freq_ghz": freq_ghz,
            "base_ghz": 4.3,
            "boost_ghz": 5.0,
            "temp_c": cpu_temp,
            "power_w": None,
            "tdp_range": "35–54 W",
            "load_avg": load_avg,
        },
        "memory": {
            "used_gb": round(mem.used / (1024**3), 2),
            "total_gb": round(mem.total / (1024**3), 2),
            "available_gb": round(mem.available / (1024**3), 2),
            "percent": round(mem.percent, 1),
        },
        "storage": {
            "mount": "/",
            "used_gb": round(disk.used / (1024**3), 2),
            "total_gb": round(disk.total / (1024**3), 2),
            "free_gb": round(disk.free / (1024**3), 2),
            "percent": ssd_percent,
            "warning": ssd_percent >= 75.0,
        },
        "igpu": {
            "model": "GPU Integrata" if (igpu["vram_total_mb"] or igpu["load_percent"] or Path("/dev/dri/renderD128").exists()) else "GPU N/D",
            "arch": platform.machine() or "x86_64",
            "max_ghz": 0.0,
            "load_percent": igpu["load_percent"],
            "vram_used_mb": igpu["vram_used_mb"],
            "vram_total_mb": igpu["vram_total_mb"],
            "temp_c": igpu["temp_c"],
        },
        "network": {
            "rx_kbps": rx_kbps,
            "tx_kbps": tx_kbps,
            "total_rx_gb": total_rx_gb,
            "total_tx_gb": total_tx_gb,
        },
    }


_snap_lock = threading.Lock()
_cached_snapshot: dict[str, Any] | None = None
_cached_at: float = 0.0
_last_db_push: float = 0.0
_collector_stop = threading.Event()
_collector_thread: threading.Thread | None = None


def _collect_and_maybe_persist(force: bool = False, persist_interval_s: float = 20.0) -> dict[str, Any]:
    global _cached_snapshot, _cached_at, _last_db_push
    now = time.monotonic()
    with _snap_lock:
        if not force and _cached_snapshot is not None and (now - _cached_at) < 2.0:
            return dict(_cached_snapshot)
    snap = _demo_snapshot() if is_demo_mode() else _live_snapshot()
    should_push = False
    with _snap_lock:
        _cached_snapshot = snap
        _cached_at = now
        if force or (now - _last_db_push) >= persist_interval_s:
            _last_db_push = now
            should_push = True
    if should_push:
        history_point = {
            "time": snap["timestamp"][11:19],
            "cpu": snap["cpu"]["usage_percent"],
            "ram": snap["memory"]["percent"],
            "igpu": snap["igpu"]["load_percent"],
            "net_rx": snap["network"]["rx_kbps"],
            "net_tx": snap["network"]["tx_kbps"],
            "temp": snap["cpu"]["temp_c"] or 0.0,
        }
        try:
            store.push_telemetry(history_point)
        except Exception:
            pass
    return dict(snap)


def _collector_loop() -> None:
    while not _collector_stop.wait(2.5):
        try:
            _collect_and_maybe_persist(force=True, persist_interval_s=20.0)
        except Exception:
            pass


def start_telemetry_collector() -> None:
    global _collector_thread
    with _snap_lock:
        if _collector_thread is not None and _collector_thread.is_alive():
            return
        _collector_stop.clear()
        _collector_thread = threading.Thread(
            target=_collector_loop, name="mi9-telemetry", daemon=True
        )
        _collector_thread.start()


def stop_telemetry_collector() -> None:
    global _collector_thread, _cached_snapshot, _cached_at, _last_db_push
    _collector_stop.set()
    t = _collector_thread
    if t is not None and t.is_alive():
        t.join(timeout=2.0)
    with _snap_lock:
        _collector_thread = None
        _cached_snapshot = None
        _cached_at = 0.0
        _last_db_push = 0.0


def get_system_snapshot(force: bool = False) -> dict[str, Any]:
    return _collect_and_maybe_persist(force=force, persist_interval_s=20.0)


def get_telemetry_history() -> list[dict[str, Any]]:
    history = store.get_telemetry_history()
    if not history:
        _collect_and_maybe_persist(force=True, persist_interval_s=0.0)
        history = store.get_telemetry_history()
    return history


def get_hardware_specs() -> dict[str, Any]:
    if is_demo_mode():
        specs = MI9_SPEC_ROWS
    else:
        snap = get_system_snapshot()
        specs = [
            {"component": "Hostname", "spec": platform.node() or snap["server_name"]},
            {"component": "Nome Nodo", "spec": snap["server_name"]},
            {"component": "Sistema Operativo", "spec": snap["os"]},
            {"component": "Kernel", "spec": snap["kernel"]},
            {"component": "Processore", "spec": snap["cpu"]["model"]},
            {"component": "Core / Thread", "spec": f"{snap['cpu']['cores']} core / {snap['cpu']['threads']} thread"},
            {"component": "Frequenza CPU", "spec": f"{snap['cpu']['freq_ghz']} GHz" if snap["cpu"]["freq_ghz"] else "N/D"},
            {"component": "RAM Totale", "spec": f"{snap['memory']['total_gb']} GB"},
            {"component": "Storage (/)", "spec": f"{snap['storage']['used_gb']} / {snap['storage']['total_gb']} GB ({snap['storage']['free_gb']} GB liberi)"},
            {"component": "GPU", "spec": snap["igpu"]["model"]},
        ]
    return {
        "specs": specs,
        "intended_uses": [
            "Home server operativo 24/7",
            "Bot Telegram",
            "Hosting di siti web e API",
            "Docker e Coolify",
            "Automazioni e script Python",
            "Database e backup",
            "Esecuzione di piccoli modelli AI locali",
        ],
        "checklist": store.list_checklist(),
    }


def update_checklist_item(item_id: str, verified: bool, notes: str) -> dict[str, Any] | None:
    return store.update_checklist(item_id, verified, notes)
