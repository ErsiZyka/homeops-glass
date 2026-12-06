"""Host OS processes & systemd service management routes with step-up confirmation."""

from typing import Any

import psutil
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel

from app.auth import get_current_user, require_step_up
from app.config import get_settings
from app.db import db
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


@router.post(
    "/api/processes/{pid}/signal",
    dependencies=[Depends(require_step_up("process_signal", lambda r: r.path_params.get("pid", "*")))],
)
def signal_process(
    pid: int,
    payload: SignalRequest,
    request: Request,
    user: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        res = processes_service.signal_process(pid, payload.signal)
        db.record_audit(
            user,
            "admin",
            "process_signal",
            str(pid),
            "ok",
            request.client.host if request.client else "",
            {"signal": payload.signal},
        )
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
    x_mi9_stepup: str | None = Header(default=None, alias="X-MI9-StepUp-Token"),
    user: str = Depends(get_current_user),
) -> dict[str, Any]:
    if action in {"stop", "restart"}:
        # Enforce server-side step-up authorization for service stop/restart
        checker = require_step_up("systemd_control", lambda r: r.path_params.get("unit", "*"))
        checker(request, x_mi9_stepup, user, get_settings())
    try:
        res = await processes_service.control_systemd_service(unit, action)
        db.record_audit(
            user, "admin", f"systemd_{action}", unit, "ok", request.client.host if request.client else ""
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
        raise HTTPException(status_code=503, detail=str(exc)) from exc
