"""Admin-only Wi-Fi Occupancy Automation pages, User Management, Password Change, and DB Backup."""

import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from server.auth import decode_token, hash_password, require_admin, verify_password
from server.database import (
    AnomalyLog,
    AutomationEvent,
    OccupancyLog,
    SecurityIncident,
    Telemetry,
    User,
    get_db,
)
from server.services.automation_service import (
    evaluate_automations,
    get_or_create_automation_config,
    mark_zone_cleaned,
    reset_safety_timer,
)
from server.services.email_service import get_or_create_email_config, serialize_email_config

router = APIRouter(tags=["admin-automations"])


def _require_admin_page(request: Request) -> dict:
    """Strictly require an authenticated admin cookie/header for admin HTML pages."""
    token = request.cookies.get("access_token")
    if not token:
        auth_hdr = request.headers.get("Authorization", "")
        if auth_hdr.lower().startswith("bearer "):
            token = auth_hdr.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")

    user = decode_token(token)
    if user.get("role") != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin privileges required")
    return user


# ── Admin-Only HTML Pages ───────────────────────────────────────────

@router.get("/crowd-guard", response_class=HTMLResponse)
async def crowd_guard_page(request: Request, user: dict = Depends(_require_admin_page)):
    from server.app import templates
    return templates.TemplateResponse(
        request=request,
        name="crowd_guard.html",
        context={"username": user.get("sub", "admin"), "user_role": "admin"},
    )


@router.get("/cleaning-trigger", response_class=HTMLResponse)
async def cleaning_trigger_page(request: Request, user: dict = Depends(_require_admin_page)):
    from server.app import templates
    return templates.TemplateResponse(
        request=request,
        name="cleaning_trigger.html",
        context={"username": user.get("sub", "admin"), "user_role": "admin"},
    )


@router.get("/night-watch", response_class=HTMLResponse)
async def night_watch_page(request: Request, user: dict = Depends(_require_admin_page)):
    from server.app import templates
    return templates.TemplateResponse(
        request=request,
        name="night_watch.html",
        context={"username": user.get("sub", "admin"), "user_role": "admin"},
    )


@router.get("/safety-check", response_class=HTMLResponse)
async def safety_check_page(request: Request, user: dict = Depends(_require_admin_page)):
    from server.app import templates
    return templates.TemplateResponse(
        request=request,
        name="safety_check.html",
        context={"username": user.get("sub", "admin"), "user_role": "admin"},
    )


@router.get("/admin", response_class=HTMLResponse)
async def admin_center_page(request: Request, user: dict = Depends(_require_admin_page)):
    from server.app import templates
    return templates.TemplateResponse(
        request=request,
        name="admin_center.html",
        context={"username": user.get("sub", "admin"), "user_role": "admin"},
    )


# ── Automation APIs (Admin Only) ────────────────────────────────────

