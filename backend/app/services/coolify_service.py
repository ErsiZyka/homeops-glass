"""Complete Coolify REST API v1 integration (apps, services, databases, logs, deployments, envs)."""

from __future__ import annotations

import re
import threading
import uuid as uuid_mod
from typing import Any

import httpx

from app.config import get_settings
from app.db import utc_now_iso
from app.security import redact_secrets
from app.services.system_monitor import is_demo_mode

_COOLIFY_UUID_RE = re.compile(r"^[a-zA-Z0-9_-]{3,64}$")


def _validate_uuid(uuid: str) -> str:
    clean = (uuid or "").strip()
    if not _COOLIFY_UUID_RE.match(clean):
        raise ValueError(f"UUID risorsa Coolify non valido: {uuid}")
    return clean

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
        "envs": [{"key": "PORT", "value": "3000"}, {"key": "NODE_ENV", "value": "production"}],
        "logs": [
            "[INFO] Starting Coolify build for portfolio-web",
            "[OK] Container healthy on :3000",
        ],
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
        "envs": [{"key": "WORKERS", "value": "2"}],
        "logs": ["[INFO] Uvicorn listening on :8080", "[OK] Healthcheck 200 OK"],
    },
    {
        "uuid": "db-postgres-main",
        "name": "postgres-main",
        "kind": "database",
        "fqdn": "",
        "git_repository": "postgres:16-alpine",
        "git_branch": "16-alpine",
        "status": "running:healthy",
        "build_pack": "postgresql",
        "last_deploy_at": "2026-12-01T09:00:00Z",
        "envs": [],
        "logs": ["LOG database system is ready to accept connections"],
    },
    {
        "uuid": "db-redis-cache",
        "name": "redis-cache",
        "kind": "database",
        "fqdn": "",
        "git_repository": "redis:7-alpine",
        "git_branch": "7-alpine",
        "status": "running:healthy",
        "build_pack": "redis",
        "last_deploy_at": "2026-12-01T09:00:00Z",
        "envs": [],
        "logs": ["* Ready to accept connections tcp"],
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
        "envs": [],
        "logs": ["[WARN] Service stopped manually"],
    },
]


def _normalize(raw: dict[str, Any], kind: str) -> dict[str, Any]:
    return {
        "uuid": raw.get("uuid", ""),
        "name": raw.get("name", "unnamed"),
        "kind": kind,
        "fqdn": raw.get("fqdn") or "",
        "git_repository": raw.get("git_repository") or raw.get("image") or kind,
        "git_branch": raw.get("git_branch") or ("managed" if kind != "application" else "main"),
        "status": raw.get("status") or "unknown",
        "build_pack": raw.get("build_pack") or raw.get("type") or kind,
        "last_deploy_at": raw.get("updated_at") or raw.get("created_at") or "",
    }


def _segment_for(kind: str) -> str:
    if kind == "service":
        return "services"
    if kind == "database":
        return "databases"
    return "applications"


def _is_live_coolify() -> bool:
    s = get_settings()
    return (not is_demo_mode()) and bool(s.coolify_api_token.strip())


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {get_settings().coolify_api_token.strip()}",
        "Accept": "application/json",
    }


async def get_coolify_overview() -> dict[str, Any]:
    settings = get_settings()
    base_url = settings.coolify_url.rstrip("/")
    token = settings.coolify_api_token.strip()

    if _is_live_coolify():
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                apps_r = await client.get(f"{base_url}/api/v1/applications", headers=_headers())
                svcs_r = await client.get(f"{base_url}/api/v1/services", headers=_headers())
                dbs_r = await client.get(f"{base_url}/api/v1/databases", headers=_headers())
                if apps_r.status_code != 200:
                    return {
                        "mode": "live",
                        "connected": False,
                        "endpoint": base_url,
                        "token_configured": True,
                        "error": f"Coolify API HTTP {apps_r.status_code}",
                        "resources": [],
                    }
                apps = [_normalize(a, "application") for a in (apps_r.json() or [])]
                svcs = [_normalize(s, "service") for s in (svcs_r.json() or [])] if svcs_r.status_code == 200 else []
                dbs = [_normalize(d, "database") for d in (dbs_r.json() or [])] if dbs_r.status_code == 200 else []
                return {
                    "mode": "live",
                    "connected": True,
                    "endpoint": base_url,
                    "token_configured": True,
                    "resources": apps + svcs + dbs,
                }
        except httpx.HTTPError as exc:
            return {
                "mode": "live",
                "connected": False,
                "endpoint": base_url,
                "token_configured": True,
                "error": f"Errore connessione Coolify: {redact_secrets(str(exc))}",
                "resources": [],
            }

    if not is_demo_mode():
        return {
            "mode": "live",
            "connected": False,
            "endpoint": base_url,
            "token_configured": False,
            "error": "COOLIFY_API_TOKEN non configurato in .env",
            "resources": [],
        }

    with _mock_lock:
        items = [{k: v for k, v in r.items() if k not in {"envs", "logs"}} for r in _MOCK_COOLIFY_RESOURCES]
    return {
        "mode": "demo",
        "connected": False,
        "endpoint": base_url,
        "token_configured": bool(token),
        "resources": items,
    }


