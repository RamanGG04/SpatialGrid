"""Dynamic node/zone management and zero-install smartphone web edge routes."""

import socket
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from server.auth import require_admin

router = APIRouter(tags=["nodes"])


def _get_local_ip() -> str:
    """Best-effort detection of the laptop's local LAN/Hotspot IPv4 address."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.2)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


class AddNodeRequest(BaseModel):
    zone_id: str = Field(..., min_length=2, max_length=24)
    node_id: str = Field(..., min_length=2, max_length=32)
    label: Optional[str] = None
    x: float = Field(default=5.0, ge=0.0, le=9.0)
    y: float = Field(default=5.0, ge=0.0, le=9.0)


@router.get("/api/nodes")
async def list_nodes(request: Request):
    """Return configured zones, registered nodes, and the local LAN URL for smartphones."""
    from server.app import active_zones, node_zones, node_online, node_last_seen

    local_ip = _get_local_ip()
    port = request.url.port or 8000

    nodes = []
    for nid, zid in node_zones.items():
        nodes.append({
            "node_id": nid,
            "zone_id": zid,
            "online": node_online.get(nid, False),
            "last_seen": node_last_seen.get(nid).isoformat() if node_last_seen.get(nid) else None,
        })

    return {
        "zones": active_zones,
        "nodes": nodes,
        "local_ip": local_ip,
        "edge_base_url": f"http://{local_ip}:{port}/edge",
    }


@router.post("/api/nodes")
async def add_node(body: AddNodeRequest, admin: dict = Depends(require_admin)):
    """Register a new physical zone/node dynamically (e.g., a new smartphone)."""
    from server.app import active_zones, node_zones, node_online, node_last_seen

    zone_id = body.zone_id.strip().upper().replace(" ", "_")
    node_id = body.node_id.strip().upper().replace(" ", "_")

    if zone_id not in active_zones:
        active_zones[zone_id] = {
            "x": body.x,
            "y": body.y,
            "label": body.label or zone_id,
        }

    node_zones[node_id] = zone_id
    node_online[node_id] = False
    node_last_seen.setdefault(node_id, datetime.now(timezone.utc))

    local_ip = _get_local_ip()
    return {
        "status": "added",
        "zone_id": zone_id,
        "node_id": node_id,
        "edge_url": f"http://{local_ip}:8000/edge?zone={zone_id}&node={node_id}",
    }


@router.delete("/api/nodes/{zone_id}")
async def remove_zone(zone_id: str, admin: dict = Depends(require_admin)):
    """Remove a custom zone from active_zones."""
    from server.app import active_zones
    from server.config import DEFAULT_ZONES

    if zone_id in DEFAULT_ZONES:
        raise HTTPException(status_code=400, detail="Cannot delete default zone")
    if zone_id not in active_zones:
        raise HTTPException(status_code=404, detail="Zone not found")

    del active_zones[zone_id]
    return {"status": "deleted", "zone_id": zone_id}


@router.get("/edge", response_class=HTMLResponse)
async def mobile_edge_page(request: Request, zone: str = "ZONE_B", node: str = "PHONE_01"):
    """Zero-install mobile browser edge collector page (no Termux required)."""
    from server.app import templates
    return templates.TemplateResponse(
        request=request,
        name="edge.html",
        context={"zone_id": zone, "node_id": node},
    )


@router.get("/api/edge-probe")
async def edge_probe():
    """Lightweight endpoint for mobile browsers to measure Wi-Fi link RTT & jitter."""
    return Response(status_code=204)
