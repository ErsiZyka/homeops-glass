"""JWT authentication helpers and FastAPI/WebSocket dependencies."""

import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import Cookie, Depends, Header, HTTPException, WebSocket, status

from app.config import Settings, get_settings

COOKIE_NAME = "mi9_session"
ALGORITHM = "HS256"
TOKEN_TTL_HOURS = 24


def _derive_signing_key(settings: Settings) -> bytes:
    return hashlib.sha256(settings.secret_key.encode("utf-8")).digest()


def verify_credentials(username: str, password: str, settings: Settings) -> bool:
    """Constant-time check against configured .env credentials."""
    user_ok = hmac.compare_digest(username.strip(), settings.admin_username)
    pass_ok = hmac.compare_digest(password, settings.admin_password)
    return user_ok and pass_ok


def create_access_token(username: str, settings: Settings) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": username,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=TOKEN_TTL_HOURS)).timestamp()),
    }
    return jwt.encode(payload, _derive_signing_key(settings), algorithm=ALGORITHM)


def decode_access_token(token: str, settings: Settings) -> Optional[str]:
    try:
        payload = jwt.decode(
            token, _derive_signing_key(settings), algorithms=[ALGORITHM]
        )
        subject = payload.get("sub")
        if isinstance(subject, str) and subject:
            return subject
    except jwt.PyJWTError:
        return None
    return None


def _extract_bearer(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return None


def get_current_user(
    mi9_session: Optional[str] = Cookie(default=None, alias=COOKIE_NAME),
    authorization: Optional[str] = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> str:
    """Validate JWT from HttpOnly cookie or Authorization header."""
    token = mi9_session or _extract_bearer(authorization)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Autenticazione richiesta",
        )
    username = decode_access_token(token, settings)
    if not username:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessione non valida o scaduta",
        )
    return username


def verify_agent_or_user(
    x_mi9_key: Optional[str] = Header(default=None, alias="X-MI9-Key"),
    mi9_session: Optional[str] = Cookie(default=None, alias=COOKIE_NAME),
    authorization: Optional[str] = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> str:
    """Allow either a valid X-MI9-Key header (for deploy agents) or admin JWT."""
    if x_mi9_key and settings.agent_api_key:
        if hmac.compare_digest(x_mi9_key.strip(), settings.agent_api_key):
            return "agent-key"
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Chiave X-MI9-Key non valida",
        )
    return get_current_user(mi9_session, authorization, settings)


def verify_ws_auth(websocket: WebSocket, settings: Settings) -> Optional[str]:
    """Extract and validate JWT from WebSocket cookies or query param."""
    token = websocket.cookies.get(COOKIE_NAME) or websocket.query_params.get("token")
    if not token:
        return None
    return decode_access_token(token, settings)