async def resource_action(uuid: str, action: str, kind: str = "application") -> dict[str, Any]:
    clean_uuid = _validate_uuid(uuid)
    if action not in {"start", "stop", "restart", "deploy"}:
        raise ValueError(f"Azione Coolify non valida: {action}")

    settings = get_settings()
    base_url = settings.coolify_url.rstrip("/")

    if _is_live_coolify():
        seg = _segment_for(kind)
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                if action == "deploy":
                    resp = await client.get(
                        f"{base_url}/api/v1/deploy",
                        params={"uuid": clean_uuid, "force": "true"},
                        headers=_headers(),
                    )
                else:
                    resp = await client.post(
                        f"{base_url}/api/v1/{seg}/{clean_uuid}/{action}",
                        headers=_headers(),
                    )
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Errore di rete verso Coolify: {redact_secrets(str(exc))}") from exc
        if resp.status_code in {200, 201, 202}:
            return {"ok": True, "mode": "live", "uuid": clean_uuid, "action": action}
        raise RuntimeError(f"Coolify API HTTP {resp.status_code}")

    if not is_demo_mode():
        raise RuntimeError("COOLIFY_API_TOKEN non configurato in modalità live")

    with _mock_lock:
        for res in _MOCK_COOLIFY_RESOURCES:
            if res["uuid"] == clean_uuid:
                now = utc_now_iso()
                if action == "stop":
                    res["status"] = "exited:stopped"
                    res["logs"].append(f"[{now}] Risorsa fermata da MI9 Control")
                elif action in {"start", "restart"}:
                    res["status"] = "running:healthy"
                    res["logs"].append(f"[{now}] Risorsa {action} completata")
                elif action == "deploy":
                    res["status"] = "running:healthy"
                    res["last_deploy_at"] = now
                    res["logs"].append(f"[{now}] Deploy forzato completato (healthy)")
                return {
                    "ok": True,
                    "mode": "demo",
                    "resource": {k: v for k, v in res.items() if k not in {"envs", "logs"}},
                }
    raise KeyError(f"Risorsa Coolify non trovata: {clean_uuid}")


async def get_resource_logs(uuid: str, kind: str = "application", lines: int = 120) -> dict[str, Any]:
    clean_uuid = _validate_uuid(uuid)
    settings = get_settings()
    base_url = settings.coolify_url.rstrip("/")

    if _is_live_coolify():
        seg = _segment_for(kind)
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(
                    f"{base_url}/api/v1/{seg}/{clean_uuid}/logs",
                    params={"lines": lines},
                    headers=_headers(),
                )
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Errore lettura log Coolify: {redact_secrets(str(exc))}") from exc
        if resp.status_code != 200:
            raise RuntimeError(f"Coolify logs HTTP {resp.status_code}")
        raw = resp.json()
        if isinstance(raw, dict):
            text = raw.get("logs", "")
            log_lines = [redact_secrets(l) for l in str(text).splitlines() if l.strip()]
        elif isinstance(raw, list):
            log_lines = [redact_secrets(str(l)) for l in raw]
        else:
            log_lines = [redact_secrets(str(raw))]
        return {"uuid": clean_uuid, "mode": "live", "lines": log_lines[-lines:]}

    if not is_demo_mode():
        raise RuntimeError("COOLIFY_API_TOKEN non configurato")

    with _mock_lock:
        for res in _MOCK_COOLIFY_RESOURCES:
            if res["uuid"] == clean_uuid:
                return {"uuid": clean_uuid, "name": res["name"], "mode": "demo", "lines": res["logs"][-lines:]}
    raise KeyError(f"Risorsa Coolify non trovata: {clean_uuid}")


