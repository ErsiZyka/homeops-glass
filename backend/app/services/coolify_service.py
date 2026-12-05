"""Coolify REST API v1 integration (explicit errors on live failure, demo only when unconfigured/demo)."""

from __future__ import annotations

import threading
from typing import Any

import httpx

from app.config import get_settings
from app.db import utc_now_iso

_mock_lock = threading.RLock()
_MOCK_COOLIFY_RESOURCES: list[dict[str, Any]] = [
    {
        "uuid": "app-portfolio-web",
        "name": "portfolio-web",
        "kind": "application",
        "fqdn": "https://mi9.local",
        "git_repository": "github.com/user/portfolio-web",
        "git_branch": "main",
        "status": "running:healthy",
        "build_pack": "dockerfile",
        "last_deploy_at": "2026-12-05T18:10:00Z",
    },
    {
        "uuid": "app-api-gateway",
        "name": "api-gateway",
        "kind": "application",
        "fqdn": "https://api.mi9.local",
        "git_repository": "github.com/user/mi9-api",
        "git_branch": "main",
        "status": "running:healthy",
        "build_pack": "nixpacks",
        "last_deploy_at": "2026-12-05T14:42:00Z",
    },
    {
        "uuid": "svc-postgres-main",
        "name": "postgres-main",
        "kind": "service",
        "fqdn": "",
        "git_repository": "postgres:16-alpine",
        "git_branch": "16-alpine",
        "status": "running:healthy",
        "build_pack": "docker-image",
        "last_deploy_at": "2026-12-01T09:00:00Z",
    },
    {
        "uuid": "svc-redis-cache",
        "name": "redis-cache",
        "kind": "service",
        "fqdn": "",
        "git_repository": "redis:7-alpine",
        "git_branch": "7-alpine",
        "status": "running:healthy",
        "build_pack": "docker-image",
        "last_deploy_at": "2026-12-01T09:00:00Z",
    },
    {
        "uuid": "svc-n8n-flow",
        "name": "n8n-automations",
        "kind": "service",
        "fqdn": "https://flow.mi9.local",
        "git_repository": "n8nio/n8n:latest",
        "git_branch": "latest",
        "status": "exited:unhealthy",
        "build_pack": "docker-compose",
        "last_deploy_at": "2026-11-29T22:15:00Z",
    },
]


def _normalize_app(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "uuid": raw.get("uuid", ""),
        "name": raw.get("name", "unnamed"),
        "kind": "application",
        "fqdn": raw.get("fqdn") or "",
        "git_repository": raw.get("git_repository") or "",
        "git_branch": raw.get("git_branch") or "main",
        "status": raw.get("status") or "unknown",
        "build_pack": raw.get("build_pack") or "dockerfile",
        "last_deploy_at": raw.get("updated_at") or raw.get("created_at") or "",
    }


def _normalize_service(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "uuid": raw.get("uuid", ""),
        "name": raw.get("name", "unnamed"),
        "kind": "service",
        "fqdn": raw.get("fqdn") or "",
        "git_repository": "docker-compose" if raw.get("docker_compose_raw") else "service",
        "git_branch": "managed",
        "status": raw.get("status") or "unknown",
        "build_pack": "docker-compose",
        "last_deploy_at": raw.get("updated_at") or raw.get("created_at") or "",
    }


async def get_coolify_overview() -> dict[str, Any]:
    settings = get_settings()
    base_url = settings.coolify_url.rstrip("/")
    token = settings.coolify_api_token.strip()

    if settings.demo_mode != "true" and token:
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                apps_resp = await client.get(f"{base_url}/api/v1/applications", headers=headers)
                svcs_resp = await client.get(f"{base_url}/api/v1/services", headers=headers)
                if apps_resp.status_code != 200:
                    return {
                        "mode": "live",
                        "connected": False,
                        "endpoint": base_url,
                        "token_configured": True,
                        "error": f"Coolify API HTTP {apps_resp.status_code}",
                        "resources": [],
                    }
                apps = [_normalize_app(a) for a in (apps_resp.json() or [])]
                svcs = (
                    [_normalize_service(s) for s in (svcs_resp.json() or [])]
                    if svcs_resp.status_code == 200
                    else []
                )
                return {
                    "mode": "live",
                    "connected": True,
                    "endpoint": base_url,
                    "token_configured": True,
                    "resources": apps + svcs,
                }
        except httpx.HTTPError as exc:
            return {
                "mode": "live",
                "connected": False,
                "endpoint": base_url,
                "token_configured": True,
                "error": f"Errore connessione Coolify: {exc}",
                "resources": [],
            }

    if settings.demo_mode == "false":
        return {
            "mode": "live",
            "connected": False,
            "endpoint": base_url,
            "token_configured": False,
            "error": "COOLIFY_API_TOKEN non configurato in .env",
            "resources": [],
        }

    with _mock_lock:
        items = [dict(r) for r in _MOCK_COOLIFY_RESOURCES]
    return {
        "mode": "demo",
        "connected": False,
        "endpoint": base_url,
        "token_configured": bool(token),
        "resources": items,
    }


async def resource_action(uuid: str, action: str, kind: str = "application") -> dict[str, Any]:
    if action not in {"start", "stop", "restart", "deploy"}:
        raise ValueError(f"Azione Coolify non valida: {action}")

    settings = get_settings()
    base_url = settings.coolify_url.rstrip("/")
    token = settings.coolify_api_token.strip()

    if settings.demo_mode != "true" and token:
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        segment = "services" if kind == "service" else "applications"
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                if action == "deploy":
                    resp = await client.get(
                        f"{base_url}/api/v1/deploy",
                        params={"uuid": uuid, "force": "true"},
                        headers=headers,
                    )
                else:
                    resp = await client.post(
                        f"{base_url}/api/v1/{segment}/{uuid}/{action}",
                        headers=headers,
                    )
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Errore di rete verso Coolify: {exc}") from exc

        if resp.status_code in {200, 201, 202}:
            return {"ok": True, "mode": "live", "uuid": uuid, "action": action}
        raise RuntimeError(f"Coolify API HTTP {resp.status_code}: {resp.text[:200]}")

    if settings.demo_mode == "false":
        raise RuntimeError("COOLIFY_API_TOKEN non configurato in modalità live")

    with _mock_lock:
        for res in _MOCK_COOLIFY_RESOURCES:
            if res["uuid"] == uuid:
                now = utc_now_iso()
                if action == "stop":
                    res["status"] = "exited:stopped"
                elif action in {"start", "restart"}:
                    res["status"] = "running:healthy"
                elif action == "deploy":
                    res["status"] = "running:healthy"
                    res["last_deploy_at"] = now
                return {"ok": True, "mode": "demo", "resource": dict(res)}
    raise KeyError(f"Risorsa Coolify non trovata: {uuid}")
