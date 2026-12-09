"""Managed projects & AI agent auto-registration routes."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth import enforce_agent_slug_access, get_current_user, require_step_up, verify_agent_scope
from app.db import db
from app.services import agent_deployer, agent_registry
from app.store import store

router = APIRouter(tags=["projects"])


class RegisterProjectRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    slug: str = ""
    type: Literal["web", "api", "node", "telegram_bot", "python_script", "automation", "docker_service"] = "web"
    runtime: Literal["coolify", "docker", "systemd", "script"] = "docker"
    path: str = ""
    url: str = ""
    coolify_uuid: str = ""
    docker_container: str = ""
    command: str = ""
    schedule: str = "Sempre attivo (24/7)"
    status: Literal["running", "idle", "stopped"] = "running"
    deployed_by: str = ""
    version: str = "v1"
    ports: list[str] = []
    health_url: str = ""
    resource_limits: dict[str, Any] = {}
    description: str = ""


@router.get("/api/projects")
def list_projects(caller: dict[str, Any] = Depends(verify_agent_scope("projects:read"))) -> dict[str, Any]:
    return {"projects": agent_registry.list_projects(), "actor": caller["actor"]}


@router.post("/api/agent/register")
def register_project(
    payload: RegisterProjectRequest,
    caller: dict[str, Any] = Depends(verify_agent_scope("projects:deploy")),
) -> dict[str, Any]:
    data = payload.model_dump()
    if payload.slug:
        enforce_agent_slug_access(caller, payload.slug)
    if caller["actor_type"] != "admin" or not data.get("deployed_by"):
        data["deployed_by"] = caller["actor"]
    try:
        record = agent_registry.register_project(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.record_audit(
        caller["actor"],
        caller["actor_type"],
        "project_register",
        record.get("slug", payload.name),
        "ok",
        caller.get("ip", ""),
        {"version": record.get("version"), "runtime": record.get("runtime")},
    )
    return {"ok": True, "registered_by": caller["actor"], "project": record}


@router.delete(
    "/api/projects/{project_id}",
    dependencies=[
        Depends(require_step_up("project_delete", lambda r: r.path_params.get("project_id", "*")))
    ],
)
def delete_project(
    project_id: str,
    request: Request,
    user: str = Depends(get_current_user),
) -> dict[str, bool]:
    if not agent_registry.delete_project(project_id):
        raise HTTPException(status_code=404, detail="Progetto non trovato")
    db.record_audit(user, "admin", "project_delete", project_id, "ok", request.client.host if request.client else "")
    return {"deleted": True}


class UpdateProjectEnvRequest(BaseModel):
    env: dict[str, str] = {}


@router.get("/api/projects/{slug}/env")
def get_project_env(
    slug: str,
    _: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        env_map = agent_deployer.get_project_env_vars(slug)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"slug": slug, "env": [{"key": k, "value": v} for k, v in env_map.items()]}


@router.put("/api/projects/{slug}/env")
def update_project_env(
    slug: str,
    payload: UpdateProjectEnvRequest,
    request: Request,
    user: str = Depends(get_current_user),
) -> dict[str, Any]:
    if store.get_project_by_slug(slug) is None:
        raise HTTPException(status_code=404, detail=f"Progetto non trovato: {slug}")
    try:
        res = agent_deployer.set_project_env(slug, payload.env)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.record_audit(
        user,
        "admin",
        "project_env_update",
        slug,
        "ok",
        request.client.host if request.client else "",
        {"keys_count": res["keys_count"]},
    )
    return res


@router.get("/api/agent/kit")
def agent_kit(
    request: Request,
    _: str = Depends(get_current_user),
) -> dict[str, Any]:
    base_url = str(request.base_url).rstrip("/")
    return agent_registry.get_agent_kit_info(base_url)
