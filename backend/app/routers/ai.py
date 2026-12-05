"""Local AI (Ollama) routes."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import get_current_user
from app.services import ai_service

router = APIRouter(prefix="/api/ai", tags=["ai"])


class ModelActionRequest(BaseModel):
    model: str = Field(min_length=1, max_length=120)


class PromptTestRequest(BaseModel):
    model: str = Field(min_length=1, max_length=120)
    prompt: str = Field(min_length=1, max_length=2000)


@router.get("/status")
async def ai_status(_: str = Depends(get_current_user)) -> dict[str, Any]:
    return await ai_service.get_ai_status()


@router.post("/unload")
async def unload_model(
    payload: ModelActionRequest,
    _: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return await ai_service.unload_model(payload.model)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/test")
async def test_prompt(
    payload: PromptTestRequest,
    _: str = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return await ai_service.test_prompt(payload.model, payload.prompt)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
