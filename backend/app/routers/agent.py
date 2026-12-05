"""Autonomous AI agent REST API routes (scoped X-MI9-Key + audit log)."""

from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel

from app.auth import verify_agent_scope
from app.db import db
from app.services import agent_deployer
from app.store import store

router = APIRouter(prefix="/api/agent", tags=["agent"])


class SetEnvRequest(BaseModel):
    env: dict[str, str]


class DeployProjectRequest(BaseModel):
    name: str = ""
    type: str = ""
    runtime: str = ""
    version: str = ""
    url: str = ""
    health_url: str = ""
    ports: list[str] = []
    resource_limits: dict[str, Any] = {}
    entrypoint: str = ""
    docker_container: str = ""
    coolify_uuid: str = ""
    description: str = ""


class RollbackRequest(BaseModel):
    version: str = ""


@router.get("/server-profile")
async def server_profile(
    caller: dict[str, str] = Depends(verify_agent_scope("server:read")),
) -> dict[str, Any]:
    db.record_audit(caller["actor"], caller["actor_type"], "agent_server_profile", "mi9", "ok", caller.get("ip", ""))
    return await agent_deployer.get_server_profile()


@router.post("/projects/{slug}/upload")
async def upload_bundle(
    slug: str,
    request: Request,
    file: UploadFile = File(...),
    version: str = Form(default=""),
    caller: dict[str, str] = Depends(verify_agent_scope("files:write")),
) -> dict[str, Any]:
    try:
        raw = await file.read()
        res = agent_deployer.upload_project_bundle(slug, file.filename or "bundle.tar.gz", raw, version=version)
        db.record_audit(caller["actor"], caller["actor_type"], "agent_upload", f"{slug}:{res['version']}", "ok", request.client.host if request.client else "")
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/projects/{slug}/env")
def set_env(
    slug: str,
    payload: SetEnvRequest,
    request: Request,
    caller: dict[str, str] = Depends(verify_agent_scope("env:write")),
) -> dict[str, Any]:
    res = agent_deployer.set_project_env(slug, payload.env)
    db.record_audit(caller["actor"], caller["actor_type"], "agent_env_set", slug, "ok", request.client.host if request.client else "", {"keys": list(payload.env.keys())})
    return res


@router.post("/projects/{slug}/deploy")
async def deploy_project(
    slug: str,
    payload: DeployProjectRequest,
    request: Request,
    caller: dict[str, str] = Depends(verify_agent_scope("projects:deploy")),
) -> dict[str, Any]:
    try:
        data = payload.model_dump()
        data["deployed_by"] = caller["actor"]
        res = await agent_deployer.deploy_project(slug, data)
        db.record_audit(caller["actor"], caller["actor_type"], "agent_deploy", slug, "ok", request.client.host if request.client else "", {"version": res["project"]["version"]})
        return res
    except RuntimeError as exc:
        db.record_audit(caller["actor"], caller["actor_type"], "agent_deploy", slug, "failed", request.client.host if request.client else "", {"error": str(exc)})
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/projects/{slug}/rollback")
async def rollback_project(
    slug: str,
    payload: RollbackRequest,
    request: Request,
    caller: dict[str, str] = Depends(verify_agent_scope("projects:rollback")),
) -> dict[str, Any]:
    try:
        res = await agent_deployer.rollback_project(slug, payload.version, deployed_by=caller["actor"])
        db.record_audit(caller["actor"], caller["actor_type"], "agent_rollback", slug, "ok", request.client.host if request.client else "", {"version": res["project"]["version"]})
        return res
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/projects/{slug}/status")
def project_status(
    slug: str,
    _: dict[str, str] = Depends(verify_agent_scope("projects:read")),
) -> dict[str, Any]:
    proj = store.get_project_by_slug(slug)
    if proj is None:
        raise HTTPException(status_code=404, detail=f"Progetto non trovato: {slug}")
    return {"project": proj}


@router.get("/projects/{slug}/logs")
async def project_logs(
    slug: str,
    _: dict[str, str] = Depends(verify_agent_scope("logs:read")),
) -> dict[str, Any]:
    try:
        return await agent_deployer.get_project_logs(slug)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
