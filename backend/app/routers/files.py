"""Jailed File Manager REST routes with agent isolation, streamed uploads, and step-up deletes."""

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.auth import require_step_up, verify_agent_scope
from app.db import db
from app.security import stream_upload_to_tempfile
from app.services import file_manager

router = APIRouter(prefix="/api/files", tags=["files"])


class WriteFileRequest(BaseModel):
    path: str
    content: str


class MkdirRequest(BaseModel):
    path: str


def _is_agent_caller(caller: dict[str, Any]) -> bool:
    return caller.get("actor_type") in {"agent_token", "agent_key"}


@router.get("/roots")
def get_roots(caller: dict[str, Any] = Depends(verify_agent_scope("files:read"))) -> dict[str, Any]:
    return {"roots": file_manager.list_roots(is_agent=_is_agent_caller(caller))}


@router.get("/list")
def list_dir(
    path: str = Query(default=""),
    caller: dict[str, Any] = Depends(verify_agent_scope("files:read")),
) -> dict[str, Any]:
    try:
        return file_manager.list_directory(path, is_agent=_is_agent_caller(caller))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except NotADirectoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/read")
def read_file(
    path: str = Query(...),
    caller: dict[str, Any] = Depends(verify_agent_scope("files:read")),
) -> dict[str, Any]:
    try:
        return file_manager.read_file_content(path, is_agent=_is_agent_caller(caller))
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
    caller: dict[str, Any] = Depends(verify_agent_scope("files:write")),
) -> dict[str, Any]:
    try:
        res = file_manager.write_file_content(payload.path, payload.content, is_agent=_is_agent_caller(caller))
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
    caller: dict[str, Any] = Depends(verify_agent_scope("files:write")),
) -> dict[str, Any]:
    tmp_path: Path | None = None
    try:
        tmp_path = await stream_upload_to_tempfile(file, max_bytes=file_manager.MAX_UPLOAD_BYTES)
        res = file_manager.save_uploaded_file_from_path(
            directory, file.filename or "upload.bin", tmp_path, is_agent=_is_agent_caller(caller)
        )
        db.record_audit(caller["actor"], caller["actor_type"], "file_upload", res["path"], "ok", request.client.host if request.client else "")
        return res
    except HTTPException:
        raise
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


@router.get("/download")
def download_file(
    path: str = Query(...),
    caller: dict[str, Any] = Depends(verify_agent_scope("files:read")),
) -> FileResponse:
    try:
        resolved = file_manager.resolve_jailed_path(path, is_agent=_is_agent_caller(caller))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not resolved.is_file():
        raise HTTPException(status_code=404, detail="File non trovato")
    return FileResponse(resolved, filename=resolved.name)


@router.post("/mkdir")
def mkdir(
    payload: MkdirRequest,
    request: Request,
    caller: dict[str, Any] = Depends(verify_agent_scope("files:write")),
) -> dict[str, Any]:
    try:
        res = file_manager.create_directory(payload.path, is_agent=_is_agent_caller(caller))
        db.record_audit(caller["actor"], caller["actor_type"], "file_mkdir", res["path"], "ok", request.client.host if request.client else "")
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.delete(
    "/delete",
    dependencies=[Depends(require_step_up("file_delete", lambda r: r.query_params.get("path", "*")))],
)
def delete_item(
    request: Request,
    path: str = Query(...),
    caller: dict[str, Any] = Depends(verify_agent_scope("files:write")),
) -> dict[str, Any]:
    try:
        res = file_manager.delete_path(path, is_agent=_is_agent_caller(caller))
        db.record_audit(caller["actor"], caller["actor_type"], "file_delete", res["path"], "ok", request.client.host if request.client else "")
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
