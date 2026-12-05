"""Host OS processes & systemd service management routes."""

from typing import Any

import psutil
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from app.auth import get_current_user
from app.db import db
from app.security import require_destructive_confirm
from app.services import processes_service

router = APIRouter(tags=["processes"])


class SignalRequest(BaseModel):
    signal: str = "SIGTERM"


@router.get("/api/processes")
def get_processes(
    limit: int = Query(default=80, ge=10, le=300),
    search: str = Query(default=""),
    _: str = Depends(get_current_user),
) -> dict[str, Any]:
    return {"processes": processes_service.list_processes(limit=limit, search=search)}


@router.post("/api/processes/{pid}/signal", dependencies=[Depends(require_destructive_confirm)])
def signal_process(
    pid: int,
    payload: SignalRequest,
    request: Request,
    user: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        res = processes_service.signal_process(pid, payload.signal)
        db.record_audit(user, "admin", "process_signal", str(pid), "ok", request.client.host if request.client else "", {"signal": payload.signal})
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except psutil.NoSuchProcess as exc:
        raise HTTPException(status_code=404, detail="Processo non trovato") from exc
    except psutil.AccessDenied as exc:
        raise HTTPException(status_code=403, detail="Permessi insufficienti sul processo") from exc


@router.get("/api/services/systemd")
async def list_systemd(_: str = Depends(get_current_user)) -> dict[str, Any]:
    return await processes_service.list_systemd_services()


@router.post("/api/services/systemd/{unit}/{action}")
async def control_systemd(
    unit: str,
    action: str,
    request: Request,
    user: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        res = await processes_service.control_systemd_service(unit, action)
        db.record_audit(user, "admin", f"systemd_{action}", unit, "ok", request.client.host if request.client else "")
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/api/services/systemd/{unit}/logs")
async def systemd_logs(
    unit: str,
    lines: int = Query(default=80, ge=10, le=500),
    _: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return await processes_service.get_systemd_logs(unit, lines=lines)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
