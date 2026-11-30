"""Telemetry ingestion route."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from server.database import get_db, Telemetry
from server.models import TelemetryInput

router = APIRouter(prefix="/api", tags=["telemetry"])


def _get_shared_state():
    """Late import to avoid circular dependency with app.py."""
    from server.app import signal_buffers, node_last_seen, node_zones, node_online
    return signal_buffers, node_last_seen, node_zones, node_online


@router.post("/telemetry")
async def ingest_telemetry(body: TelemetryInput, db: Session = Depends(get_db)):
    """
    Accept a telemetry sample, store it in the database,
    and feed it into the in-memory sliding window buffer.
    """
    now = datetime.now(timezone.utc)
    ts = body.timestamp or now

    # Persist to database
    record = Telemetry(
        zone_id=body.zone_id,
        rssi=body.rssi,
        node_id=body.node_id,
        timestamp=ts,
    )
    db.add(record)
    db.commit()

    # Feed into the in-memory sliding window and update node heartbeat
    buffers, last_seen, zones, online = _get_shared_state()
    last_seen[body.node_id] = now
    zones[body.node_id] = body.zone_id
    online[body.node_id] = True
    buffers[body.zone_id].append({
        "rssi": body.rssi,
        "node_id": body.node_id,
        "timestamp": ts.isoformat() if isinstance(ts, datetime) else str(ts),
        "received_at": now.timestamp(),
        "simulated": False,
    })

    return {"status": "ok", "zone_id": body.zone_id, "buffered": len(buffers[body.zone_id])}
