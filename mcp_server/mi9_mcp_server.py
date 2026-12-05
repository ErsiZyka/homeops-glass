"""Dedicated MI9 Control MCP Server (stdio & streamable-http) for AI coding agents."""

from __future__ import annotations

import argparse
import io
import json
import os
import tarfile
from pathlib import Path
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer

MI9_URL = os.environ.get("MI9_URL", "http://127.0.0.1:8088").rstrip("/")
MI9_API_KEY = os.environ.get("MI9_API_KEY", "")

EXCLUDED_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", "dist"}

mcp = MCPServer(
    name="mi9-control",
    instructions=(
        "Server MCP operativo per amministrare il Mini PC MI9 (Ryzen 5 7640HS, 16 GB RAM, "
        "256 GB SSD, Ubuntu Server). Usa i tool per ispezionare risorse/porte libere, analizzare "
        "progetti locali, caricare archivi, configurare .env, deployare in sicurezza con healthcheck, "
        "eseguire rollback e leggere log."
    ),
)


def _headers() -> dict[str, str]:
    if not MI9_API_KEY:
        raise RuntimeError("Variabile d'ambiente MI9_API_KEY non impostata")
    return {"X-MI9-Key": MI9_API_KEY}


def _api(method: str, path: str, **kwargs: Any) -> Any:
    url = f"{MI9_URL}{path}"
    headers = {**_headers(), **(kwargs.pop("headers", {}) or {})}
    with httpx.Client(timeout=kwargs.pop("timeout", 30.0)) as client:
        resp = client.request(method, url, headers=headers, **kwargs)
    if resp.status_code >= 400:
        raise RuntimeError(f"MI9 API {resp.status_code}: {resp.text[:300]}")
    return resp.json()


def build_project_tarball(local_dir: Path) -> bytes:
    """Pack a local project directory into tar.gz skipping heavy/unneeded folders."""
    root = local_dir.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Directory locale non trovata: {local_dir}")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for path in root.rglob("*"):
            rel = path.relative_to(root)
            if any(part in EXCLUDED_DIRS for part in rel.parts):
                continue
            tf.add(path, arcname=str(rel))
    return buf.getvalue()


def inspect_local_project(local_dir: Path) -> dict[str, Any]:
    root = local_dir.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Directory non trovata: {local_dir}")
    top_files = sorted([p.name for p in root.iterdir()])
    has_dockerfile = (root / "Dockerfile").exists()
    has_compose = (root / "docker-compose.yml").exists() or (root / "compose.yml").exists()
    has_req = (root / "requirements.txt").exists()
    has_pkg = (root / "package.json").exists()
    runtime = "docker" if (has_compose or has_dockerfile) else ("script" if has_req else "docker")
    return {
        "path": str(root),
        "suggested_slug": root.name.lower().replace(" ", "-"),
        "top_files": top_files[:40],
        "has_dockerfile": has_dockerfile,
        "has_compose": has_compose,
        "has_requirements": has_req,
        "has_package_json": has_pkg,
        "recommended_runtime": runtime,
    }


@mcp.tool()
def mi9_get_server_profile() -> dict[str, Any]:
    """Recupera specifiche hardware MI9, RAM/SSD liberi, porte occupate, container Docker, Coolify e modelli Ollama."""
    return _api("GET", "/api/agent/server-profile")


@mcp.tool()
def mi9_analyze_local_project(local_path: str) -> dict[str, Any]:
    """Analizza una cartella progetto locale prima del trasferimento (rileva Dockerfile, compose, dipendenze e runtime consigliato)."""
    return inspect_local_project(Path(local_path))


@mcp.tool()
def mi9_upload_project(slug: str, local_path: str, version: str = "") -> dict[str, Any]:
    """Impacchetta la cartella locale (escludendo node_modules/.venv/.git) e la carica sul server MI9."""
    raw = build_project_tarball(Path(local_path))
    data = {"version": version} if version else {}
    files = {"file": (f"{slug}.tar.gz", raw, "application/gzip")}
    return _api("POST", f"/api/agent/projects/{slug}/upload", data=data, files=files, timeout=120.0)


@mcp.tool()
def mi9_set_project_env(slug: str, env_json: str) -> dict[str, Any]:
    """Configura in modo cifrato le variabili d'ambiente (.env) per un progetto su MI9. Passa un oggetto JSON stringa."""
    env_dict = json.loads(env_json)
    if not isinstance(env_dict, dict):
        raise ValueError("env_json deve essere un oggetto JSON chiave-valore")
    return _api("PUT", f"/api/agent/projects/{slug}/env", json={"env": {str(k): str(v) for k, v in env_dict.items()}})


@mcp.tool()
def mi9_deploy_project(
    slug: str,
    name: str = "",
    project_type: str = "",
    runtime: str = "",
    version: str = "",
    url: str = "",
    health_url: str = "",
    ports: list[str] | None = None,
    mem_mb: int = 512,
    entrypoint: str = "",
    description: str = "",
) -> dict[str, Any]:
    """Avvia o aggiorna un progetto sul server MI9, verifica healthcheck e registra automaticamente nella dashboard."""
    payload = {
        "name": name,
        "type": project_type,
        "runtime": runtime,
        "version": version,
        "url": url,
        "health_url": health_url,
        "ports": ports or [],
        "resource_limits": {"mem_mb": mem_mb},
        "entrypoint": entrypoint,
        "description": description,
    }
    return _api("POST", f"/api/agent/projects/{slug}/deploy", json=payload, timeout=180.0)


@mcp.tool()
def mi9_rollback_project(slug: str, version: str = "") -> dict[str, Any]:
    """Esegue il rollback di un progetto alla versione precedente (o specificata)."""
    return _api("POST", f"/api/agent/projects/{slug}/rollback", json={"version": version}, timeout=120.0)


@mcp.tool()
def mi9_list_projects() -> dict[str, Any]:
    """Elenca tutti i progetti registrati su MI9 Control con versione, stato, URL e limiti risorse."""
    return _api("GET", "/api/projects")


@mcp.tool()
def mi9_get_project_status(slug: str) -> dict[str, Any]:
    """Restituisce stato e dettagli di un singolo progetto su MI9."""
    return _api("GET", f"/api/agent/projects/{slug}/status")


@mcp.tool()
def mi9_get_project_logs(slug: str) -> dict[str, Any]:
    """Legge gli ultimi log di esecuzione di un progetto su MI9."""
    return _api("GET", f"/api/agent/projects/{slug}/logs")


@mcp.tool()
def mi9_list_coolify() -> dict[str, Any]:
    """Elenca applicazioni, servizi e database gestiti da Coolify."""
    return _api("GET", "/api/coolify/overview")


@mcp.tool()
def mi9_coolify_action(uuid: str, action: str, kind: str = "application") -> dict[str, Any]:
    """Esegue start, stop, restart o deploy su una risorsa Coolify."""
    return _api("POST", f"/api/coolify/resources/{uuid}/{action}", params={"kind": kind})


@mcp.tool()
def mi9_list_docker() -> dict[str, Any]:
    """Elenca tutti i container Docker attivi e fermi sul Mini PC MI9."""
    return _api("GET", "/api/docker/containers")


@mcp.tool()
def mi9_list_alerts() -> dict[str, Any]:
    """Restituisce gli alert attivi (risorse, crash container, backup o deploy falliti)."""
    return _api("GET", "/api/alerts")


def main() -> None:
    parser = argparse.ArgumentParser(description="MI9 Control MCP Server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default="stdio",
        help="Trasporto MCP (default: stdio)",
    )
    args = parser.parse_args()
    mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
