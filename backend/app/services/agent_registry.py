"""Agent auto-registration and managed projects directory."""

from __future__ import annotations

import re
import uuid
from typing import Any

from app.config import get_settings
from app.store import store, utc_now_iso


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", value.strip().lower()).strip("-")
    return cleaned or f"proj-{uuid.uuid4().hex[:6]}"


def list_projects() -> list[dict[str, Any]]:
    return store.read().get("projects", [])


def register_project(payload: dict[str, Any]) -> dict[str, Any]:
    """Upsert a project deployed by an AI agent or Coolify and wire workload/quick-link."""
    name = payload["name"].strip()
    slug = _slugify(payload.get("slug") or name)
    proj_type = payload.get("type", "web")
    runtime = payload.get("runtime", "docker")
    url = (payload.get("url") or "").strip()
    path = (payload.get("path") or f"{get_settings().projects_dir}/{slug}").strip()
    container = (payload.get("docker_container") or "").strip()
    coolify_uuid = (payload.get("coolify_uuid") or "").strip()
    status = (payload.get("status") or "running").strip()
    description = (payload.get("description") or "").strip()
    deployed_by = (payload.get("deployed_by") or "agent").strip()
    schedule = (payload.get("schedule") or "Sempre attivo (24/7)").strip()
    now = utc_now_iso()

    def _mutate(data: dict[str, Any]) -> dict[str, Any]:
        projects = data.setdefault("projects", [])
        existing = next((p for p in projects if p["slug"] == slug), None)
        if existing is None:
            record = {
                "id": f"proj-{uuid.uuid4().hex[:8]}",
                "name": name,
                "slug": slug,
                "type": proj_type,
                "runtime": runtime,
                "path": path,
                "url": url,
                "coolify_uuid": coolify_uuid,
                "docker_container": container,
                "status": status,
                "deployed_by": deployed_by,
                "updated_at": now,
                "description": description,
            }
            projects.insert(0, record)
        else:
            existing.update(
                {
                    "name": name,
                    "type": proj_type,
                    "runtime": runtime,
                    "path": path,
                    "url": url or existing.get("url", ""),
                    "coolify_uuid": coolify_uuid or existing.get("coolify_uuid", ""),
                    "docker_container": container or existing.get("docker_container", ""),
                    "status": status,
                    "deployed_by": deployed_by,
                    "updated_at": now,
                    "description": description or existing.get("description", ""),
                }
            )
            record = existing

        # Auto-create Quick Link if public URL provided
        if url:
            links = data.setdefault("quick_links", [])
            if not any(l["url"] == url for l in links):
                category = "Coolify" if runtime == "coolify" else ("API" if proj_type == "api" else "Siti Web")
                links.append(
                    {
                        "id": f"link-{uuid.uuid4().hex[:8]}",
                        "name": name,
                        "url": url,
                        "category": category,
                        "description": description or f"Progetto {slug} registrato automaticamente",
                    }
                )

        # Auto-register Workload if bot/script/automation
        if proj_type in {"telegram_bot", "python_script", "automation"}:
            workloads = data.setdefault("workloads", [])
            wl_id = f"wl-{slug}"
            target = container or (payload.get("command") or path)
            wl_runtime = "docker" if runtime in {"docker", "coolify"} else ("systemd" if runtime == "systemd" else "script")
            existing_wl = next((w for w in workloads if w["id"] == wl_id or w["target"] == target), None)
            if existing_wl is None:
                workloads.append(
                    {
                        "id": wl_id,
                        "name": name,
                        "category": proj_type,
                        "runtime": wl_runtime,
                        "target": target,
                        "schedule": schedule,
                        "description": description or f"Registrato da {deployed_by}",
                        "status": "idle" if wl_runtime == "script" else status,
                        "last_run": now,
                        "auto_restart": wl_runtime != "script",
                        "logs": [f"[{now}] Registrato automaticamente via MI9 Agent API ({path})"],
                    }
                )
            else:
                existing_wl["status"] = status
                existing_wl["last_run"] = now
                existing_wl["logs"] = (existing_wl.get("logs", []) + [f"[{now}] Aggiornato deploy da {deployed_by}"])[-80:]

        return record

    return store.update(_mutate)


def delete_project(project_id: str) -> bool:
    def _mutate(data: dict[str, Any]) -> bool:
        projects = data.get("projects", [])
        before = len(projects)
        data["projects"] = [p for p in projects if p["id"] != project_id]
        return len(data["projects"]) < before

    return store.update(_mutate)


def get_agent_kit_info(base_url: str) -> dict[str, Any]:
    settings = get_settings()
    clean_base = base_url.rstrip("/")
    manifest_example = {
        "name": "Mio Nuovo Servizio",
        "slug": "mio-servizio",
        "type": "web",
        "runtime": "docker",
        "path": f"{settings.projects_dir}/mio-servizio",
        "url": "https://mio-servizio.mi9.local",
        "docker_container": "mio-servizio",
        "description": "Descrizione breve del servizio ospitato su MI9",
    }
    agent_prompt = (
        f"Trasferisci questo progetto sul mio server Ubuntu MI9 in {settings.projects_dir}/<slug>. "
        f"Usa AGENT_DEPLOY_GUIDE.md: crea o aggiorna mi9.project.json, avvia il servizio tramite Coolify / Docker Compose / systemd, "
        f"e poi registralo sulla dashboard MI9 Control con POST {clean_base}/api/agent/register "
        f"usando l'header X-MI9-Key configurato nel .env del server."
    )
    return {
        "projects_dir": settings.projects_dir,
        "register_endpoint": f"{clean_base}/api/agent/register",
        "header_name": "X-MI9-Key",
        "key_is_default": settings.agent_api_key == "changeme-agent-key",
        "manifest_example": manifest_example,
        "agent_prompt": agent_prompt,
    }
