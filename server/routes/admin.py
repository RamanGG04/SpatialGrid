"""Admin routes: calibration, security mode, export, clear."""

import csv
import io
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Body
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any
from sqlalchemy.orm import Session

from server.database import get_db, Telemetry, OccupancyLog, AnomalyLog
from server.auth import require_admin
from server.config import DEFAULT_ZONES

router = APIRouter(tags=["admin"])


class ThresholdConfig(BaseModel):
    attenuation_drop_threshold: float = Field(default=-1.5, ge=-20.0, le=0.0)
    rolling_std_threshold: float = Field(default=1.2, ge=0.1, le=15.0)


_rf_thresholds = ThresholdConfig()


def get_rf_thresholds() -> ThresholdConfig:
    return _rf_thresholds


# ── In-memory state (shared with app.py via late import) ──────────

def _get_app_state():
    from server.app import signal_buffers, armed_mode, baseline_rssi
    return signal_buffers, armed_mode, baseline_rssi


# ── Calibrate ──────────────────────────────────────────────────────

@router.post("/api/admin/calibrate")
@router.post("/api/calibration/reset")
async def calibrate(admin: dict = Depends(require_admin)):
    """
    Calibrate empty-room RSSI baselines from current steady-state readings,
    then clear sliding window buffers so occupancy resets cleanly.
    """
    import numpy as np
    from server import signal_processing

    buffers, _, baseline_map = _get_app_state()
    calibrated = {}
    for zone_id in list(buffers.keys()):
        samples = [float(s["rssi"]) for s in buffers[zone_id]]
        if samples:
            med = float(np.median(samples))
            signal_processing.set_zone_baseline(zone_id, med)
            baseline_map[zone_id] = med
            calibrated[zone_id] = round(med, 2)
        buffers[zone_id].clear()
    return {"status": "calibrated", "zones_reset": list(buffers.keys()), "baselines": calibrated}


# ── Security Mode Toggle ──────────────────────────────────────────

@router.post("/api/admin/security-mode")
async def toggle_security_mode(
    body: Optional[Dict[str, Any]] = Body(default=None),
    admin: dict = Depends(require_admin),
):
    """Toggle or set the armed/disarmed security mode."""
    import server.app as app_module
    if body and "enabled" in body:
        app_module.armed_mode = bool(body["enabled"])
    else:
        app_module.armed_mode = not app_module.armed_mode
    return {"armed": app_module.armed_mode, "enabled": app_module.armed_mode}


# ── Export ─────────────────────────────────────────────────────────

@router.get("/api/admin/export")
async def export_data(admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    """Export telemetry and occupancy data as a CSV download."""
    output = io.StringIO()
    writer = csv.writer(output)

    # Telemetry section
    writer.writerow(["# Telemetry Data"])
    writer.writerow(["id", "zone_id", "rssi", "std_dev", "timestamp", "node_id"])
    for row in db.query(Telemetry).order_by(Telemetry.timestamp.desc()).limit(10000).all():
        writer.writerow([row.id, row.zone_id, row.rssi, row.std_dev, row.timestamp, row.node_id])

    writer.writerow([])

    # Occupancy section
    writer.writerow(["# Occupancy Logs"])
    writer.writerow(["id", "zone_id", "estimated_count", "presence", "confidence", "timestamp"])
    for row in db.query(OccupancyLog).order_by(OccupancyLog.timestamp.desc()).limit(10000).all():
        writer.writerow([row.id, row.zone_id, row.estimated_count, row.presence, row.confidence, row.timestamp])

    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=spatialgrid_export_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.csv"},
    )


# ── Clear Stale Data ──────────────────────────────────────────────

@router.post("/api/admin/clear")
async def clear_stale_data(admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    """Clear all telemetry and log data."""
    tel_count = db.query(Telemetry).delete()
    occ_count = db.query(OccupancyLog).delete()
    ano_count = db.query(AnomalyLog).delete()
    db.commit()

    # Also clear in-memory buffers
    buffers, _, _ = _get_app_state()
    for zone_id in list(buffers.keys()):
        buffers[zone_id].clear()

    return {
        "status": "cleared",
        "telemetry_deleted": tel_count,
        "occupancy_deleted": occ_count,
        "anomalies_deleted": ano_count,
    }


@router.get("/api/admin/thresholds")
async def read_thresholds():
    """Return current live RF sensitivity thresholds."""
    return _rf_thresholds.model_dump()


@router.post("/api/admin/thresholds")
async def update_thresholds(body: ThresholdConfig, admin: dict = Depends(require_admin)):
    """Update live RF attenuation and rolling std thresholds (Admin only)."""
    global _rf_thresholds
    _rf_thresholds = body
    return {"status": "updated", **_rf_thresholds.model_dump()}


class EmailSettingsUpdate(BaseModel):
    enabled: Optional[bool] = None
    receiver_email: Optional[str] = None
    add_receiver: Optional[str] = None
    interval_minutes: Optional[float] = Field(default=None, ge=0.5, le=1440.0)
    smtp_app_password: Optional[str] = None


@router.get("/api/admin/email-settings")
async def get_email_settings(admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    """Return current periodic email report settings (Admin only)."""
    from server.services.email_service import get_or_create_email_config, serialize_email_config
    cfg = get_or_create_email_config(db)
    return serialize_email_config(cfg)


@router.post("/api/admin/email-settings")
async def update_email_settings(
    body: EmailSettingsUpdate,
    admin: dict = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Update receiver email, saved receiver list, interval (minutes), or Gmail App Password."""
    import json
    from server.services.email_service import get_or_create_email_config, serialize_email_config

    cfg = get_or_create_email_config(db)
    try:
        receivers = json.loads(cfg.saved_receivers or "[]")
    except Exception:
        receivers = ["ramanghadi04@gmail.com"]

    if body.add_receiver:
        new_mail = body.add_receiver.strip()
        if new_mail and new_mail not in receivers:
            receivers.append(new_mail)
        if new_mail:
            cfg.receiver_email = new_mail

    if body.receiver_email:
        sel = body.receiver_email.strip()
        cfg.receiver_email = sel
        if sel not in receivers:
            receivers.append(sel)

    if body.enabled is not None:
        cfg.enabled = body.enabled
    if body.interval_minutes is not None:
        cfg.interval_minutes = float(body.interval_minutes)
    if body.smtp_app_password is not None and body.smtp_app_password.strip():
        cfg.smtp_app_password = body.smtp_app_password.strip()

    cfg.saved_receivers = json.dumps(receivers)
    db.commit()
    db.refresh(cfg)
    return serialize_email_config(cfg)


@router.post("/api/admin/email-test")
async def send_email_now(admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    """Trigger an immediate summary email report (Admin only)."""
    from server.app import get_current_dashboard_state
    from server.services.email_service import send_summary_email
    state = get_current_dashboard_state().model_dump(mode="json")
    return send_summary_email(db, state)
