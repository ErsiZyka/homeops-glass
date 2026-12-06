"""Docker container management using real Docker Engine SDK with protected container enforcement."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import threading
from typing import Any

import docker
from docker.errors import DockerException, ImageNotFound, NotFound

from app.db import utc_now_iso
from app.security import PROTECTED_CONTAINERS, redact_secrets
from app.services.system_monitor import is_demo_mode

_mock_lock = threading.RLock()
_MOCK_CONTAINERS: list[dict[str, Any]] = [
    {
        "id": "c01a77f901a1",
        "name": "coolify",
        "image": "ghcr.io/coollabsio/coolify:latest",
        "status": "running",
        "state_text": "Up 14 days (healthy)",
        "ports": ["8000->8080/tcp"],
        "cpu_percent": 1.8,
        "mem_mb": 412.0,
        "coolify_managed": True,
        "logs": [
            "INFO Coolify control plane online on :8080",
            "INFO Scheduler heartbeat OK (0 failed jobs)",
            "INFO Docker socket connection healthy",
        ],
    },
    {
        "id": "c01a77f902b2",
        "name": "coolify-proxy",
        "image": "traefik:v3.1",
        "status": "running",
        "state_text": "Up 14 days (healthy)",
        "ports": ["80->80/tcp", "443->443/tcp"],
        "cpu_percent": 0.9,
        "mem_mb": 96.4,
        "coolify_managed": True,
        "logs": ["INF Traefik v3.1 ready"],
    },
    {
        "id": "pg16998a31c3",
        "name": "postgres-main",
        "image": "postgres:16-alpine",
        "status": "running",
        "state_text": "Up 14 days (healthy)",
        "ports": ["5432->5432/tcp"],
        "cpu_percent": 1.4,
        "mem_mb": 348.2,
        "coolify_managed": True,
        "logs": ["LOG database system is ready to accept connections"],
    },
    {
        "id": "rd72110b42d4",
        "name": "redis-cache",
        "image": "redis:7-alpine",
        "status": "running",
        "state_text": "Up 14 days",
        "ports": ["6379->6379/tcp"],
        "cpu_percent": 0.3,
        "mem_mb": 44.8,
        "coolify_managed": True,
        "logs": ["* Ready to accept connections tcp"],
    },
    {
        "id": "ol94001c53e5",
        "name": "ollama",
        "image": "ollama/ollama:rocm",
        "status": "running",
        "state_text": "Up 6 days",
        "ports": ["11434->11434/tcp"],
        "cpu_percent": 3.2,
        "mem_mb": 2680.0,
        "coolify_managed": False,
        "logs": ["time=2026-12-05T10:12:04Z level=INFO msg=\"Listening on [::]:11434\""],
    },
    {
        "id": "tg11022d64f6",
        "name": "tg-bot-server",
        "image": "mi9/tg-bot-server:1.2",
        "status": "running",
        "state_text": "Up 9 days",
        "ports": [],
        "cpu_percent": 0.4,
        "mem_mb": 68.5,
        "coolify_managed": False,
        "logs": ["[INFO] Polling Telegram updates...", "[OK] Heartbeat attivo"],
    },
    {
        "id": "tg33044e7507",
        "name": "tg-bot-ai",
        "image": "mi9/tg-bot-ai:1.0",
        "status": "running",
        "state_text": "Up 3 days",
        "ports": [],
        "cpu_percent": 0.5,
        "mem_mb": 84.0,
        "coolify_managed": False,
        "logs": ["[INFO] Collegato a Ollama http://host.docker.internal:11434"],
    },
    {
        "id": "wb55066f8618",
        "name": "web-portfolio-api",
        "image": "mi9/portfolio-api:2.4",
        "status": "exited",
        "state_text": "Exited (0) 4 hours ago",
        "ports": ["3000->3000/tcp"],
        "cpu_percent": 0.0,
        "mem_mb": 0.0,
        "coolify_managed": True,
        "logs": ["INFO Uvicorn running on http://0.0.0.0:3000"],
    },
]


def _get_docker_client() -> docker.DockerClient | None:
    if is_demo_mode():
        return None
    try:
        client = docker.from_env(timeout=2)
        client.ping()
        return client
    except Exception:
        return None


def _format_ports(ports_dict: dict[str, Any] | None) -> list[str]:
    if not ports_dict:
        return []
    formatted: list[str] = []
    for container_port, bindings in ports_dict.items():
        if bindings:
            for b in bindings:
                host_port = b.get("HostPort", "")
                if host_port:
                    formatted.append(f"{host_port}->{container_port}")
        else:
            formatted.append(container_port)
    return formatted


def _read_container_stats(container: Any) -> tuple[float | None, float | None]:
    if container.status != "running":
        return 0.0, 0.0
    try:
        stats = container.stats(stream=False)
        cpu_stats = stats.get("cpu_stats", {})
        precpu_stats = stats.get("precpu_stats", {})
        cpu_delta = (cpu_stats.get("cpu_usage", {}).get("total_usage", 0)) - (
            precpu_stats.get("cpu_usage", {}).get("total_usage", 0)
        )
        system_delta = (cpu_stats.get("system_cpu_usage", 0)) - (
            precpu_stats.get("system_cpu_usage", 0)
        )
        online_cpus = cpu_stats.get("online_cpus") or len(
            cpu_stats.get("cpu_usage", {}).get("percpu_usage") or [1]
        )
        cpu_pct = (
            round((cpu_delta / system_delta) * online_cpus * 100.0, 2)
            if system_delta > 0 and cpu_delta >= 0
            else 0.0
        )
        mem_stats = stats.get("memory_stats", {})
        mem_cache = (mem_stats.get("stats") or {}).get("cache", 0) or (mem_stats.get("stats") or {}).get("inactive_file", 0)
        mem_usage = max(0, int(mem_stats.get("usage", 0)) - int(mem_cache))
        mem_mb = round(mem_usage / (1024 * 1024), 1)
        return cpu_pct, mem_mb
    except Exception:
        return None, None


def _safe_image_tag(container: Any, attrs: dict[str, Any]) -> str:
    try:
        tags = container.image.tags
        if tags:
            return str(tags[0])
    except (ImageNotFound, DockerException, Exception):
        pass
    return str(attrs.get("Config", {}).get("Image") or "unknown")


def list_containers(include_stats: bool = True) -> dict[str, Any]:
    client = _get_docker_client()
    if client is None:
        if not is_demo_mode():
            return {"mode": "error", "error": "Docker daemon non raggiungibile", "containers": []}
        with _mock_lock:
            items = [{k: v for k, v in c.items() if k != "logs"} for c in _MOCK_CONTAINERS]
            return {"mode": "demo", "error": None, "containers": items}

    try:
        raw_list = client.containers.list(all=True)
        stats_map: dict[str, tuple[float | None, float | None]] = {}
        if include_stats and raw_list:
            with ThreadPoolExecutor(max_workers=4) as pool:
                futures = {c.short_id: pool.submit(_read_container_stats, c) for c in raw_list}
                for cid, fut in futures.items():
                    try:
                        stats_map[cid] = fut.result(timeout=2.5)
                    except Exception:
                        stats_map[cid] = (None, None)

        containers = []
        for c in raw_list:
            attrs = c.attrs or {}
            state = attrs.get("State", {})
            labels = c.labels or {}
            ports = _format_ports(attrs.get("NetworkSettings", {}).get("Ports"))
            coolify_managed = any(k.startswith("coolify") for k in labels)
            mi9_managed = labels.get("mi9.managed") == "true"
            cpu_pct, mem_mb = stats_map.get(c.short_id, (None, None))
            containers.append(
                {
                    "id": c.short_id,
                    "name": c.name,
                    "image": _safe_image_tag(c, attrs),
                    "status": c.status,
                    "state_text": state.get("Status", c.status),
                    "ports": ports,
                    "cpu_percent": cpu_pct,
                    "mem_mb": mem_mb,
                    "coolify_managed": coolify_managed,
                    "mi9_managed": mi9_managed,
                    "protected": c.name in PROTECTED_CONTAINERS,
                }
            )
        containers.sort(key=lambda x: (x["status"] != "running", x["name"]))
        return {"mode": "live", "error": None, "containers": containers}
    except DockerException as exc:
        return {"mode": "error", "error": str(exc), "containers": []}
    finally:
        client.close()


def is_protected_container(container_id: str) -> bool:
    """Resolve container id or name and return True if it matches PROTECTED_CONTAINERS."""
    if container_id in PROTECTED_CONTAINERS:
        return True
    client = _get_docker_client()
    if client is None:
        with _mock_lock:
            return any(
                (c["id"] == container_id or c["name"] == container_id)
                and c["name"] in PROTECTED_CONTAINERS
                for c in _MOCK_CONTAINERS
            )
    try:
        container = client.containers.get(container_id)
        return container.name in PROTECTED_CONTAINERS
    except Exception:
        return False
    finally:
        client.close()


def container_action(container_id: str, action: str, is_agent: bool = False) -> dict[str, Any]:
    if action not in {"start", "stop", "restart"}:
        raise ValueError(f"Azione non valida: {action}")
    if is_agent and container_id in PROTECTED_CONTAINERS:
        raise PermissionError(f"Container protetto non accessibile agli agenti: {container_id}")

    client = _get_docker_client()
    if client is None:
        if not is_demo_mode():
            raise RuntimeError("Docker daemon non raggiungibile")
        with _mock_lock:
            for c in _MOCK_CONTAINERS:
                if c["id"] == container_id or c["name"] == container_id:
                    if is_agent and (c["name"] in PROTECTED_CONTAINERS):
                        raise PermissionError(f"Container protetto non controllabile dagli agenti: {c['name']}")
                    ts = utc_now_iso()
                    if action == "start":
                        c["status"] = "running"
                        c["state_text"] = "Up just now"
                        c["cpu_percent"] = 0.8
                        c["mem_mb"] = 128.0
                        c["logs"].append(f"[{ts}] Container avviato manualmente da dashboard")
                    elif action == "stop":
                        c["status"] = "exited"
                        c["state_text"] = "Exited (0) just now"
                        c["cpu_percent"] = 0.0
                        c["mem_mb"] = 0.0
                        c["logs"].append(f"[{ts}] Container fermato manualmente da dashboard")
                    elif action == "restart":
                        c["status"] = "running"
                        c["state_text"] = "Up just now (restarted)"
                        c["cpu_percent"] = 1.1
                        c["mem_mb"] = max(c["mem_mb"], 96.0)
                        c["logs"].append(f"[{ts}] Container riavviato manualmente da dashboard")
                    c["logs"] = c["logs"][-200:]
                    return {"ok": True, "mode": "demo", "container": {k: v for k, v in c.items() if k != "logs"}}
            raise KeyError(f"Container non trovato: {container_id}")

    try:
        container = client.containers.get(container_id)
        if is_agent:
            labels = container.labels or {}
            if container.name in PROTECTED_CONTAINERS or labels.get("mi9.managed") != "true":
                raise PermissionError(
                    f"Agente non autorizzato su container '{container.name}' (richiede label mi9.managed=true)"
                )
        if action == "start":
            container.start()
        elif action == "stop":
            container.stop(timeout=8)
        elif action == "restart":
            container.restart(timeout=8)
        container.reload()
        return {
            "ok": True,
            "mode": "live",
            "container": {
                "id": container.short_id,
                "name": container.name,
                "status": container.status,
            },
        }
    except NotFound as exc:
        raise KeyError(f"Container non trovato: {container_id}") from exc
    finally:
        client.close()


def get_container_logs(container_id: str, tail: int = 120, is_agent: bool = False) -> dict[str, Any]:
    if is_agent and container_id in PROTECTED_CONTAINERS:
        raise PermissionError(f"Log container protetto non accessibili agli agenti: {container_id}")
    client = _get_docker_client()
    if client is None:
        if not is_demo_mode():
            raise RuntimeError("Docker daemon non raggiungibile")
        with _mock_lock:
            for c in _MOCK_CONTAINERS:
                if c["id"] == container_id or c["name"] == container_id:
                    if is_agent and c["name"] in PROTECTED_CONTAINERS:
                        raise PermissionError(f"Log container protetto non accessibili agli agenti: {c['name']}")
                    return {
                        "id": c["id"],
                        "name": c["name"],
                        "mode": "demo",
                        "lines": [redact_secrets(l) for l in c["logs"][-tail:]],
                    }
            raise KeyError(f"Container non trovato: {container_id}")

    try:
        container = client.containers.get(container_id)
        if is_agent:
            labels = container.labels or {}
            if container.name in PROTECTED_CONTAINERS or labels.get("mi9.managed") != "true":
                raise PermissionError(f"Log container '{container.name}' non accessibili a token agente")
        raw = container.logs(tail=tail, timestamps=False).decode("utf-8", errors="replace")
        lines = [redact_secrets(line) for line in raw.splitlines() if line.strip()]
        return {
            "id": container.short_id,
            "name": container.name,
            "mode": "live",
            "lines": lines,
        }
    except NotFound as exc:
        raise KeyError(f"Container non trovato: {container_id}") from exc
    finally:
        client.close()
