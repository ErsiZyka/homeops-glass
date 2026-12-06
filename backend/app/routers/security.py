"""Admin security routes: revocable scoped agent tokens (with step-up revoke) and audit logs."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.auth import get_current_user, require_step_up
from app.db import db
from app.security import ALL_AGENT_SCOPES, generate_agent_token

router = APIRouter(prefix="/api/security", tags=["security"])


class CreateTokenRequest(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    scopes: list[str] = Field(min_length=1)
    allowed_slugs: list[str] = Field(default_factory=list)
    expires_at: str | None = None


@router.get("/scopes")
def list_scopes(_: str = Depends(get_current_user)) -> dict[str, list[str]]:
    return {"scopes": ALL_AGENT_SCOPES}


@router.get("/tokens")
def list_tokens(_: str = Depends(get_current_user)) -> dict[str, Any]:
    return {"tokens": db.list_agent_tokens()}


@router.post("/tokens")
def create_token(
    payload: CreateTokenRequest,
    request: Request,
    user: str = Depends(get_current_user),
) -> dict[str, Any]:
    invalid = [s for s in payload.scopes if s not in ALL_AGENT_SCOPES]
    if invalid:
        raise HTTPException(
            status_code=400,
            detail=f"Scope non validi o wildcard '*' vietato: {invalid}",
        )
    raw, tok_hash, prefix = generate_agent_token()
    meta = db.create_agent_token(
        payload.name.strip(),
        tok_hash,
        prefix,
        payload.scopes,
        payload.expires_at,
        allowed_slugs=payload.allowed_slugs,
    )
    db.record_audit(
        user,
        "admin",
        "token_create",
        meta["name"],
        "ok",
        request.client.host if request.client else "",
        {"scopes": payload.scopes, "allowed_slugs": payload.allowed_slugs, "token_id": meta["id"]},
    )
    return {"token": raw, "meta": meta}


@router.delete(
    "/tokens/{token_id}",
    dependencies=[
        Depends(require_step_up("token_revoke", lambda r: r.path_params.get("token_id", "*")))
    ],
)
def revoke_token(
    token_id: str,
    request: Request,
    user: str = Depends(get_current_user),
) -> dict[str, bool]:
    if not db.revoke_agent_token(token_id):
        raise HTTPException(status_code=404, detail="Token non trovato")
    db.record_audit(
        user, "admin", "token_revoke", token_id, "ok", request.client.host if request.client else ""
    )
    return {"revoked": True}


@router.get("/audit")
def list_audit(
    limit: int = Query(default=100, ge=10, le=500),
    actor: str = Query(default=""),
    action: str = Query(default=""),
    _: str = Depends(get_current_user),
) -> dict[str, Any]:
    return {"logs": db.list_audit_logs(limit=limit, actor=actor, action=action)}
