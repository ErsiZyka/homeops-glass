"""Managed projects & AI agent auto-registration routes."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth import get_current_user, verify_agent_or_user
from app.services import agent_registry

router = APIRouter(tags=["projects"])


class RegisterProjectRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    slug: str = ""
    type: Literal["web", "api", "telegram_bot", "python_script", "automation", "docker_service"] = "web"
    runtime: Literal["coolify", "docker", "systemd", "script"] = "docker"
    path: str = ""
    url: str = ""
    coolify_uuid: str = ""
    docker_container: str = ""
    command: str = ""
    schedule: str = "Sempre attivo (24/7)"
    status: Literal["running", "idle", "stopped"] = "running"
    deployed_by: str = "agent"
    description: str = ""


@router.get("/api/projects")
def list_projects(_: str = Depends(get_current_user)) -> dict[str, Any]:
    return {"projects": agent_registry.list_projects()}


@router.post("/api/agent/register")
def register_project(
    payload: RegisterProjectRequest,
    caller: str = Depends(verify_agent_or_user),
) -> dict[str, Any]:
    data = payload.model_dump()
    if caller == "agent-key" and not data.get("deployed_by"):
        data["deployed_by"] = "agent"
    record = agent_registry.register_project(data)
    return {"ok": True, "registered_by": caller, "project": record}


@router.delete("/api/projects/{project_id}")
def delete_project(
    project_id: str,
    _: str = Depends(get_current_user),
) -> dict[str, bool]:
    if not agent_registry.delete_project(project_id):
        raise HTTPException(status_code=404, detail="Progetto non trovato")
    return {"deleted": True}


@router.get("/api/agent/kit")
def agent_kit(
    request: Request,
    _: str = Depends(get_current_user),
) -> dict[str, Any]:
    base_url = str(request.base_url).rstrip("/")
    return agent_registry.get_agent_kit_info(base_url)
