"""Hardware telemetry, MI9 specifications, checklist, and cached live WebSocket stream."""

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel

from app.auth import get_current_user, verify_ws_auth
from app.config import get_settings
from app.services import system_monitor

router = APIRouter(tags=["system"])


class ChecklistUpdateRequest(BaseModel):
    verified: bool
    notes: str = ""


@router.get("/api/system/overview")
def system_overview(_: str = Depends(get_current_user)) -> dict[str, Any]:
    return system_monitor.get_system_snapshot()


@router.get("/api/system/history")
def system_history(_: str = Depends(get_current_user)) -> dict[str, Any]:
    return {"points": system_monitor.get_telemetry_history()}


@router.get("/api/system/specs")
def system_specs(_: str = Depends(get_current_user)) -> dict[str, Any]:
    return system_monitor.get_hardware_specs()


@router.put("/api/system/specs/checklist/{item_id}")
def update_checklist(
    item_id: str,
    payload: ChecklistUpdateRequest,
    _: str = Depends(get_current_user),
) -> dict[str, Any]:
    updated = system_monitor.update_checklist_item(item_id, payload.verified, payload.notes)
    if updated is None:
        raise HTTPException(status_code=404, detail="Voce checklist non trovata")
    return updated


@router.websocket("/ws/telemetry")
async def telemetry_ws(websocket: WebSocket) -> None:
    user = verify_ws_auth(websocket, get_settings(), expected_scope="telemetry")
    if not user:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    await websocket.accept()
    try:
        while True:
            snapshot = await asyncio.to_thread(system_monitor.get_system_snapshot)
            await websocket.send_json(snapshot)
            await asyncio.sleep(2.5)
    except WebSocketDisconnect:
        return