@router.get("/api/admin/automations/status")
async def automations_status(admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    from server.app import get_current_dashboard_state, node_online, node_zones

    state = get_current_dashboard_state()
    zone_dicts = [z.model_dump() for z in state.zones]
    result = evaluate_automations(zone_dicts, db)
    result["system"] = {
        "total_nodes": len(node_zones),
        "online_nodes": sum(1 for v in node_online.values() if v),
        "telemetry_count": db.query(Telemetry).count(),
        "occupancy_count": db.query(OccupancyLog).count(),
        "anomaly_count": db.query(AnomalyLog).count(),
        "incident_count": db.query(SecurityIncident).count(),
    }
    result["email_config"] = serialize_email_config(get_or_create_email_config(db))
    return result


class CrowdGuardUpdate(BaseModel):
    enabled: Optional[bool] = None
    limits: Optional[Dict[str, int]] = None


@router.post("/api/admin/automations/crowd-guard")
async def update_crowd_guard(body: CrowdGuardUpdate, admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    cfg = get_or_create_automation_config(db)
    if body.enabled is not None:
        cfg.crowd_guard_enabled = body.enabled
    if body.limits is not None:
        cfg.crowd_limits_json = json.dumps({k: max(0, int(v)) for k, v in body.limits.items()})
    db.commit()
    return {"crowd_guard_enabled": cfg.crowd_guard_enabled, "limits": json.loads(cfg.crowd_limits_json)}


class CleaningUpdate(BaseModel):
    enabled: Optional[bool] = None
    thresholds: Optional[Dict[str, int]] = None


@router.post("/api/admin/automations/cleaning-trigger")
async def update_cleaning_trigger(body: CleaningUpdate, admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    cfg = get_or_create_automation_config(db)
    if body.enabled is not None:
        cfg.cleaning_enabled = body.enabled
    if body.thresholds is not None:
        cfg.cleaning_thresholds_json = json.dumps({k: max(1, int(v)) for k, v in body.thresholds.items()})
    db.commit()
    return {"cleaning_enabled": cfg.cleaning_enabled, "thresholds": json.loads(cfg.cleaning_thresholds_json)}


@router.post("/api/admin/automations/cleaning-trigger/{zone_id}/mark-cleaned")
async def api_mark_cleaned(zone_id: str, admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    return mark_zone_cleaned(db, zone_id)


class NightWatchUpdate(BaseModel):
    enabled: Optional[bool] = None
    open_hour: Optional[int] = Field(default=None, ge=0, le=23)
    close_hour: Optional[int] = Field(default=None, ge=0, le=23)


@router.post("/api/admin/automations/night-watch")
async def update_night_watch(body: NightWatchUpdate, admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    cfg = get_or_create_automation_config(db)
    if body.enabled is not None:
        cfg.night_watch_enabled = body.enabled
        if not body.enabled:
            cfg.night_alert_active = False
            cfg.night_alert_message = ""
    if body.open_hour is not None:
        cfg.night_open_hour = body.open_hour
    if body.close_hour is not None:
        cfg.night_close_hour = body.close_hour
    db.commit()
    return {
        "night_watch_enabled": cfg.night_watch_enabled,
        "open_hour": cfg.night_open_hour,
        "close_hour": cfg.night_close_hour,
    }


@router.post("/api/admin/automations/night-watch/acknowledge")
async def acknowledge_night_watch(admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    cfg = get_or_create_automation_config(db)
    cfg.night_alert_active = False
    cfg.night_alert_message = ""
    db.query(AutomationEvent).filter(
        AutomationEvent.feature == "night_watch",
        AutomationEvent.acknowledged == False,  # noqa: E712
    ).update({"acknowledged": True})
    db.commit()
    return {"status": "acknowledged", "night_alert_active": False}


class SafetyCheckUpdate(BaseModel):
    enabled: Optional[bool] = None
    safety_minutes: Optional[float] = Field(default=None, ge=0.25, le=120.0)
    emergency_email: Optional[str] = None
    flat_std_threshold: Optional[float] = Field(default=None, ge=0.05, le=5.0)


@router.post("/api/admin/automations/safety-check")
async def update_safety_check(body: SafetyCheckUpdate, admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    cfg = get_or_create_automation_config(db)
    if body.enabled is not None:
        cfg.safety_enabled = body.enabled
    if body.safety_minutes is not None:
        cfg.safety_minutes = float(body.safety_minutes)
    if body.emergency_email is not None:
        cfg.safety_emergency_email = body.emergency_email.strip()
    if body.flat_std_threshold is not None:
        cfg.safety_flat_std_threshold = float(body.flat_std_threshold)
    db.commit()
    return {
        "safety_enabled": cfg.safety_enabled,
        "safety_minutes": cfg.safety_minutes,
        "safety_emergency_email": cfg.safety_emergency_email,
        "safety_flat_std_threshold": cfg.safety_flat_std_threshold,
    }


@router.post("/api/admin/automations/safety-check/{zone_id}/im-okay")
async def api_im_okay(zone_id: str, admin: dict = Depends(require_admin)):
    return reset_safety_timer(zone_id)


class AutomationEmailConfigUpdate(BaseModel):
    receiver_email: Optional[str] = None
    housekeeping_email: Optional[str] = None
    emergency_email: Optional[str] = None
    alert_cooldown_seconds: Optional[int] = Field(default=None, ge=10, le=3600)


@router.post("/api/admin/automations/email-config")
async def update_automation_email_config(
    body: AutomationEmailConfigUpdate,
    admin: dict = Depends(require_admin),
    db: Session = Depends(get_db),
):
    cfg = get_or_create_automation_config(db)
    ecfg = get_or_create_email_config(db)
    if body.receiver_email:
        ecfg.receiver_email = body.receiver_email.strip()
    if body.housekeeping_email:
        cfg.housekeeping_email = body.housekeeping_email.strip()
    if body.emergency_email:
        cfg.safety_emergency_email = body.emergency_email.strip()
    if body.alert_cooldown_seconds is not None:
        cfg.alert_cooldown_seconds = body.alert_cooldown_seconds
    db.commit()
    return {
        "receiver_email": ecfg.receiver_email,
        "housekeeping_email": cfg.housekeeping_email,
        "safety_emergency_email": cfg.safety_emergency_email,
        "alert_cooldown_seconds": cfg.alert_cooldown_seconds,
    }


# ── Account Password & User Management (Admin Only) ─────────────────

class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=4)


@router.post("/api/admin/change-password")
async def change_password(
    body: ChangePasswordRequest,
    admin: dict = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.username == admin["username"]).first()
    if not user or not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    db.commit()
    return {"status": "password_updated"}


class CreateUserRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    password: str = Field(..., min_length=4)
    role: str = Field(default="user", pattern="^(admin|user)$")


class UpdateRoleRequest(BaseModel):
    role: str = Field(..., pattern="^(admin|user)$")


@router.get("/api/admin/users")
async def list_users(admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    users = db.query(User).order_by(User.id.asc()).all()
    return [
        {
            "id": u.id,
            "username": u.username,
            "role": u.role,
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        for u in users
    ]


@router.post("/api/admin/users")
async def create_user_admin(body: CreateUserRequest, admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    if db.query(User).filter(User.username == body.username).first():
        raise HTTPException(status_code=409, detail="Username already exists")
    u = User(username=body.username, password_hash=hash_password(body.password), role=body.role)
    db.add(u)
    db.commit()
    db.refresh(u)
    return {"id": u.id, "username": u.username, "role": u.role}


@router.patch("/api/admin/users/{user_id}/role")
async def update_user_role(user_id: int, body: UpdateRoleRequest, admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="User not found")
    u.role = body.role
    db.commit()
    return {"id": u.id, "username": u.username, "role": u.role}


@router.delete("/api/admin/users/{user_id}")
async def delete_user_admin(user_id: int, admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="User not found")
    if u.username == admin["username"]:
        raise HTTPException(status_code=400, detail="Cannot delete your own active admin account")
    db.delete(u)
    db.commit()
    return {"status": "deleted", "id": user_id}


# ── Full JSON Backup ────────────────────────────────────────────────

@router.get("/api/admin/backup.json")
async def download_backup_json(admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    payload: Dict[str, Any] = {
        "backed_up_at": datetime.now(timezone.utc).isoformat(),
        "users": [{"id": u.id, "username": u.username, "role": u.role} for u in db.query(User).all()],
        "telemetry": [{"id": t.id, "zone_id": t.zone_id, "rssi": t.rssi, "node_id": t.node_id, "timestamp": t.timestamp.isoformat() if t.timestamp else None} for t in db.query(Telemetry).limit(5000).all()],
        "occupancy_logs": [{"id": o.id, "zone_id": o.zone_id, "estimated_count": o.estimated_count, "presence": o.presence, "timestamp": o.timestamp.isoformat() if o.timestamp else None} for o in db.query(OccupancyLog).limit(5000).all()],
        "automation_events": [{"id": e.id, "feature": e.feature, "zone_id": e.zone_id, "severity": e.severity, "message": e.message, "timestamp": e.timestamp.isoformat() if e.timestamp else None} for e in db.query(AutomationEvent).limit(2000).all()],
    }
    fname = f"spatialgrid_backup_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.json"
    return JSONResponse(content=payload, headers={"Content-Disposition": f"attachment; filename={fname}"})


# ── Multi-BSSID Triangulation (Admin Only) ──────────────────────────

@router.get("/triangulation", response_class=HTMLResponse)
async def triangulation_page(request: Request, user: dict = Depends(_require_admin_page)):
    from server.app import templates
    return templates.TemplateResponse(
        request=request,
        name="triangulation.html",
        context={"username": user.get("sub", "admin"), "user_role": "admin"},
    )


@router.get("/api/admin/triangulation/scan")
async def triangulation_scan(admin: dict = Depends(require_admin)):
    from server.services.triangulation_service import scan_nearby_bssids
    return {"networks": scan_nearby_bssids()}


class TriangulationUpdate(BaseModel):
    enabled: Optional[bool] = None
    path_loss_exponent: Optional[float] = Field(default=None, ge=1.5, le=5.0)
    routers: Optional[list[Dict[str, Any]]] = None


@router.post("/api/admin/triangulation/config")
async def update_triangulation_config(
    body: TriangulationUpdate,
    admin: dict = Depends(require_admin),
    db: Session = Depends(get_db),
):
    from server.services.triangulation_service import get_or_create_triangulation_config
    cfg = get_or_create_triangulation_config(db)
    if body.enabled is not None:
        cfg.enabled = body.enabled
    if body.path_loss_exponent is not None:
        cfg.path_loss_exponent = float(body.path_loss_exponent)
    if body.routers is not None:
        cfg.routers_json = json.dumps(body.routers)
    db.commit()
    return {
        "enabled": cfg.enabled,
        "path_loss_exponent": cfg.path_loss_exponent,
        "routers": json.loads(cfg.routers_json or "[]"),
    }


@router.get("/api/admin/triangulation/status")
async def triangulation_status(admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    from server.services.triangulation_service import (
        compute_triangulation,
        get_or_create_triangulation_config,
        scan_nearby_bssids,
    )
    cfg = get_or_create_triangulation_config(db)
    routers = json.loads(cfg.routers_json or "[]")
    live_scan = scan_nearby_bssids() if cfg.enabled else []
    tri = compute_triangulation(routers, live_scan, cfg.path_loss_exponent)
    return {
        "enabled": cfg.enabled,
        "path_loss_exponent": cfg.path_loss_exponent,
        "configured_routers": routers,
        "triangulation": tri,
    }
