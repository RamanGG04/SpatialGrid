"""Role-isolated Gemini AI & Offline Fallback Assistant for SpatialGrid."""

from __future__ import annotations

import os
import re
from typing import Any

import requests
from sqlalchemy.orm import Session

from server.database import AIConfig
from server.services.automation_service import get_or_create_automation_config
from server.services.email_service import get_or_create_email_config

# Strictly blocked keywords for Viewer ("user") role to prevent any privilege/info leakage
VIEWER_BLOCKED_PATTERNS = [
    r"\badmin\b",
    r"\bpassword\b",
    r"\buser\s*management\b",
    r"\bdelete\s*user\b",
    r"\bpromote\b",
    r"\bdemote\b",
    r"\bsmtp\b",
    r"\bapp\s*password\b",
    r"\bapi\s*key\b",
    r"\bbackup\b",
    r"\bcalibrat",
    r"\bcrowd[\s_-]*guard\b",
    r"\bcleaning[\s_-]*trigger\b",
    r"\bnight[\s_-]*watch\b",
    r"\bsafety[\s_-]*check\b",
    r"\btriangulat",
    r"\bthreshold\b",
    r"\bsecurity\s*mode\b",
    r"\bclear\s*(data|logs)\b",
    r"\bsimulator\b",
    r"/admin",
    r"/crowd-guard",
    r"/cleaning-trigger",
    r"/night-watch",
    r"/safety-check",
    r"/triangulation",
]

VIEWER_SYSTEM_PROMPT = (
    "You are the SpatialGrid Viewer Assistant. Answer concisely and helpfully about "
    "live room occupancy, zone activity heatmaps, PDF heatmap export, historical analytics, "
    "and general Wi-Fi RSSI occupancy concepts. "
    "STRICT SECURITY RULE: The current user is a VIEWER (read-only). You must NEVER reveal, "
    "explain, or assist with Admin-only pages, Admin controls, calibration, user management, "
    "passwords, email/SMTP settings, API keys, or security-mode toggles. If asked about any "
    "admin feature or access, politely refuse."
)

ADMIN_SYSTEM_PROMPT = (
    "You are the SpatialGrid Admin Assistant. Answer concisely and technically to help the "
    "Administrator interpret live Wi-Fi RSSI telemetry, zone occupancy, 2D KDE heatmaps, "
    "Crowd Guard, Cleaning Trigger, Night Watch, Safety Check Timer, Multi-BSSID Triangulation, "
    "calibration, and email alert status. Never output raw passwords or raw API keys."
)


def get_or_create_ai_config(db: Session) -> AIConfig:
    cfg = db.query(AIConfig).first()
    if not cfg:
        cfg = AIConfig(
            enabled=True,
            model_name="gemini-flash-lite-latest",
            api_key=os.getenv("GEMINI_API_KEY", ""),
        )
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    elif cfg.model_name in ("gemini-2.0-flash", "gemini-2.5-flash", "gemini-3.8-flash"):
        cfg.model_name = "gemini-flash-lite-latest"
        db.commit()
    return cfg


def is_viewer_blocked_query(message: str) -> bool:
    """Return True if a Viewer query attempts to probe Admin features/access."""
    lower = message.lower()
    return any(re.search(pat, lower) for pat in VIEWER_BLOCKED_PATTERNS)


def _build_viewer_context(state_dict: dict[str, Any]) -> str:
    zones = state_dict.get("zones", [])
    total_occ = state_dict.get("total_occupancy", 0)
    any_occ = any(z.get("presence") for z in zones)
    online = sum(1 for z in zones for n in z.get("nodes", []) if n.get("online"))
    total_nodes = sum(len(z.get("nodes", [])) for z in zones)
    forecast = state_dict.get("forecast", {})
    zone_lines = ", ".join(
        f"{z.get('zone_id')}: {'Occupied' if z.get('presence') else 'Empty'} ({z.get('estimated_count', 0)} people)"
        for z in zones
    )
    return (
        f"Room Status: {'Occupied' if any_occ else 'Empty'} | "
        f"Total Occupancy: {total_occ} | Sensors Online: {online}/{total_nodes} | "
        f"Forecast Trend: {forecast.get('trend', 'stable')} | Zones: [{zone_lines}]"
    )


