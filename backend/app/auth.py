"""JWT authentication with revocation, scoped revocable agent tokens, step-up auth, and WS auth."""

from __future__ import annotations

import hashlib
import hmac
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

import jwt
from fastapi import Cookie, Depends, Header, HTTPException, Request, WebSocket, status

from app.config import Settings, get_settings
from app.db import db
from app.security import (
    agent_auth_rate_limiter,
    hash_agent_token,
    parse_step_up_token,
    sign_step_up_payload,
    verify_password,
    ws_ticket_store,
)

COOKIE_NAME = "mi9_session"
CSRF_COOKIE_NAME = "mi9_csrf"
ALGORITHM = "HS256"
TOKEN_TTL_HOURS = 8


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
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=TOKEN_TTL_HOURS)).timestamp()),
    }
    return jwt.encode(payload, _derive_signing_key(settings), algorithm=ALGORITHM)


def decode_access_token_payload(token: str, settings: Settings) -> dict[str, Any] | None:
    try:
        payload = jwt.decode(
            token, _derive_signing_key(settings), algorithms=[ALGORITHM]
        )
        subject = payload.get("sub")
        jti = payload.get("jti", "")
        if not isinstance(subject, str) or not subject:
            return None
        if jti and db.is_jwt_revoked(str(jti)):
            return None
        return payload
    except jwt.PyJWTError:
        return None


def decode_access_token(token: str, settings: Settings) -> Optional[str]:
    payload = decode_access_token_payload(token, settings)
    if not payload:
        return None
    return str(payload["sub"])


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
    """Validate non-revoked JWT from HttpOnly cookie or Authorization header."""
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
            detail="Sessione non valida, revocata o scaduta",
        )
    return username


def _match_slug_pattern(slug: str, allowed_patterns: list[str]) -> bool:
    if not allowed_patterns:
        return True
    clean = slug.strip().lower()
    for pat in allowed_patterns:
        p = pat.strip().lower()
        if not p:
            continue
        if p.endswith("*"):
            if clean.startswith(p[:-1]):
                return True
        elif clean == p:
            return True
    return False


def enforce_agent_slug_access(caller: dict[str, Any], slug: str) -> None:
    if caller.get("actor_type") != "agent_token":
        return
    allowed = caller.get("allowed_slugs") or []
    if allowed and not _match_slug_pattern(slug, allowed):
        db.record_audit(
            str(caller.get("actor", "agent")),
            "agent_token",
            "slug_denied",
            slug,
            "denied",
            str(caller.get("ip", "")),
            {"allowed_slugs": allowed},
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Token non autorizzato per il progetto '{slug}'",
        )


def verify_agent_scope(required_scope: str) -> Callable[..., dict[str, Any]]:
    """Dependency enforcing either admin JWT or an X-MI9-Key token with required scope."""

    def _dependency(
        request: Request,
        x_mi9_key: Optional[str] = Header(default=None, alias="X-MI9-Key"),
        mi9_session: Optional[str] = Cookie(default=None, alias=COOKIE_NAME),
        authorization: Optional[str] = Header(default=None),
        settings: Settings = Depends(get_settings),
    ) -> dict[str, Any]:
        ip = request.client.host if request.client else ""
        if x_mi9_key:
            agent_auth_rate_limiter.check(ip or "agent")
            raw = x_mi9_key.strip()
            tok = db.find_active_agent_token(hash_agent_token(raw))
            if tok is not None:
                agent_auth_rate_limiter.reset(ip or "agent")
                scopes: list[str] = tok["scopes"]
                if required_scope in scopes:
                    return {
                        "actor": tok["name"],
                        "actor_type": "agent_token",
                        "token_id": tok["id"],
                        "allowed_slugs": tok.get("allowed_slugs", []),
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

            if (
                settings.enable_bootstrap_agent_key
                and settings.agent_api_key
                and hmac.compare_digest(raw, settings.agent_api_key)
            ):
                agent_auth_rate_limiter.reset(ip or "agent")
                return {
                    "actor": "bootstrap-agent-key",
                    "actor_type": "agent_key",
                    "token_id": "env",
                    "allowed_slugs": [],
                    "ip": ip,
                }

            agent_auth_rate_limiter.record_failure(ip or "agent")
            db.record_audit("unknown", "agent_token", "auth_failed", required_scope, "denied", ip)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Chiave X-MI9-Key non valida o revocata",
            )

        user = get_current_user(mi9_session, authorization, settings)
        return {"actor": user, "actor_type": "admin", "token_id": "jwt", "allowed_slugs": [], "ip": ip}

    return _dependency


