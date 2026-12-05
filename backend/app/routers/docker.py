"""Docker container management routes with audit logging."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.auth import verify_agent_scope
from app.db import db
from app.services import docker_service

router = APIRouter(prefix="/api/docker", tags=["docker"])


@router.get("/containers")
def list_containers(_: dict[str, str] = Depends(verify_agent_scope("docker:read"))) -> dict[str, Any]:
    return docker_service.list_containers()


@router.post("/containers/{container_id}/{action}")
def control_container(
    container_id: str,
    action: str,
    request: Request,
    caller: dict[str, str] = Depends(verify_agent_scope("docker:control")),
) -> dict[str, Any]:
    try:
        res = docker_service.container_action(container_id, action)
        db.record_audit(
            caller["actor"],
            caller["actor_type"],
            f"docker_{action}",
            container_id,
            "ok",
            request.client.host if request.client else "",
        )
        return res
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
    _: dict[str, str] = Depends(verify_agent_scope("logs:read")),
) -> dict[str, Any]:
    try:
        return docker_service.get_container_logs(container_id, tail=tail)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
