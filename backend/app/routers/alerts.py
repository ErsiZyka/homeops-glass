"""Alert & notification center routes."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.auth import verify_agent_scope
from app.services import alerts_service

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


@router.get("")
def get_alerts(
    include_ack: bool = Query(default=False),
    _: dict[str, str] = Depends(verify_agent_scope("server:read")),
) -> dict[str, Any]:
    return {"alerts": alerts_service.list_alerts(include_ack=include_ack)}


@router.post("/evaluate")
def run_evaluation(_: dict[str, str] = Depends(verify_agent_scope("server:read"))) -> dict[str, Any]:
    created = alerts_service.evaluate_system_alerts()
    return {"evaluated": True, "triggered": created, "alerts": alerts_service.list_alerts()}


@router.post("/{alert_id}/ack")
def ack_alert(
    alert_id: str,
    _: dict[str, str] = Depends(verify_agent_scope("server:read")),
) -> dict[str, bool]:
    if not alerts_service.acknowledge_alert(alert_id):
        raise HTTPException(status_code=404, detail="Alert non trovato")
    return {"acknowledged": True}
