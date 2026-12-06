"""Telegram bots, Python scripts, and automation routes."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth import get_current_user
from app.db import db
from app.services import scripts_bots

router = APIRouter(prefix="/api/workloads", tags=["workloads"])


class CreateWorkloadRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    category: Literal["telegram_bot", "python_script", "automation"] = "python_script"
    runtime: Literal["docker", "systemd", "script"] = "script"
    target: str = Field(min_length=1, max_length=240)
    schedule: str = "Manuale"
    schedule_cron: str = ""
    description: str = ""
    auto_restart: bool = False
    resource_limits: dict[str, Any] = {}


@router.get("")
def get_workloads(_: str = Depends(get_current_user)) -> dict[str, Any]:
    return {"workloads": scripts_bots.list_workloads()}


@router.post("")
def create_workload(
    payload: CreateWorkloadRequest,
    request: Request,
    user: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        wl = scripts_bots.create_workload(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.record_audit(user, "admin", "workload_create", wl["id"], "ok", request.client.host if request.client else "")
    return {"workload": wl}


@router.delete("/{workload_id}")
def delete_workload(
    workload_id: str,
    request: Request,
    user: str = Depends(get_current_user),
) -> dict[str, bool]:
    if not scripts_bots.delete_workload(workload_id):
        raise HTTPException(status_code=404, detail="Servizio non trovato")
    db.record_audit(user, "admin", "workload_delete", workload_id, "ok", request.client.host if request.client else "")
    return {"deleted": True}


@router.post("/{workload_id}/{action}")
async def control_workload(
    workload_id: str,
    action: str,
    request: Request,
    user: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        wl = await scripts_bots.perform_action(workload_id, action)
        db.record_audit(user, "admin", f"workload_{action}", workload_id, "ok", request.client.host if request.client else "")
        return {"workload": wl}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/{workload_id}/logs")
async def workload_logs(
    workload_id: str,
    _: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return await scripts_bots.get_logs(workload_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
