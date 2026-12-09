"""Databases, backups, step-up restore, and Quick Links routes."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth import get_current_user, require_step_up
from app.db import db
from app.services import backups_db

router = APIRouter(prefix="/api/ops", tags=["ops"])


class CreateLinkRequest(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    url: str = Field(min_length=4, max_length=300)
    category: str = "Altro"
    description: str = ""


class RestoreBackupRequest(BaseModel):
    artifact_path: str | None = None


class CreateBackupJobRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    database_type: Literal["sqlite", "postgresql", "files"] = "sqlite"
    strategy: Literal["sqlite_platform", "postgres_docker", "tar_dir"] = "sqlite_platform"
    target: str = ""
    schedule: str = "Manuale"
    schedule_cron: str = ""
    retention_days: int = Field(default=14, ge=1, le=365)


@router.get("/overview")
def ops_overview(_: str = Depends(get_current_user)) -> dict[str, Any]:
    return backups_db.get_ops_overview()


@router.post("/backups")
def create_backup_job(
    payload: CreateBackupJobRequest,
    request: Request,
    user: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        job = backups_db.create_backup_job(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.record_audit(user, "admin", "backup_create", job["id"], "ok", request.client.host if request.client else "")
    return {"backup": job}


@router.delete(
    "/backups/{job_id}",
    dependencies=[Depends(require_step_up("backup_delete", lambda r: r.path_params.get("job_id", "*")))],
)
def delete_backup_job(
    job_id: str,
    request: Request,
    user: str = Depends(get_current_user),
) -> dict[str, bool]:
    if not backups_db.delete_backup_job(job_id):
        raise HTTPException(status_code=404, detail="Job di backup non trovato")
    db.record_audit(user, "admin", "backup_delete", job_id, "ok", request.client.host if request.client else "")
    return {"deleted": True}


@router.post("/backups/{job_id}/run")
def run_backup(
    job_id: str,
    request: Request,
    user: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        res = backups_db.run_backup(job_id)
        db.record_audit(user, "admin", "backup_run", job_id, res.get("last_status", "ok"), request.client.host if request.client else "")
        return {"backup": res}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/backups/{job_id}/restore",
    dependencies=[Depends(require_step_up("backup_restore", lambda r: r.path_params.get("job_id", "*")))],
)
def restore_backup(
    job_id: str,
    request: Request,
    payload: RestoreBackupRequest | None = None,
    user: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        res = backups_db.restore_backup(job_id, payload.artifact_path if payload else None)
        db.record_audit(user, "admin", "backup_restore", job_id, "ok", request.client.host if request.client else "")
        return res
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/links")
def create_link(
    payload: CreateLinkRequest,
    request: Request,
    user: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        link = backups_db.add_quick_link(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.record_audit(user, "admin", "quick_link_create", link["id"], "ok", request.client.host if request.client else "")
    return {"link": link}


@router.delete("/links/{link_id}")
def delete_link(
    link_id: str,
    request: Request,
    user: str = Depends(get_current_user),
) -> dict[str, bool]:
    if not backups_db.delete_quick_link(link_id):
        raise HTTPException(status_code=404, detail="Link non trovato")
    db.record_audit(user, "admin", "quick_link_delete", link_id, "ok", request.client.host if request.client else "")
    return {"deleted": True}
