"""Authentication routes: login, JWT-revoking logout, CSRF token, step-up challenge, WS tickets."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from app.auth import (
    COOKIE_NAME,
    CSRF_COOKIE_NAME,
    create_access_token,
    decode_access_token_payload,
    get_current_user,
    issue_step_up_token,
    verify_credentials,
)
from app.config import Settings, get_settings
from app.db import db
from app.security import login_rate_limiter, step_up_rate_limiter, verify_password, ws_ticket_store
from app.services.system_monitor import is_demo_mode

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class StepUpRequest(BaseModel):
    password: str
    action: str = Field(min_length=2, max_length=64)
    resource: str = Field(default="*", max_length=256)


class WsTicketRequest(BaseModel):
    scope: Literal["terminal", "telemetry"] = "terminal"


def _set_csrf_cookie(response: Response, settings: Settings) -> str:
    csrf_val = secrets.token_urlsafe(24)
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_val,
        httponly=False,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=60 * 60 * 8,
        path="/",
    )
    return csrf_val


@router.post("/login")
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    ip = request.client.host if request.client else "unknown"
    login_rate_limiter.check(ip)

    if not verify_credentials(payload.username, payload.password, settings):
        login_rate_limiter.record_failure(ip)
        db.record_audit(payload.username, "admin", "login", "auth", "failed", ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenziali non valide",
        )

    login_rate_limiter.reset(ip)
    token = create_access_token(settings.admin_username, settings)
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=60 * 60 * 8,
        path="/",
    )
    csrf_token = _set_csrf_cookie(response, settings)
    db.record_audit(settings.admin_username, "admin", "login", "auth", "ok", ip)
    return {
        "authenticated": True,
        "username": settings.admin_username,
        "server_name": settings.server_name,
        "mode": "demo" if is_demo_mode() else "live",
        "default_password_warning": settings.is_default_password,
        "csrf_token": csrf_token,
    }


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    mi9_session: Optional[str] = Cookie(default=None, alias=COOKIE_NAME),
    settings: Settings = Depends(get_settings),
) -> dict[str, bool]:
    ip = request.client.host if request.client else ""
    actor = "session"
    if mi9_session:
        payload = decode_access_token_payload(mi9_session, settings)
        if payload:
            actor = str(payload.get("sub") or "session")
            jti = str(payload.get("jti") or "")
            exp_ts = int(payload.get("exp") or 0)
            if jti:
                exp_iso = datetime.fromtimestamp(exp_ts, tz=timezone.utc).isoformat(timespec="seconds")
                db.revoke_jwt(jti, exp_iso)
    db.record_audit(actor, "admin", "logout", "auth", "ok", ip)
    response.delete_cookie(key=COOKIE_NAME, path="/")
    response.delete_cookie(key=CSRF_COOKIE_NAME, path="/")
    return {"authenticated": False}


@router.get("/me")
def me(
    response: Response,
    mi9_csrf: Optional[str] = Cookie(default=None, alias=CSRF_COOKIE_NAME),
    username: str = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    csrf_token = mi9_csrf or _set_csrf_cookie(response, settings)
    return {
        "authenticated": True,
        "username": username,
        "server_name": settings.server_name,
        "mode": "demo" if is_demo_mode() else "live",
        "default_password_warning": settings.is_default_password,
        "csrf_token": csrf_token,
    }


@router.post("/step-up")
def step_up_authorize(
    payload: StepUpRequest,
    request: Request,
    username: str = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """Re-verify admin password and mint a single-use 90s step-up token for destructive actions."""
    ip = request.client.host if request.client else "unknown"
    rate_key = f"stepup:{username}:{ip}"
    step_up_rate_limiter.check(rate_key)
    if not verify_password(payload.password, settings):
        step_up_rate_limiter.record_failure(rate_key)
        db.record_audit(username, "admin", f"step_up:{payload.action}", payload.resource, "failed", ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Password non corretta per conferma operazione",
        )
    step_up_rate_limiter.reset(rate_key)
    issued = issue_step_up_token(username, payload.action, payload.resource, settings)
    db.record_audit(username, "admin", f"step_up:{payload.action}", payload.resource, "ok", ip)
    return issued


@router.post("/ws-ticket")
def issue_ws_ticket(
    request: Request,
    payload: WsTicketRequest | None = None,
    username: str = Depends(get_current_user),
) -> dict[str, str]:
    """Issue a 30s single-use WebSocket handshake ticket bound to scope, IP, and origin."""
    scope = payload.scope if payload else "terminal"
    ip = request.client.host if request.client else ""
    origin = (request.headers.get("origin") or "").strip()
    return {"ticket": ws_ticket_store.issue(username, scope=scope, client_ip=ip, origin=origin)}
