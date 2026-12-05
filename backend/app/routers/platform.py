"""Platform info, snapshot, and restore routes."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app.auth import get_current_user
from app.db import db
from app.security import require_destructive_confirm
from app.services import platform_ops

router = APIRouter(prefix="/api/platform", tags=["platform"])


class RestoreSnapshotRequest(BaseModel):
    name: str


@router.get("/info")
def platform_info(_: str = Depends(get_current_user)) -> dict[str, Any]:
    return platform_ops.get_platform_info()


@router.post("/snapshot")
def create_snapshot(request: Request, user: str = Depends(get_current_user)) -> dict[str, Any]:
    res = platform_ops.create_snapshot()
    db.record_audit(user, "admin", "platform_snapshot", res["name"], "ok", request.client.host if request.client else "")
    return res


@router.post("/restore", dependencies=[Depends(require_destructive_confirm)])
def restore_snapshot(
    payload: RestoreSnapshotRequest,
    request: Request,
    user: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        res = platform_ops.restore_snapshot(payload.name)
        db.record_audit(user, "admin", "platform_restore", payload.name, "ok", request.client.host if request.client else "")
        return res
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
