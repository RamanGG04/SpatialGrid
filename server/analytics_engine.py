"""Historical analytics and model-evaluation engine for SpatialGrid."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from server.database import AnomalyLog, OccupancyLog, Telemetry


def compute_historical_summary(db: Session) -> dict[str, Any]:
    """Aggregate historical telemetry, occupancy, and anomaly stats from SQLite."""
    total_telemetry = db.query(func.count(Telemetry.id)).scalar() or 0
    total_occupancy_logs = db.query(func.count(OccupancyLog.id)).scalar() or 0
    total_anomalies = db.query(func.count(AnomalyLog.id)).scalar() or 0

    # Per-zone aggregates
    zone_rows = (
        db.query(
            OccupancyLog.zone_id,
            func.count(OccupancyLog.id),
            func.avg(OccupancyLog.estimated_count),
            func.max(OccupancyLog.estimated_count),
            func.sum(func.cast(OccupancyLog.presence, type_=OccupancyLog.estimated_count.type)),
        )
        .group_by(OccupancyLog.zone_id)
        .all()
    )

    rssi_rows = (
        db.query(
            Telemetry.zone_id,
            func.avg(Telemetry.rssi),
            func.min(Telemetry.rssi),
            func.max(Telemetry.rssi),
        )
        .group_by(Telemetry.zone_id)
        .all()
    )
    rssi_map = {
        r[0]: {
            "avg_rssi": round(float(r[1]), 2) if r[1] is not None else None,
            "min_rssi": round(float(r[2]), 2) if r[2] is not None else None,
            "max_rssi": round(float(r[3]), 2) if r[3] is not None else None,
        }
        for r in rssi_rows
    }

    zones_summary = []
    for zid, cnt, avg_occ, max_occ, pres_sum in zone_rows:
        util_pct = round((float(pres_sum or 0) / cnt) * 100.0, 1) if cnt else 0.0
        rssi_info = rssi_map.get(zid, {})
        zones_summary.append({
            "zone_id": zid,
            "samples": int(cnt),
            "avg_occupancy": round(float(avg_occ or 0.0), 2),
            "max_occupancy": int(max_occ or 0),
            "utilization_pct": util_pct,
            "avg_rssi": rssi_info.get("avg_rssi"),
            "min_rssi": rssi_info.get("min_rssi"),
            "max_rssi": rssi_info.get("max_rssi"),
        })

    # Recent anomalies (last 20)
    recent_anomalies = [
        {
            "id": a.id,
            "zone_id": a.zone_id,
            "type": a.type,
            "severity": a.severity,
            "description": a.description,
            "timestamp": a.timestamp.isoformat() if a.timestamp else None,
        }
        for a in db.query(AnomalyLog).order_by(AnomalyLog.timestamp.desc()).limit(20).all()
    ]

    # Recent occupancy timeline (last 60 entries)
    timeline_rows = (
        db.query(OccupancyLog)
        .order_by(OccupancyLog.timestamp.desc())
        .limit(60)
        .all()
    )
    timeline = [
        {
            "zone_id": r.zone_id,
            "estimated_count": r.estimated_count,
            "presence": r.presence,
            "confidence": r.confidence,
            "timestamp": r.timestamp.isoformat() if r.timestamp else None,
        }
        for r in reversed(timeline_rows)
    ]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "totals": {
            "telemetry_samples": int(total_telemetry),
            "occupancy_logs": int(total_occupancy_logs),
            "anomalies": int(total_anomalies),
        },
        "zones": zones_summary,
        "recent_anomalies": recent_anomalies,
        "timeline": timeline,
    }
