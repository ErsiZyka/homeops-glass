"""Authentication routes (login, logout, session status)."""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel

from app.auth import COOKIE_NAME, create_access_token, get_current_user, verify_credentials
from app.config import Settings, get_settings
from app.services.system_monitor import is_demo_mode

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


@router.post("/login")
def login(
    payload: LoginRequest,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    if not verify_credentials(payload.username, payload.password, settings):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credenziali non valide",
        )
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
    return {
        "authenticated": True,
        "username": settings.admin_username,
        "server_name": settings.server_name,
        "mode": "demo" if is_demo_mode() else "live",
        "default_password_warning": settings.is_default_password,
    }


@router.post("/logout")
def logout(response: Response) -> dict[str, bool]:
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
