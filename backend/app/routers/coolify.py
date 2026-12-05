"""Coolify API integration routes."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.auth import get_current_user
from app.services import coolify_service

router = APIRouter(prefix="/api/coolify", tags=["coolify"])


@router.get("/overview")
async def coolify_overview(_: str = Depends(get_current_user)) -> dict[str, Any]:
    return await coolify_service.get_coolify_overview()


@router.post("/resources/{uuid}/{action}")
async def coolify_action(
    uuid: str,
    action: str,
    kind: str = Query(default="application"),
    _: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return await coolify_service.resource_action(uuid, action, kind=kind)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
