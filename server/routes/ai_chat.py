"""Role-isolated AI Chatbot and Admin AI Settings routes."""

import os
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from server.auth import get_current_user, require_admin
from server.database import get_db
from server.services.ai_assistant_service import ask_ai_assistant, get_or_create_ai_config

router = APIRouter(tags=["ai-assistant"])


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)


class AISettingsUpdate(BaseModel):
    enabled: Optional[bool] = None
    model_name: Optional[str] = None
    api_key: Optional[str] = None


@router.post("/api/ai/chat")
async def ai_chat(
    body: ChatRequest,
    user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Role-isolated AI chatbot endpoint.
    Requires authenticated Viewer or Admin; never trusts client-supplied role.
    """
    from server.app import get_current_dashboard_state

    state = get_current_dashboard_state().model_dump(mode="json")
    role = user.get("role", "user")
    return ask_ai_assistant(body.message, role=role, state_dict=state, db=db)


@router.get("/api/admin/ai-settings")
async def get_ai_settings(admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    cfg = get_or_create_ai_config(db)
    has_key = bool((cfg.api_key or "").strip() or os.getenv("GEMINI_API_KEY", "").strip())
    return {
        "enabled": bool(cfg.enabled),
        "model_name": cfg.model_name,
        "has_api_key": has_key,
    }


@router.post("/api/admin/ai-settings")
async def update_ai_settings(
    body: AISettingsUpdate,
    admin: dict = Depends(require_admin),
    db: Session = Depends(get_db),
):
    cfg = get_or_create_ai_config(db)
    if body.enabled is not None:
        cfg.enabled = body.enabled
    if body.model_name:
        cfg.model_name = body.model_name.strip()
    if body.api_key is not None and body.api_key.strip():
        cfg.api_key = body.api_key.strip()
    db.commit()
    has_key = bool((cfg.api_key or "").strip() or os.getenv("GEMINI_API_KEY", "").strip())
    return {
        "enabled": bool(cfg.enabled),
        "model_name": cfg.model_name,
        "has_api_key": has_key,
    }