async def list_deployments() -> list[dict[str, Any]]:
    settings = get_settings()
    base_url = settings.coolify_url.rstrip("/")
    if _is_live_coolify():
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{base_url}/api/v1/deployments", headers=_headers())
                if resp.status_code == 200 and isinstance(resp.json(), list):
                    return resp.json()[:20]
        except httpx.HTTPError:
            return []
        return []
    if not is_demo_mode():
        return []
    with _mock_lock:
        return [
            {
                "deployment_uuid": f"dep-{r['uuid']}",
                "application_name": r["name"],
                "status": "finished" if "running" in r["status"] else "failed",
                "created_at": r["last_deploy_at"],
            }
            for r in _MOCK_COOLIFY_RESOURCES
            if r["kind"] == "application"
        ]


async def get_resource_envs(uuid: str, mask_values: bool = False) -> list[dict[str, str]]:
    clean_uuid = _validate_uuid(uuid)
    settings = get_settings()
    base_url = settings.coolify_url.rstrip("/")
    if _is_live_coolify():
        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
                resp = await client.get(f"{base_url}/api/v1/applications/{clean_uuid}/envs", headers=_headers())
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Errore rete Coolify envs: {redact_secrets(str(exc))}") from exc
        if resp.status_code != 200:
            raise RuntimeError(f"Coolify envs HTTP {resp.status_code}")
        return [
            {
                "key": str(e.get("key", "")),
                "value": "••••••••" if mask_values else str(e.get("value", "")),
            }
            for e in (resp.json() or [])
        ]
    if not is_demo_mode():
        raise RuntimeError("COOLIFY_API_TOKEN non configurato")
    with _mock_lock:
        for r in _MOCK_COOLIFY_RESOURCES:
            if r["uuid"] == clean_uuid:
                return [
                    {"key": e["key"], "value": "••••••••" if mask_values else e["value"]}
                    for e in r.get("envs", [])
                ]
    raise KeyError(f"Risorsa Coolify non trovata: {clean_uuid}")


async def set_resource_env(uuid: str, key: str, value: str) -> dict[str, Any]:
    clean_uuid = _validate_uuid(uuid)
    settings = get_settings()
    base_url = settings.coolify_url.rstrip("/")
    if _is_live_coolify():
        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
                resp = await client.post(
                    f"{base_url}/api/v1/applications/{clean_uuid}/envs",
                    headers=_headers(),
                    json={"key": key, "value": value, "is_preview": False},
                )
                if resp.status_code == 409:
                    resp = await client.patch(
                        f"{base_url}/api/v1/applications/{clean_uuid}/envs",
                        headers=_headers(),
                        json={"key": key, "value": value, "is_preview": False},
                    )
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Errore rete aggiornamento env Coolify: {redact_secrets(str(exc))}") from exc
        if resp.status_code not in {200, 201}:
            raise RuntimeError(f"Coolify env update HTTP {resp.status_code}")
        return {"ok": True, "mode": "live"}
    if not is_demo_mode():
        raise RuntimeError("COOLIFY_API_TOKEN non configurato")
    with _mock_lock:
        for r in _MOCK_COOLIFY_RESOURCES:
            if r["uuid"] == clean_uuid:
                envs = r.setdefault("envs", [])
                for item in envs:
                    if item["key"] == key:
                        item["value"] = value
                        return {"ok": True, "mode": "demo"}
                envs.append({"key": key, "value": value})
                return {"ok": True, "mode": "demo"}
    raise KeyError(f"Risorsa Coolify non trovata: {clean_uuid}")


async def create_application(payload: dict[str, Any]) -> dict[str, Any]:
    settings = get_settings()
    base_url = settings.coolify_url.rstrip("/")
    if _is_live_coolify():
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    f"{base_url}/api/v1/applications/public",
                    headers=_headers(),
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Errore rete creazione app Coolify: {redact_secrets(str(exc))}") from exc
        if resp.status_code not in {200, 201}:
            raise RuntimeError(f"Coolify create app HTTP {resp.status_code}")
        return resp.json()
    if not is_demo_mode():
        raise RuntimeError("COOLIFY_API_TOKEN non configurato")
    new_uuid = f"app-{uuid_mod.uuid4().hex[:8]}"
    record = {
        "uuid": new_uuid,
        "name": payload.get("name", "new-app"),
        "kind": "application",
        "fqdn": payload.get("domains") or "",
        "git_repository": payload.get("git_repository") or "",
        "git_branch": payload.get("git_branch") or "main",
        "status": "running:healthy",
        "build_pack": payload.get("build_pack") or "dockerfile",
        "last_deploy_at": utc_now_iso(),
        "envs": [],
        "logs": [f"[{utc_now_iso()}] Applicazione creata in Coolify"],
    }
    with _mock_lock:
        _MOCK_COOLIFY_RESOURCES.append(record)
    return {"uuid": new_uuid, "name": record["name"]}
