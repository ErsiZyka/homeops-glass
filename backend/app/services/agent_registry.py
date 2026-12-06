"""Agent auto-registration and managed projects registry backed by SQLite."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from app.config import get_settings
from app.db import db, utc_now_iso
from app.security import validate_http_url
from app.store import _row_to_project, store

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")


def validate_slug(value: str) -> str:
    clean = value.strip().lower()
    if not _SLUG_RE.match(clean):
        raise ValueError(
            f"Slug progetto non valido ('{value}'): usa 1-63 caratteri [a-z0-9_-] iniziando con lettera/cifra"
        )
    return clean


def list_projects() -> list[dict[str, Any]]:
    return store.list_projects()


def register_project(payload: dict[str, Any]) -> dict[str, Any]:
    """Upsert a project deployed by an AI agent or Coolify and wire workload/quick-link atomically."""
    name = payload["name"].strip()
    raw_slug = (payload.get("slug") or "").strip()
    if raw_slug:
        slug = validate_slug(raw_slug)
    else:
        derived = re.sub(r"[^a-zA-Z0-9_-]+", "-", name.lower()).strip("-") or f"proj-{uuid.uuid4().hex[:6]}"
        slug = validate_slug(derived[:63])

    proj_type = payload.get("type", "web")
    runtime = payload.get("runtime", "docker")
    url = validate_http_url(payload.get("url") or "", allow_empty=True)
    path = (payload.get("path") or f"{get_settings().projects_dir}/{slug}").strip()
    container = (payload.get("docker_container") or "").strip()
    coolify_uuid = (payload.get("coolify_uuid") or "").strip()
    status = (payload.get("status") or "running").strip()
    description = (payload.get("description") or "").strip()
    deployed_by = (payload.get("deployed_by") or "agent").strip()
    schedule = (payload.get("schedule") or "Sempre attivo (24/7)").strip()
    version = (payload.get("version") or "v1").strip()
    ports = payload.get("ports") or []
    health_url = (payload.get("health_url") or "").strip()
    resource_limits = payload.get("resource_limits") or {}
    env_encrypted = (payload.get("env_encrypted") or "").strip()
    now = utc_now_iso()

    with db.connect() as conn:
        row = conn.execute("SELECT * FROM projects WHERE slug = ?", (slug,)).fetchone()
        existing = _row_to_project(row) if row else None

        if existing is None:
            pid = f"proj-{uuid.uuid4().hex[:8]}"
            history = [{"version": version, "timestamp": now, "deployed_by": deployed_by}]
            conn.execute(
                """INSERT INTO projects (id, name, slug, type, runtime, path, url, coolify_uuid, docker_container, status, deployed_by, version, previous_version, release_history_json, env_encrypted, ports_json, health_url, resource_limits_json, last_health_at, created_at, updated_at, description)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    pid,
                    name,
                    slug,
                    proj_type,
                    runtime,
                    path,
                    url,
                    coolify_uuid,
                    container,
                    status,
                    deployed_by,
                    version,
                    json.dumps(history),
                    env_encrypted,
                    json.dumps(ports),
                    health_url,
                    json.dumps(resource_limits),
                    now,
                    now,
                    now,
                    description,
                ),
            )
        else:
            prev_ver = existing["version"] if existing["version"] != version else existing["previous_version"]
            history = list(existing.get("release_history", []))
            history.insert(0, {"version": version, "timestamp": now, "deployed_by": deployed_by})
            preserved_env = env_encrypted or (row["env_encrypted"] if row else "")
            conn.execute(
                """UPDATE projects SET
                     name=?, type=?, runtime=?, path=?, url=?, coolify_uuid=?, docker_container=?,
                     status=?, deployed_by=?, version=?, previous_version=?, release_history_json=?,
                     env_encrypted=?, ports_json=?, health_url=?, resource_limits_json=?, last_health_at=?, updated_at=?, description=?
                   WHERE slug=?""",
                (
                    name,
                    proj_type,
                    runtime,
                    path,
                    url or existing["url"],
                    coolify_uuid or existing["coolify_uuid"],
                    container or existing["docker_container"],
                    status,
                    deployed_by,
                    version,
                    prev_ver,
                    json.dumps(history[:15]),
                    preserved_env,
                    json.dumps(ports or existing["ports"]),
                    health_url or existing["health_url"],
                    json.dumps(resource_limits or existing["resource_limits"]),
                    now,
                    now,
                    description or existing["description"],
                    slug,
                ),
            )

        if url:
            has_link = conn.execute("SELECT 1 FROM quick_links WHERE url = ?", (url,)).fetchone()
            if not has_link:
                category = "Coolify" if runtime == "coolify" else ("API" if proj_type == "api" else "Siti Web")
                conn.execute(
                    "INSERT INTO quick_links (id, name, url, category, description) VALUES (?, ?, ?, ?, ?)",
                    (f"link-{uuid.uuid4().hex[:8]}", name, url, category, description or f"Progetto {slug}"),
                )

        # Register workload for ALL script-runtime apps (bots, FastAPI, Node, React) plus bot/automation containers
        should_wire_workload = (
            runtime == "script"
            or proj_type in {"telegram_bot", "python_script", "automation", "api", "node", "web"}
        )
        if should_wire_workload:
            wl_id = f"wl-{slug}"
            target = container or (payload.get("command") or path)
            wl_runtime = (
                "docker"
                if runtime in {"docker", "coolify"}
                else ("systemd" if runtime == "systemd" else "script")
            )
            existing_wl = conn.execute(
                "SELECT id, logs_json FROM workloads WHERE id = ?",
                (wl_id,),
            ).fetchone()
            if existing_wl is None:
                conn.execute(
                    """INSERT INTO workloads (id, name, category, runtime, target, schedule, schedule_cron, description, status, desired_state, last_run, auto_restart, pid, last_exit_code, env_encrypted, resource_limits_json, logs_json)
                       VALUES (?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, NULL, NULL, ?, ?, ?)""",
                    (
                        wl_id,
                        name,
                        proj_type,
                        wl_runtime,
                        target,
                        schedule,
                        description or f"Registrato da {deployed_by}",
                        "idle" if wl_runtime == "script" else status,
                        "running" if wl_runtime == "script" else "stopped",
                        now,
                        1,
                        env_encrypted,
                        json.dumps(resource_limits),
                        json.dumps([f"[{now}] Registrato automaticamente via MI9 Agent API ({path})"]),
                    ),
                )
            else:
                logs = json.loads(existing_wl["logs_json"] or "[]")
                logs = (logs + [f"[{now}] Aggiornato deploy da {deployed_by} ({version})"])[-80:]
                conn.execute(
                    """UPDATE workloads
                       SET name = ?, category = ?, runtime = ?, target = ?, status = ?, last_run = ?, resource_limits_json = ?, logs_json = ?
                       WHERE id = ?""",
                    (
                        name,
                        proj_type,
                        wl_runtime,
                        target,
                        status,
                        now,
                        json.dumps(resource_limits or {}),
                        json.dumps(logs),
                        existing_wl["id"],
                    ),
                )

    return store.get_project_by_slug(slug) or {}


def delete_project(project_id: str) -> bool:
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        return cur.rowcount > 0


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
        "docker_container": "mi9-mio-servizio",
        "description": "Descrizione breve del servizio ospitato su MI9",
    }
    agent_prompt = (
        f"Trasferisci questo progetto sul mio server Ubuntu MI9 in {settings.projects_dir}/<slug>. "
        f"Usa AGENTS.md o il server MCP mi9-control: analizza dipendenze, carica i file, configura .env in sicurezza, "
        f"avvia con Coolify / Docker / servizio persistente, verifica healthcheck e registra il progetto su "
        f"{clean_base}/api/agent/register con il token X-MI9-Key."
    )
    return {
        "projects_dir": settings.projects_dir,
        "register_endpoint": f"{clean_base}/api/agent/register",
        "header_name": "X-MI9-Key",
        "key_is_default": settings.agent_api_key == "changeme-agent-key",
        "manifest_example": manifest_example,
        "agent_prompt": agent_prompt,
    }
