"""Docker container management routes with agent boundaries, step-up stop on critical containers, and audit."""

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from app.auth import require_step_up, verify_agent_scope
from app.config import get_settings
from app.db import db
from app.security import PROTECTED_CONTAINERS
from app.services import docker_service

router = APIRouter(prefix="/api/docker", tags=["docker"])


@router.get("/containers")
def list_containers(_: dict[str, Any] = Depends(verify_agent_scope("docker:read"))) -> dict[str, Any]:
    return docker_service.list_containers()


@router.post("/containers/{container_id}/{action}")
def control_container(
    container_id: str,
    action: str,
    request: Request,
    x_mi9_stepup: str | None = Header(default=None, alias="X-MI9-StepUp-Token"),
    caller: dict[str, Any] = Depends(verify_agent_scope("docker:control")),
) -> dict[str, Any]:
    is_agent = caller.get("actor_type") in {"agent_token", "agent_key"}
    if not is_agent and action == "stop" and docker_service.is_protected_container(container_id):
        checker = require_step_up("docker_stop", lambda r: r.path_params.get("container_id", "*"))
        checker(request, x_mi9_stepup, str(caller["actor"]), get_settings())
    try:
        res = docker_service.container_action(container_id, action, is_agent=is_agent)
        db.record_audit(
            caller["actor"],
            caller["actor_type"],
            f"docker_{action}",
            container_id,
            "ok",
            request.client.host if request.client else "",
        )
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/containers/{container_id}/logs")
def container_logs(
    container_id: str,
    tail: int = Query(default=120, ge=10, le=500),
    caller: dict[str, Any] = Depends(verify_agent_scope("logs:read")),
) -> dict[str, Any]:
    is_agent = caller.get("actor_type") in {"agent_token", "agent_key"}
    try:
        return docker_service.get_container_logs(container_id, tail=tail, is_agent=is_agent)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
