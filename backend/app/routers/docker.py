"""Docker container management routes."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.auth import get_current_user
from app.services import docker_service

router = APIRouter(prefix="/api/docker", tags=["docker"])


@router.get("/containers")
def list_containers(_: str = Depends(get_current_user)) -> dict[str, Any]:
    return docker_service.list_containers()


@router.post("/containers/{container_id}/{action}")
def control_container(
    container_id: str,
    action: str,
    _: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return docker_service.container_action(container_id, action)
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
    _: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return docker_service.get_container_logs(container_id, tail=tail)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
