"""Smart Building, HVAC/Lighting Automation, Dwell-Time & Security Incident Service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from server.database import SecurityIncident
from server.spatial_engine import compute_dwell_times, compute_zone_movement

# Per-zone empty timer & cumulative energy savings (Watts * seconds -> Wh / kWh)
_empty_since: dict[str, datetime] = {}
_last_update: dict[str, datetime] = {}
_cumulative_wh_saved: float = 0.0
_last_incident_time: dict[str, datetime] = {}

ECO_STANDBY_DELAY_SEC = 15.0
ZONE_WATTS_SAVED = 180.0  # Combined HVAC setback + lighting power saved per empty zone
INCIDENT_COOLDOWN_SEC = 10.0


def evaluate_building_zones(
    zones: list[dict[str, Any]],
    zone_history: dict[str, Any],
    armed_mode: bool,
    db: Session | None = None,
) -> dict[str, Any]:
    """
    Compute BMS HVAC/Lighting states, cumulative Watts & kWh saved,
    dwell times, cross-zone movements, and log armed intrusion incidents.
    """
    global _cumulative_wh_saved
    now = datetime.now(timezone.utc)
    bms_zones: list[dict[str, Any]] = []
    current_watts_saved = 0.0
    new_incidents: list[dict[str, Any]] = []

    for z in zones:
        zid = z["zone_id"]
        occupied = bool(z.get("presence", False))
        count = int(z.get("estimated_count", 0))

        prev_ts = _last_update.get(zid, now)
        dt_sec = max(0.0, min(10.0, (now - prev_ts).total_seconds()))
        _last_update[zid] = now

        if occupied:
            _empty_since.pop(zid, None)
            bms_state = "ACTIVE COMFORT"
            lights = "ON"
            hvac = "Active"
            watts_saved = 0.0
        else:
            if zid not in _empty_since:
                _empty_since[zid] = now
            empty_duration = (now - _empty_since[zid]).total_seconds()
            if empty_duration >= ECO_STANDBY_DELAY_SEC:
                bms_state = "ECO STANDBY"
                lights = "OFF"
                hvac = "Setback"
                watts_saved = ZONE_WATTS_SAVED
                current_watts_saved += watts_saved
                _cumulative_wh_saved += watts_saved * (dt_sec / 3600.0)
            else:
                bms_state = "STANDBY PENDING"
                lights = "DIM"
                hvac = "Idle"
                watts_saved = 0.0

        bms_zones.append({
            "zone_id": zid,
            "label": z.get("label", zid),
            "occupied": occupied,
            "estimated_count": count,
            "bms_state": bms_state,
            "lights": lights,
            "hvac": hvac,
            "watts_saved": watts_saved,
        })

        # Armed Security Mode: log incident if occupancy >= 1
        if armed_mode and count >= 1 and db is not None:
            last_inc = _last_incident_time.get(zid)
            if last_inc is None or (now - last_inc).total_seconds() >= INCIDENT_COOLDOWN_SEC:
                _last_incident_time[zid] = now
                inc = SecurityIncident(
                    zone_id=zid,
                    estimated_count=count,
                    description=f"Armed Security Intrusion: {count} occupant(s) detected in {zid}",
                    acknowledged=False,
                    timestamp=now,
                )
                db.add(inc)
                new_incidents.append({
                    "zone_id": zid,
                    "estimated_count": count,
                    "description": inc.description,
                })

    if new_incidents and db is not None:
        db.commit()

    dwell_times = compute_dwell_times(zone_history)
    movements = compute_zone_movement(zone_history)

    return {
        "timestamp": now.isoformat(),
        "armed_mode": armed_mode,
        "current_watts_saved": round(current_watts_saved, 1),
        "cumulative_kwh_saved": round(_cumulative_wh_saved / 1000.0, 4),
        "zones": bms_zones,
        "dwell_time_seconds": dwell_times,
        "movements": movements[-15:],
        "new_incidents": new_incidents,
    }


def reset_building_state() -> None:
    """Reset in-memory BMS timers (used by calibration/clear/tests)."""
    global _cumulative_wh_saved
    _empty_since.clear()
    _last_update.clear()
    _last_incident_time.clear()
    _cumulative_wh_saved = 0.0
