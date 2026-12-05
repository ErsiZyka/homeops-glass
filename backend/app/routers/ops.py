"""Databases, backups, SSD breakdown, and Quick Links routes."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import get_current_user
from app.services import backups_db

router = APIRouter(prefix="/api/ops", tags=["ops"])


class CreateLinkRequest(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    url: str = Field(min_length=4, max_length=300)
    category: str = "Altro"
    description: str = ""


@router.get("/overview")
def ops_overview(_: str = Depends(get_current_user)) -> dict[str, Any]:
    return backups_db.get_ops_overview()


@router.post("/backups/{job_id}/run")
def run_backup(
    job_id: str,
    _: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return {"backup": backups_db.run_backup(job_id)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/links")
def create_link(
    payload: CreateLinkRequest,
    _: str = Depends(get_current_user),
) -> dict[str, Any]:
    return {"link": backups_db.add_quick_link(payload.model_dump())}


@router.delete("/links/{link_id}")
def delete_link(
    link_id: str,
    _: str = Depends(get_current_user),
) -> dict[str, bool]:
    if not backups_db.delete_quick_link(link_id):
        raise HTTPException(status_code=404, detail="Link non trovato")
    return {"deleted": True}
