"""Alert & notification center routes with read/write scope isolation."""

from typing import Any

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Query, Request, status

from app.auth import COOKIE_NAME, get_current_user, verify_agent_scope
from app.config import Settings, get_settings
from app.db import db
from app.security import agent_auth_rate_limiter, hash_agent_token
from app.services import alerts_service

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


def _verify_alerts_read(
    request: Request,
    x_mi9_key: str | None = Header(default=None, alias="X-MI9-Key"),
    mi9_session: str | None = Cookie(default=None, alias=COOKIE_NAME),
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Allow reading alerts with either alerts:read or server:read scope."""
    if x_mi9_key:
        ip = request.client.host if request.client else ""
        agent_auth_rate_limiter.check(ip or "agent")
        raw = x_mi9_key.strip()
        tok = db.find_active_agent_token(hash_agent_token(raw))
        if tok is not None:
            agent_auth_rate_limiter.reset(ip or "agent")
            scopes: list[str] = tok["scopes"]
            if "alerts:read" in scopes or "server:read" in scopes:
                return {"actor": tok["name"], "actor_type": "agent_token"}
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Token privo dello scope richiesto (alerts:read o server:read)",
            )
    return verify_agent_scope("server:read")(request, x_mi9_key, mi9_session, authorization, settings)


@router.get("")
def get_alerts(
    include_ack: bool = Query(default=False),
    _: dict[str, Any] = Depends(_verify_alerts_read),
) -> dict[str, Any]:
    return {"alerts": alerts_service.list_alerts(include_ack=include_ack)}


@router.post("/evaluate")
def run_evaluation(_: dict[str, Any] = Depends(verify_agent_scope("alerts:write"))) -> dict[str, Any]:
    created = alerts_service.evaluate_system_alerts()
    return {"evaluated": True, "triggered": created, "alerts": alerts_service.list_alerts()}


@router.post("/{alert_id}/ack")
def ack_alert(
    alert_id: str,
    _: dict[str, Any] = Depends(verify_agent_scope("alerts:write")),
) -> dict[str, bool]:
    if not alerts_service.acknowledge_alert(alert_id):
        raise HTTPException(status_code=404, detail="Alert non trovato")
    return {"acknowledged": True}
