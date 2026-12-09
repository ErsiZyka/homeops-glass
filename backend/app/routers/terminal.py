"""Authenticated WebSocket terminal & SSH profile management routes (step-up delete)."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, status
from pydantic import BaseModel, Field

from app.auth import get_current_user, require_step_up, verify_ws_auth
from app.config import get_settings
from app.db import db
from app.services import ssh_service, terminal_service

router = APIRouter(tags=["terminal"])


class CreateSshProfileRequest(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    host: str = Field(min_length=1, max_length=120)
    port: int = Field(default=22, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=60)
    auth_type: Literal["key_path", "private_key", "password"] = "key_path"
    secret: str = ""
    passphrase: str = ""
    known_hosts_policy: Literal["strict", "tofu"] = "tofu"


@router.get("/api/ssh/profiles")
def list_profiles(_: str = Depends(get_current_user)) -> dict[str, Any]:
    return {"profiles": ssh_service.list_ssh_profiles()}


@router.post("/api/ssh/profiles")
def add_profile(
    payload: CreateSshProfileRequest,
    request: Request,
    user: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        profile = ssh_service.create_ssh_profile(payload.model_dump())
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    db.record_audit(
        user,
        "admin",
        "ssh_profile_create",
        profile["name"],
        "ok",
        request.client.host if request.client else "",
    )
    return {"profile": profile}


@router.delete(
    "/api/ssh/profiles/{profile_id}",
    dependencies=[
        Depends(require_step_up("ssh_profile_delete", lambda r: r.path_params.get("profile_id", "*")))
    ],
)
def remove_profile(
    profile_id: str,
    request: Request,
    user: str = Depends(get_current_user),
) -> dict[str, bool]:
    if not ssh_service.delete_ssh_profile(profile_id):
        raise HTTPException(status_code=404, detail="Profilo SSH non trovato o definito in .env")
    db.record_audit(
        user,
        "admin",
        "ssh_profile_delete",
        profile_id,
        "ok",
        request.client.host if request.client else "",
    )
    return {"deleted": True}


@router.post("/api/ssh/profiles/{profile_id}/test")
async def test_ssh_profile(
    profile_id: str,
    user: str = Depends(get_current_user),
) -> dict[str, Any]:
    from app.services.system_monitor import is_demo_mode

    profiles = ssh_service.list_ssh_profiles()
    if not any(p["id"] == profile_id for p in profiles):
        raise HTTPException(status_code=404, detail="Profilo SSH non trovato")
    if is_demo_mode():
        return {"ok": True, "mode": "demo", "output": "Linux homeops-server (Preview SSH OK)"}
    try:
        rc, out, err = await ssh_service.exec_ssh_command("uname -srm", profile_id=profile_id, timeout=8.0)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Test SSH fallito: {exc}") from exc
    if rc != 0:
        raise HTTPException(status_code=502, detail=err.strip() or f"SSH exit code {rc}")
    db.record_audit(user, "admin", "ssh_profile_test", profile_id, "ok")
    return {"ok": True, "mode": "live", "output": out.strip()}


@router.websocket("/ws/terminal")
async def terminal_ws(websocket: WebSocket) -> None:
    user = verify_ws_auth(websocket, get_settings(), expected_scope="terminal")
    if not user:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    await websocket.accept()
    profile_id = websocket.query_params.get("profile_id") or None
    await terminal_service.handle_terminal_ws(websocket, user, profile_id)
