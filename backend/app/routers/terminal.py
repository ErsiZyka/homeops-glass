"""Authenticated WebSocket terminal endpoint."""

from fastapi import APIRouter, WebSocket, status

from app.auth import verify_ws_auth
from app.config import get_settings
from app.services import terminal_service

router = APIRouter(tags=["terminal"])


@router.websocket("/ws/terminal")
async def terminal_ws(websocket: WebSocket) -> None:
    user = verify_ws_auth(websocket, get_settings())
    if not user:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    await websocket.accept()
    await terminal_service.handle_terminal_ws(websocket)
