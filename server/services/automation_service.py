"""Wi-Fi Occupancy Automation Service: Crowd Guard, Cleaning Trigger, Night Watch, Safety Check."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from server.database import AutomationConfig, AutomationEvent
from server.services.email_service import (
    DEFAULT_RECEIVER,
    IST,
    get_or_create_email_config,
    send_custom_email,
)

# In-memory state trackers
_prev_presence: dict[str, bool] = {}
_still_since: dict[str, datetime] = {}
_last_alert_sent: dict[tuple[str, str], datetime] = {}
_safety_flagged: dict[str, bool] = {}


def _load_json(raw: str | None, fallback: Any) -> Any:
    try:
        return json.loads(raw or "")
    except Exception:
        return dict(fallback) if isinstance(fallback, dict) else fallback


def get_or_create_automation_config(db: Session) -> AutomationConfig:
    """Fetch singleton AutomationConfig; all 4 automation toggles default to OFF (False)."""
    cfg = db.query(AutomationConfig).first()
    if not cfg:
        cfg = AutomationConfig(
            crowd_guard_enabled=False,
            cleaning_enabled=False,
            night_watch_enabled=False,
            safety_enabled=False,
            safety_emergency_email=DEFAULT_RECEIVER,
            housekeeping_email=DEFAULT_RECEIVER,
        )
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


def _can_send_email(feature: str, zone_id: str, cooldown_sec: int, now: datetime) -> bool:
    key = (feature, zone_id)
    last = _last_alert_sent.get(key)
    if last is None or (now - last).total_seconds() >= max(10, cooldown_sec):
        _last_alert_sent[key] = now
        return True
    return False


def _log_event(db: Session, feature: str, zone_id: str, severity: str, message: str) -> None:
    db.add(AutomationEvent(
        feature=feature,
        zone_id=zone_id,
        severity=severity,
        message=message,
        acknowledged=False,
        timestamp=datetime.now(timezone.utc),
    ))


def evaluate_automations(
    zones: list[dict[str, Any]],
    db: Session,
) -> dict[str, Any]:
    """Evaluate all 4 Wi-Fi automation rules against live zone states."""
    cfg = get_or_create_automation_config(db)
    email_cfg = get_or_create_email_config(db)
    default_receiver = email_cfg.receiver_email or DEFAULT_RECEIVER

    now = datetime.now(timezone.utc)
    now_ist = now.astimezone(IST)
    cooldown = int(cfg.alert_cooldown_seconds or 120)

    crowd_limits = _load_json(cfg.crowd_limits_json, {"ZONE_A": 2, "ZONE_B": 2, "ZONE_C": 2, "ZONE_D": 2})
    clean_thresh = _load_json(cfg.cleaning_thresholds_json, {"ZONE_A": 5, "ZONE_B": 5, "ZONE_C": 5, "ZONE_D": 5})
    clean_counts = _load_json(cfg.cleaning_counts_json, {"ZONE_A": 0, "ZONE_B": 0, "ZONE_C": 0, "ZONE_D": 0})
    last_cleaned = _load_json(cfg.cleaning_last_cleaned_json, {})

    crowd_zones = []
    cleaning_zones = []
    safety_zones = []
    counts_dirty = False

    for z in zones:
        zid = z["zone_id"]
        occ = int(z.get("estimated_count", 0))
        presence = bool(z.get("presence", False)) or occ >= 1
        std_rssi = float(z.get("std_rssi", 0.0))

        # ── 1. Crowd Limit & Overcrowding Guard ─────────────────────
        limit = int(crowd_limits.get(zid, 2))
        if occ > limit:
            c_status = "Overcrowded"
        elif occ == limit and limit > 0:
            c_status = "Full"
        else:
            c_status = "Safe"

        if cfg.crowd_guard_enabled and occ > limit:
            msg = f"Overcrowding in {zid}: {occ} people (Limit: {limit})"
            if _can_send_email("crowd_guard", zid, cooldown, now):
                _log_event(db, "crowd_guard", zid, "critical", msg)
                send_custom_email(
                    db,
                    default_receiver,
                    f"[SpatialGrid Crowd Guard] {zid} Overcrowded ({occ}/{limit})",
                    f"{msg}\nTime: {now_ist.strftime('%Y-%m-%d %H:%M:%S IST')}",
                )
        crowd_zones.append({
            "zone_id": zid,
            "occupancy": occ,
            "limit": limit,
            "status": c_status,
        })

        # ── 2. Usage-Based Cleaning Trigger ─────────────────────────
        prev_occ = _prev_presence.get(zid, False)
        if cfg.cleaning_enabled and (not prev_occ) and presence:
            clean_counts[zid] = int(clean_counts.get(zid, 0)) + 1
            counts_dirty = True

        _prev_presence[zid] = presence
        c_count = int(clean_counts.get(zid, 0))
        c_th = int(clean_thresh.get(zid, 5))
        needs_cleaning = bool(cfg.cleaning_enabled and c_count >= c_th)

        if needs_cleaning and _can_send_email("cleaning", zid, cooldown, now):
            msg = f"{zid} reached {c_count}/{c_th} occupancy cycles — NEEDS CLEANING"
            _log_event(db, "cleaning", zid, "warning", msg)
            send_custom_email(
                db,
                cfg.housekeeping_email or default_receiver,
                f"[SpatialGrid Housekeeping] {zid} Needs Cleaning",
                f"{msg}\nTime: {now_ist.strftime('%Y-%m-%d %H:%M:%S IST')}",
            )

        cleaning_zones.append({
            "zone_id": zid,
            "uses": c_count,
            "threshold": c_th,
            "needs_cleaning": needs_cleaning,
            "last_cleaned": last_cleaned.get(zid),
        })

        # ── 3. After-Hours Watch & Auto-Email ───────────────────────
        if cfg.night_watch_enabled and occ >= 1:
            in_open_hours = cfg.night_open_hour <= now_ist.hour < cfg.night_close_hour
            # Trigger when outside open hours OR if open == close (24/7 watch mode)
            outside_hours = (not in_open_hours) or (cfg.night_open_hour == cfg.night_close_hour)
            if outside_hours:
                alert_msg = f"After-hours occupancy in {zid}: {occ} person(s) at {now_ist.strftime('%I:%M:%S %p IST')}"
                cfg.night_alert_active = True
                cfg.night_alert_message = alert_msg
                counts_dirty = True
                if _can_send_email("night_watch", zid, cooldown, now):
                    _log_event(db, "night_watch", zid, "critical", alert_msg)
                    send_custom_email(
                        db,
                        default_receiver,
                        f"[SpatialGrid NIGHT WATCH] Intrusion in {zid}",
                        alert_msg,
                    )

        # ── 4. Stillness / Safety Check Timer ───────────────────────
        if cfg.safety_enabled and presence and std_rssi <= float(cfg.safety_flat_std_threshold or 0.8):
            if zid not in _still_since:
                _still_since[zid] = now
            still_sec = (now - _still_since[zid]).total_seconds()
            limit_sec = float(cfg.safety_minutes or 2.0) * 60.0
            wellness_needed = still_sec >= limit_sec
            if wellness_needed:
                _safety_flagged[zid] = True
                if _can_send_email("safety_check", zid, cooldown, now):
                    msg = f"WELLNESS CHECK NEEDED in {zid}: stillness for {int(still_sec)}s (std={std_rssi:.2f})"
                    _log_event(db, "safety_check", zid, "critical", msg)
                    send_custom_email(
                        db,
                        cfg.safety_emergency_email or default_receiver,
                        f"[SpatialGrid SAFETY CHECK] {zid} Wellness Check Needed",
                        f"{msg}\nTime: {now_ist.strftime('%Y-%m-%d %H:%M:%S IST')}",
                    )
        else:
            _still_since.pop(zid, None)
            _safety_flagged[zid] = False
            still_sec = 0.0
            wellness_needed = False

        safety_zones.append({
            "zone_id": zid,
            "occupied": presence,
            "std_rssi": round(std_rssi, 2),
            "still_seconds": round(still_sec, 1),
            "threshold_seconds": round(float(cfg.safety_minutes or 2.0) * 60.0, 1),
            "wellness_check_needed": wellness_needed,
        })

    if counts_dirty:
        cfg.cleaning_counts_json = json.dumps(clean_counts)
    db.commit()

    recent_events = [
        {
            "id": e.id,
            "feature": e.feature,
            "zone_id": e.zone_id,
            "severity": e.severity,
            "message": e.message,
            "acknowledged": e.acknowledged,
            "timestamp": e.timestamp.isoformat() if e.timestamp else None,
        }
        for e in db.query(AutomationEvent).order_by(AutomationEvent.timestamp.desc()).limit(25).all()
    ]

    return {
        "config": {
            "crowd_guard_enabled": bool(cfg.crowd_guard_enabled),
            "crowd_limits": crowd_limits,
            "cleaning_enabled": bool(cfg.cleaning_enabled),
            "cleaning_thresholds": clean_thresh,
            "night_watch_enabled": bool(cfg.night_watch_enabled),
            "night_open_hour": int(cfg.night_open_hour),
            "night_close_hour": int(cfg.night_close_hour),
            "night_alert_active": bool(cfg.night_alert_active),
            "night_alert_message": cfg.night_alert_message or "",
            "safety_enabled": bool(cfg.safety_enabled),
            "safety_minutes": float(cfg.safety_minutes),
            "safety_emergency_email": cfg.safety_emergency_email,
            "safety_flat_std_threshold": float(cfg.safety_flat_std_threshold),
            "housekeeping_email": cfg.housekeeping_email,
            "alert_cooldown_seconds": int(cfg.alert_cooldown_seconds),
        },
        "crowd_zones": crowd_zones,
        "cleaning_zones": cleaning_zones,
        "safety_zones": safety_zones,
        "recent_events": recent_events,
    }


def mark_zone_cleaned(db: Session, zone_id: str) -> dict[str, Any]:
    """Reset usage counter for a zone to 0 and record cleaned timestamp."""
    cfg = get_or_create_automation_config(db)
    counts = _load_json(cfg.cleaning_counts_json, {})
    cleaned = _load_json(cfg.cleaning_last_cleaned_json, {})
    counts[zone_id] = 0
    ts = datetime.now(IST).strftime("%Y-%m-%d %I:%M:%S %p IST")
    cleaned[zone_id] = ts
    cfg.cleaning_counts_json = json.dumps(counts)
    cfg.cleaning_last_cleaned_json = json.dumps(cleaned)
    _log_event(db, "cleaning", zone_id, "info", f"{zone_id} marked cleaned at {ts}")
    db.commit()
    return {"status": "cleaned", "zone_id": zone_id, "last_cleaned": ts}


def reset_safety_timer(zone_id: str) -> dict[str, Any]:
    """Reset the stillness/safety timer for a zone ('I'm Okay' button)."""
    _still_since.pop(zone_id, None)
    _safety_flagged[zone_id] = False
    return {"status": "reset", "zone_id": zone_id}


def reset_automation_runtime() -> None:
    """Reset in-memory automation trackers (used in tests)."""
    _prev_presence.clear()
    _still_since.clear()
    _last_alert_sent.clear()
    _safety_flagged.clear()