def _build_admin_context(state_dict: dict[str, Any], db: Session) -> str:
    base = _build_viewer_context(state_dict)
    auto_cfg = get_or_create_automation_config(db)
    email_cfg = get_or_create_email_config(db)
    return (
        f"{base}\n"
        f"Security Armed: {state_dict.get('armed', False)} | "
        f"Active Anomalies: {len(state_dict.get('active_anomalies', []))} | "
        f"Automations: CrowdGuard={auto_cfg.crowd_guard_enabled}, "
        f"Cleaning={auto_cfg.cleaning_enabled}, NightWatch={auto_cfg.night_watch_enabled}, "
        f"SafetyCheck={auto_cfg.safety_enabled} | "
        f"AutoEmail={email_cfg.enabled} (interval={email_cfg.interval_minutes}m)"
    )


def _offline_fallback(role: str, message: str, state_dict: dict[str, Any], db: Session) -> str:
    zones = state_dict.get("zones", [])
    total_occ = state_dict.get("total_occupancy", 0)
    any_occ = any(z.get("presence") for z in zones)
    if role == "admin":
        ctx = _build_admin_context(state_dict, db)
        return f"[Offline Assistant — Admin] Current snapshot: {ctx}"
    return (
        f"[Offline Assistant — Viewer] The room is currently "
        f"{'Occupied' if any_occ else 'Empty'} with {total_occ} estimated occupant(s). "
        f"You can view live heatmaps on Command Center or download the color PDF heatmap."
    )


def ask_ai_assistant(
    message: str,
    role: str,
    state_dict: dict[str, Any],
    db: Session,
) -> dict[str, Any]:
    """
    Answer a user/admin query using Gemini API with strict server-side role isolation.
    Falls back gracefully to a role-isolated offline responder if no internet/key.
    """
    clean_msg = (message or "").strip()
    if not clean_msg:
        return {"reply": "Please enter a question.", "role": role, "source": "validation"}

    # Strict Viewer guard BEFORE any LLM call or context build
    if role != "admin":
        if is_viewer_blocked_query(clean_msg):
            return {
                "reply": (
                    "Access restricted: Admin controls, settings, and security configurations "
                    "are only available to Administrators. As a Viewer, I can help with live "
                    "room occupancy, 2D heatmaps, PDF export, and analytics."
                ),
                "role": "user",
                "source": "rbac_guard",
            }
        sys_prompt = VIEWER_SYSTEM_PROMPT
        context_str = _build_viewer_context(state_dict)
    else:
        sys_prompt = ADMIN_SYSTEM_PROMPT
        context_str = _build_admin_context(state_dict, db)

    cfg = get_or_create_ai_config(db)
    api_key = (cfg.api_key or os.getenv("GEMINI_API_KEY", "")).strip()

    if not cfg.enabled or not api_key:
        return {
            "reply": _offline_fallback(role, clean_msg, state_dict, db),
            "role": role,
            "source": "offline_fallback",
        }

    models_to_try = [cfg.model_name]
    for fallback_m in ("gemini-flash-lite-latest", "gemini-flash-latest"):
        if fallback_m not in models_to_try:
            models_to_try.append(fallback_m)

    payload = {
        "systemInstruction": {"parts": [{"text": sys_prompt}]},
        "contents": [
            {
                "role": "user",
                "parts": [{"text": f"Live Telemetry Context:\n{context_str}\n\nUser Question: {clean_msg}"}],
            }
        ],
        "generationConfig": {"temperature": 0.3, "maxOutputTokens": 300},
    }

    for model in models_to_try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        try:
            resp = requests.post(url, json=payload, timeout=12)
            if resp.status_code == 200:
                data = resp.json()
                candidates = data.get("candidates", [])
                if candidates:
                    parts = candidates[0].get("content", {}).get("parts", [])
                    text = "".join(p.get("text", "") for p in parts).strip()
                    if text:
                        return {"reply": text, "role": role, "source": "gemini"}
        except Exception:
            continue

    return {
        "reply": _offline_fallback(role, clean_msg, state_dict, db),
        "role": role,
        "source": "offline_fallback",
    }
