"""Authentication routes with rate limiting, audit logging, and WS tickets."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel

from app.auth import COOKIE_NAME, create_access_token, get_current_user, verify_credentials
from app.config import Settings, get_settings
from app.db import db
from app.security import login_rate_limiter, ws_ticket_store
from app.services.system_monitor import is_demo_mode

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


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
        max_age=60 * 60 * 24,
        path="/",
    )
    db.record_audit(settings.admin_username, "admin", "login", "auth", "ok", ip)
    return {
        "authenticated": True,
        "username": settings.admin_username,
        "server_name": settings.server_name,
        "mode": "demo" if is_demo_mode() else "live",
        "default_password_warning": settings.is_default_password,
    }


@router.post("/logout")
def logout(request: Request, response: Response) -> dict[str, bool]:
    ip = request.client.host if request.client else ""
    db.record_audit("session", "admin", "logout", "auth", "ok", ip)
    response.delete_cookie(key=COOKIE_NAME, path="/")
    return {"authenticated": False}


@router.get("/me")
def me(
    username: str = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    return {
        "authenticated": True,
        "username": username,
        "server_name": settings.server_name,
        "mode": "demo" if is_demo_mode() else "live",
        "default_password_warning": settings.is_default_password,
    }


@router.post("/ws-ticket")
def issue_ws_ticket(username: str = Depends(get_current_user)) -> dict[str, str]:
    """Issue a 30s single-use WebSocket handshake ticket."""
    return {"ticket": ws_ticket_store.issue(username)}
