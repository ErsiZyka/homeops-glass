"""Coolify API integration routes with UUID/kind validation and agent secret masking."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.auth import verify_agent_scope
from app.db import db
from app.services import coolify_service

router = APIRouter(prefix="/api/coolify", tags=["coolify"])


class CoolifyEnvRequest(BaseModel):
    key: str = Field(min_length=1, max_length=120)
    value: str = ""


class CreateCoolifyAppRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    project_uuid: str = ""
    server_uuid: str = ""
    environment_name: str = "production"
    git_repository: str = ""
    git_branch: str = "main"
    build_pack: str = "dockerfile"
    ports_exposes: str = "3000"
    domains: str = ""


@router.get("/overview")
async def coolify_overview(_: dict[str, Any] = Depends(verify_agent_scope("coolify:read"))) -> dict[str, Any]:
    return await coolify_service.get_coolify_overview()


@router.get("/deployments")
async def coolify_deployments(_: dict[str, Any] = Depends(verify_agent_scope("coolify:read"))) -> dict[str, Any]:
    return {"deployments": await coolify_service.list_deployments()}


@router.get("/resources/{uuid}/logs")
async def coolify_logs(
    uuid: str,
    kind: Literal["application", "service", "database"] = Query(default="application"),
    lines: int = Query(default=120, ge=10, le=500),
    _: dict[str, Any] = Depends(verify_agent_scope("coolify:read")),
) -> dict[str, Any]:
    try:
        return await coolify_service.get_resource_logs(uuid, kind=kind, lines=lines)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/resources/{uuid}/envs")
async def get_envs(
    uuid: str,
    caller: dict[str, Any] = Depends(verify_agent_scope("coolify:read")),
) -> dict[str, Any]:
    mask_values = caller.get("actor_type") != "admin"
    try:
        return {"envs": await coolify_service.get_resource_envs(uuid, mask_values=mask_values)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/resources/{uuid}/envs")
async def set_env(
    uuid: str,
    payload: CoolifyEnvRequest,
    request: Request,
    caller: dict[str, Any] = Depends(verify_agent_scope("coolify:deploy")),
) -> dict[str, Any]:
    try:
        res = await coolify_service.set_resource_env(uuid, payload.key, payload.value)
        db.record_audit(caller["actor"], caller["actor_type"], "coolify_env_set", f"{uuid}:{payload.key}", "ok", request.client.host if request.client else "")
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/resources/{uuid}/{action}")
async def coolify_action(
    uuid: str,
    action: str,
    request: Request,
    kind: Literal["application", "service", "database"] = Query(default="application"),
    caller: dict[str, Any] = Depends(verify_agent_scope("coolify:deploy")),
) -> dict[str, Any]:
    try:
        res = await coolify_service.resource_action(uuid, action, kind=kind)
        db.record_audit(caller["actor"], caller["actor_type"], f"coolify_{action}", uuid, "ok", request.client.host if request.client else "", {"kind": kind})
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/applications")
async def create_app(
    payload: CreateCoolifyAppRequest,
    request: Request,
    caller: dict[str, Any] = Depends(verify_agent_scope("coolify:deploy")),
) -> dict[str, Any]:
    try:
        res = await coolify_service.create_application(payload.model_dump())
        db.record_audit(caller["actor"], caller["actor_type"], "coolify_app_create", payload.name, "ok", request.client.host if request.client else "")
        return res
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
