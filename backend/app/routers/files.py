"""Jailed File Manager REST routes with audit logging."""

from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.auth import verify_agent_scope
from app.db import db
from app.security import require_destructive_confirm
from app.services import file_manager

router = APIRouter(prefix="/api/files", tags=["files"])


class WriteFileRequest(BaseModel):
    path: str
    content: str


class MkdirRequest(BaseModel):
    path: str


@router.get("/roots")
def get_roots(_: dict[str, str] = Depends(verify_agent_scope("files:read"))) -> dict[str, Any]:
    return {"roots": file_manager.list_roots()}


@router.get("/list")
def list_dir(
    path: str = Query(default=""),
    _: dict[str, str] = Depends(verify_agent_scope("files:read")),
) -> dict[str, Any]:
    try:
        return file_manager.list_directory(path)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except NotADirectoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/read")
def read_file(
    path: str = Query(...),
    _: dict[str, str] = Depends(verify_agent_scope("files:read")),
) -> dict[str, Any]:
    try:
        return file_manager.read_file_content(path)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc


@router.put("/write")
def write_file(
    payload: WriteFileRequest,
    request: Request,
    caller: dict[str, str] = Depends(verify_agent_scope("files:write")),
) -> dict[str, Any]:
    try:
        res = file_manager.write_file_content(payload.path, payload.content)
        db.record_audit(caller["actor"], caller["actor_type"], "file_write", res["path"], "ok", request.client.host if request.client else "")
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc


@router.post("/upload")
async def upload_file(
    request: Request,
    directory: str = Form(default=""),
    file: UploadFile = File(...),
    caller: dict[str, str] = Depends(verify_agent_scope("files:write")),
) -> dict[str, Any]:
    try:
        content = await file.read()
        res = file_manager.save_uploaded_file(directory, file.filename or "upload.bin", content)
        db.record_audit(caller["actor"], caller["actor_type"], "file_upload", res["path"], "ok", request.client.host if request.client else "")
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/download")
def download_file(
    path: str = Query(...),
    _: dict[str, str] = Depends(verify_agent_scope("files:read")),
) -> FileResponse:
    try:
        resolved = file_manager.resolve_jailed_path(path)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not resolved.is_file():
        raise HTTPException(status_code=404, detail="File non trovato")
    return FileResponse(resolved, filename=resolved.name)


@router.post("/mkdir")
def mkdir(
    payload: MkdirRequest,
    request: Request,
    caller: dict[str, str] = Depends(verify_agent_scope("files:write")),
) -> dict[str, Any]:
    try:
        res = file_manager.create_directory(payload.path)
        db.record_audit(caller["actor"], caller["actor_type"], "file_mkdir", res["path"], "ok", request.client.host if request.client else "")
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.delete("/delete", dependencies=[Depends(require_destructive_confirm)])
def delete_item(
    request: Request,
    path: str = Query(...),
    caller: dict[str, str] = Depends(verify_agent_scope("files:write")),
) -> dict[str, Any]:
    try:
        res = file_manager.delete_path(path)
        db.record_audit(caller["actor"], caller["actor_type"], "file_delete", res["path"], "ok", request.client.host if request.client else "")
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