def issue_step_up_token(
    username: str, action: str, resource: str, settings: Settings, ttl_seconds: int = 90
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    exp_dt = now + timedelta(seconds=ttl_seconds)
    jti = uuid.uuid4().hex
    clean_action = action.strip()
    clean_resource = resource.strip()
    exp_iso = exp_dt.isoformat(timespec="seconds")
    db.store_step_up_token(jti, username, clean_action, clean_resource, exp_iso)
    token = sign_step_up_payload(
        {
            "jti": jti,
            "sub": username,
            "action": clean_action,
            "resource": clean_resource,
            "exp": int(exp_dt.timestamp()),
        },
        settings,
    )
    return {"step_up_token": token, "expires_at": exp_iso, "ttl_seconds": ttl_seconds}


def require_step_up(
    action: str,
    resource_extractor: Callable[[Request], str] | None = None,
) -> Callable[..., str]:
    """Enforce server-side single-use step-up authorization bound to user, action, and resource."""

    def _dependency(
        request: Request,
        x_mi9_stepup: Optional[str] = Header(default=None, alias="X-MI9-StepUp-Token"),
        user: str = Depends(get_current_user),
        settings: Settings = Depends(get_settings),
    ) -> str:
        ip = request.client.host if request.client else ""
        if not x_mi9_stepup:
            db.record_audit(user, "admin", f"step_up_missing:{action}", request.url.path, "denied", ip)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Operazione distruttiva: conferma password richiesta (X-MI9-StepUp-Token mancante).",
            )
        parsed = parse_step_up_token(x_mi9_stepup.strip(), settings)
        if not parsed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Token step-up non valido o firma alterata.",
            )
        exp_ts = int(parsed.get("exp") or 0)
        if exp_ts < int(datetime.now(timezone.utc).timestamp()):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Token step-up scaduto: reinserisci la password.",
            )
        expected_resource = resource_extractor(request) if resource_extractor else "*"
        if (
            parsed.get("sub") != user
            or parsed.get("action") != action
            or (expected_resource != "*" and parsed.get("resource") != expected_resource)
        ):
            db.record_audit(user, "admin", f"step_up_mismatch:{action}", expected_resource, "denied", ip)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Token step-up non valido per questa azione o risorsa.",
            )
        jti = str(parsed.get("jti") or "")
        if not db.consume_step_up_token(jti, user, action, str(parsed.get("resource") or "")):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Token step-up già utilizzato o non valido.",
            )
        return user

    return _dependency


def _is_ws_origin_allowed(websocket: WebSocket, settings: Settings) -> bool:
    origin = (websocket.headers.get("origin") or "").strip().rstrip("/")
    if not origin:
        # Non-browser clients (tests / CLI) may omit Origin; browsers always send Origin
        return True
    allowed = {o.rstrip("/") for o in settings.cors_origin_list}
    host = (websocket.headers.get("host") or "").strip()
    if host:
        allowed.add(f"http://{host}")
        allowed.add(f"https://{host}")
    return origin in allowed


def verify_ws_auth(
    websocket: WebSocket, settings: Settings, expected_scope: str = ""
) -> Optional[str]:
    """Validate WebSocket Origin + single-use scoped ticket (or verified same-origin cookie for telemetry)."""
    if not _is_ws_origin_allowed(websocket, settings):
        return None
    origin = (websocket.headers.get("origin") or "").strip()
    client_ip = websocket.client.host if websocket.client else ""
    ticket = websocket.query_params.get("ticket")
    if ticket:
        return ws_ticket_store.consume(
            ticket, expected_scope=expected_scope, client_ip=client_ip, origin=origin
        )
    # Require explicit ticket on interactive terminal WebSocket
    if expected_scope == "terminal":
        return None
    cookie_token = websocket.cookies.get(COOKIE_NAME)
    if cookie_token:
        return decode_access_token(cookie_token, settings)
    return None
