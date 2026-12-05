"""JWT authentication, scoped revocable agent tokens, and WebSocket ticket auth."""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

import jwt
from fastapi import Cookie, Depends, Header, HTTPException, Request, WebSocket, status

from app.config import Settings, get_settings
from app.db import db
from app.security import hash_agent_token, verify_password, ws_ticket_store

COOKIE_NAME = "mi9_session"
ALGORITHM = "HS256"
TOKEN_TTL_HOURS = 24


def _derive_signing_key(settings: Settings) -> bytes:
    return hashlib.sha256(settings.secret_key.encode("utf-8")).digest()


def verify_credentials(username: str, password: str, settings: Settings) -> bool:
    """Constant-time check against configured username and scrypt/plain password."""
    user_ok = hmac.compare_digest(username.strip(), settings.admin_username)
    pass_ok = verify_password(password, settings)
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


def verify_agent_scope(required_scope: str) -> Callable[..., dict[str, str]]:
    """Dependency enforcing either admin JWT or an X-MI9-Key token with required scope."""

    def _dependency(
        request: Request,
        x_mi9_key: Optional[str] = Header(default=None, alias="X-MI9-Key"),
        mi9_session: Optional[str] = Cookie(default=None, alias=COOKIE_NAME),
        authorization: Optional[str] = Header(default=None),
        settings: Settings = Depends(get_settings),
    ) -> dict[str, str]:
        ip = request.client.host if request.client else ""
        if x_mi9_key:
            raw = x_mi9_key.strip()
            # 1. Check revocable scoped token in SQLite
            tok = db.find_active_agent_token(hash_agent_token(raw))
            if tok is not None:
                scopes: list[str] = tok["scopes"]
                if required_scope in scopes or "*" in scopes:
                    return {
                        "actor": tok["name"],
                        "actor_type": "agent_token",
                        "token_id": tok["id"],
                        "ip": ip,
                    }
                db.record_audit(
                    tok["name"],
                    "agent_token",
                    "scope_denied",
                    required_scope,
                    "denied",
                    ip,
                    {"token_id": tok["id"], "scopes": scopes},
                )
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Token privo dello scope richiesto: {required_scope}",
                )

            # 2. Fallback bootstrap AGENT_API_KEY (unless production rejects default)
            if settings.agent_api_key and hmac.compare_digest(raw, settings.agent_api_key):
                return {
                    "actor": "bootstrap-agent-key",
                    "actor_type": "agent_key",
                    "token_id": "env",
                    "ip": ip,
                }

            db.record_audit("unknown", "agent_token", "auth_failed", required_scope, "denied", ip)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Chiave X-MI9-Key non valida o revocata",
            )

        user = get_current_user(mi9_session, authorization, settings)
        return {"actor": user, "actor_type": "admin", "token_id": "jwt", "ip": ip}

    return _dependency


def verify_ws_auth(websocket: WebSocket, settings: Settings) -> Optional[str]:
    """Validate WebSocket via HttpOnly cookie or single-use short-lived ?ticket= (never JWT in URL)."""
    cookie_token = websocket.cookies.get(COOKIE_NAME)
    if cookie_token:
        user = decode_access_token(cookie_token, settings)
        if user:
            return user
    ticket = websocket.query_params.get("ticket")
    if ticket:
        return ws_ticket_store.consume(ticket)
    return None
