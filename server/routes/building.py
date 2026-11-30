"""Smart Building, HVAC/Lighting Automation & Security Incident routes."""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from server.auth import decode_token, get_current_user
from server.database import SecurityIncident, get_db
from server.services.building_service import evaluate_building_zones

router = APIRouter(tags=["building"])


def _get_optional_user(request: Request) -> dict | None:
    token = request.cookies.get("access_token")
    if not token:
        return None
    try:
        return decode_token(token)
    except Exception:
        return None


@router.get("/building", response_class=HTMLResponse)
async def building_page(request: Request):
    """Render the Smart Building, Energy & Security Ops page."""
    user = _get_optional_user(request)
    if not user:
        return RedirectResponse(url="/login")
    from server.app import templates
    return templates.TemplateResponse(
        request=request,
        name="building.html",
        context={
            "username": user.get("sub", "user"),
            "user_role": user.get("role", "user"),
        },
    )


@router.get("/api/building/status")
async def building_status(db: Session = Depends(get_db)):
    """Return live BMS HVAC/lighting states, Watts/kWh saved, dwell times, and security incidents."""
    from server.app import armed_mode, get_current_dashboard_state, _zone_occ_history

    state = get_current_dashboard_state()
    zone_dicts = [z.model_dump() for z in state.zones]
    bms = evaluate_building_zones(
        zones=zone_dicts,
        zone_history=dict(_zone_occ_history),
        armed_mode=armed_mode,
        db=db,
    )

    incidents = [
        {
            "id": inc.id,
            "zone_id": inc.zone_id,
            "estimated_count": inc.estimated_count,
            "description": inc.description,
            "acknowledged": inc.acknowledged,
            "acknowledged_by": inc.acknowledged_by,
            "timestamp": inc.timestamp.isoformat() if inc.timestamp else None,
        }
        for inc in db.query(SecurityIncident)
        .order_by(SecurityIncident.timestamp.desc())
        .limit(30)
        .all()
    ]
    bms["incidents"] = incidents
    return bms


@router.post("/api/building/incidents/{incident_id}/acknowledge")
async def acknowledge_incident(
    incident_id: int,
    user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Acknowledge a logged security intrusion incident."""
    inc = db.query(SecurityIncident).filter(SecurityIncident.id == incident_id).first()
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    inc.acknowledged = True
    inc.acknowledged_by = user.get("username", "unknown")
    db.commit()
    return {"status": "acknowledged", "id": incident_id, "acknowledged_by": inc.acknowledged_by}
