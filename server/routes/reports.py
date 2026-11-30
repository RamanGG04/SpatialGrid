"""Audit Reports & 15-Minute Occupancy Forecasting routes."""

import csv
import io
import json
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from sqlalchemy.orm import Session

from server.auth import decode_token
from server.database import OccupancyLog, SecurityIncident, Telemetry, get_db
from server.ml_pipeline import pipeline

router = APIRouter(tags=["reports"])


def _get_optional_user(request: Request) -> dict | None:
    token = request.cookies.get("access_token")
    if not token:
        return None
    try:
        return decode_token(token)
    except Exception:
        return None


@router.get("/reports", response_class=HTMLResponse)
async def reports_page(request: Request):
    """Render the Audit Reports & Occupancy Forecasting page."""
    user = _get_optional_user(request)
    if not user:
        return RedirectResponse(url="/login")
    from server.app import templates
    return templates.TemplateResponse(
        request=request,
        name="reports.html",
        context={
            "username": user.get("sub", "user"),
            "user_role": user.get("role", "user"),
        },
    )


@router.get("/api/reports/forecast")
async def occupancy_forecast():
    """Return a 15-minute occupancy trend forecast (1-minute steps)."""
    from server.app import _occupancy_history

    history = list(_occupancy_history)
    trend_info = pipeline.forecast_trend(history)
    base_est = float(trend_info.get("next_estimate", 0.0))
    trend = trend_info.get("trend", "stable")
    slope = 0.08 if trend == "increasing" else (-0.08 if trend == "decreasing" else 0.0)

    now = datetime.now(timezone.utc)
    points = []
    for step in range(1, 16):
        val = max(0.0, min(5.0, round(base_est + slope * (step - 1), 2)))
        points.append({
            "minute": f"+{step}m",
            "timestamp": (now + timedelta(minutes=step)).isoformat(),
            "predicted_occupancy": val,
        })

    return {"trend": trend, "next_estimate": base_est, "forecast_15m": points}


@router.get("/api/reports/data")
async def reports_data(
    zone_id: Optional[str] = None,
    node_id: Optional[str] = None,
    status: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """Return filterable telemetry and security incident records."""
    t_query = db.query(Telemetry).order_by(Telemetry.timestamp.desc())
    if zone_id:
        t_query = t_query.filter(Telemetry.zone_id == zone_id)
    if node_id:
        t_query = t_query.filter(Telemetry.node_id == node_id)

    telemetry_rows = [
        {
            "id": r.id,
            "zone_id": r.zone_id,
            "node_id": r.node_id or "default",
            "rssi": r.rssi,
            "timestamp": r.timestamp.isoformat() if r.timestamp else None,
        }
        for r in t_query.limit(100).all()
    ]

    i_query = db.query(SecurityIncident).order_by(SecurityIncident.timestamp.desc())
    if zone_id:
        i_query = i_query.filter(SecurityIncident.zone_id == zone_id)
    if status == "unacknowledged":
        i_query = i_query.filter(SecurityIncident.acknowledged == False)  # noqa: E712
    elif status == "acknowledged":
        i_query = i_query.filter(SecurityIncident.acknowledged == True)  # noqa: E712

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
        for inc in i_query.limit(100).all()
    ]

    return {"telemetry": telemetry_rows, "incidents": incidents}


@router.get("/api/reports/export.csv")
async def export_reports_csv(db: Session = Depends(get_db)):
    """Download telemetry, occupancy, and security incidents as CSV."""
    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow(["# Telemetry"])
    writer.writerow(["id", "zone_id", "node_id", "rssi", "timestamp"])
    for r in db.query(Telemetry).order_by(Telemetry.timestamp.desc()).limit(5000).all():
        writer.writerow([r.id, r.zone_id, r.node_id, r.rssi, r.timestamp])

    writer.writerow([])
    writer.writerow(["# Occupancy Logs"])
    writer.writerow(["id", "zone_id", "estimated_count", "presence", "confidence", "timestamp"])
    for r in db.query(OccupancyLog).order_by(OccupancyLog.timestamp.desc()).limit(5000).all():
        writer.writerow([r.id, r.zone_id, r.estimated_count, r.presence, r.confidence, r.timestamp])

    writer.writerow([])
    writer.writerow(["# Security Incidents"])
    writer.writerow(["id", "zone_id", "estimated_count", "description", "acknowledged", "acknowledged_by", "timestamp"])
    for r in db.query(SecurityIncident).order_by(SecurityIncident.timestamp.desc()).limit(2000).all():
        writer.writerow([r.id, r.zone_id, r.estimated_count, r.description, r.acknowledged, r.acknowledged_by, r.timestamp])

    output.seek(0)
    filename = f"spatialgrid_audit_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/api/reports/export.json")
async def export_reports_json(db: Session = Depends(get_db)):
    """Download telemetry, occupancy, and security incidents as JSON."""
    payload = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "telemetry": [
            {"id": r.id, "zone_id": r.zone_id, "node_id": r.node_id, "rssi": r.rssi, "timestamp": r.timestamp.isoformat() if r.timestamp else None}
            for r in db.query(Telemetry).order_by(Telemetry.timestamp.desc()).limit(5000).all()
        ],
        "occupancy_logs": [
            {"id": r.id, "zone_id": r.zone_id, "estimated_count": r.estimated_count, "presence": r.presence, "confidence": r.confidence, "timestamp": r.timestamp.isoformat() if r.timestamp else None}
            for r in db.query(OccupancyLog).order_by(OccupancyLog.timestamp.desc()).limit(5000).all()
        ],
        "security_incidents": [
            {"id": r.id, "zone_id": r.zone_id, "estimated_count": r.estimated_count, "description": r.description, "acknowledged": r.acknowledged, "acknowledged_by": r.acknowledged_by, "timestamp": r.timestamp.isoformat() if r.timestamp else None}
            for r in db.query(SecurityIncident).order_by(SecurityIncident.timestamp.desc()).limit(2000).all()
        ],
    }
    filename = f"spatialgrid_audit_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.json"
    return JSONResponse(
        content=payload,
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


def _interpolate_color(val: float) -> tuple[int, int, int]:
    """Map normalized density [0, 1] to SpatialGrid's RGB colorscale."""
    stops = [
        (0.00, (10, 14, 23)),
        (0.25, (13, 59, 102)),
        (0.50, (0, 180, 216)),
        (0.75, (0, 255, 136)),
        (1.00, (255, 51, 102)),
    ]
    v = max(0.0, min(1.0, float(val)))
    for i in range(len(stops) - 1):
        t0, c0 = stops[i]
        t1, c1 = stops[i + 1]
        if t0 <= v <= t1:
            f = (v - t0) / (t1 - t0) if t1 > t0 else 0.0
            return (
                int(c0[0] + f * (c1[0] - c0[0])),
                int(c0[1] + f * (c1[1] - c0[1])),
                int(c0[2] + f * (c1[2] - c0[2])),
            )
    return stops[-1][1]


@router.get("/api/heatmap/export.pdf")
async def export_heatmap_pdf():
    """Render the live 2D Spatial Activity Heatmap as a full-colour PDF (100% offline)."""
    from PIL import Image, ImageDraw
    from server.app import get_current_dashboard_state

    state = get_current_dashboard_state()
    grid = state.heatmap if state.heatmap else [[0.0] * 10 for _ in range(10)]
    rows = len(grid)
    cols = len(grid[0]) if rows else 10

    # Build 10x10 RGB heatmap and upscale smoothly
    raw_img = Image.new("RGB", (cols, rows))
    for y in range(rows):
        for x in range(cols):
            # Flip y so y=0 is at bottom like Plotly
            val = grid[rows - 1 - y][x]
            raw_img.putpixel((x, y), _interpolate_color(val))

    plot_w, plot_h = 540, 540
    heat_img = raw_img.resize((plot_w, plot_h), resample=Image.Resampling.BICUBIC)

    # Compose full colour PDF page (820x720)
    page_w, page_h = 820, 720
    canvas = Image.new("RGB", (page_w, page_h), (10, 14, 23))
    ox, oy = 70, 95
    canvas.paste(heat_img, (ox, oy))

    draw = ImageDraw.Draw(canvas)
    ist = timezone(timedelta(hours=5, minutes=30))
    now_ist = datetime.now(ist).strftime("%Y-%m-%d %I:%M:%S %p IST")

    draw.text((70, 28), "SpatialGrid - 2D Spatial Activity Heatmap", fill=(56, 189, 248))
    draw.text((70, 54), f"Generated: {now_ist} | Total Occupancy: {state.total_occupancy}", fill=(148, 163, 184))

    # Grid lines and border
    draw.rectangle([ox, oy, ox + plot_w, oy + plot_h], outline=(56, 189, 248), width=2)
    for i in range(1, 10):
        gx = ox + int(i * plot_w / 10)
        gy = oy + int(i * plot_h / 10)
        draw.line([(gx, oy), (gx, oy + plot_h)], fill=(30, 41, 59), width=1)
        draw.line([(ox, gy), (ox + plot_w, gy)], fill=(30, 41, 59), width=1)

    # Zone markers
    for z in state.zones:
        zx = ox + int((z.x / 9.0) * (plot_w - 40)) + 20
        zy = oy + plot_h - int((z.y / 9.0) * (plot_h - 40)) - 20
        label = f"{z.zone_id} ({z.estimated_count})"
        box_color = (16, 185, 129) if z.presence else (56, 189, 248)
        draw.rectangle([zx - 46, zy - 12, zx + 46, zy + 12], fill=(10, 14, 23), outline=box_color, width=2)
        draw.text((zx - 38, zy - 6), label, fill=(241, 245, 249))

    # Colorbar legend on right
    cb_x, cb_w = ox + plot_w + 35, 26
    for py in range(plot_h):
        density_val = 1.0 - (py / max(1, plot_h - 1))
        draw.line([(cb_x, oy + py), (cb_x + cb_w, oy + py)], fill=_interpolate_color(density_val))
    draw.rectangle([cb_x, oy, cb_x + cb_w, oy + plot_h], outline=(148, 163, 184), width=1)
    draw.text((cb_x, oy - 20), "Density", fill=(241, 245, 249))
    draw.text((cb_x + cb_w + 8, oy), "1.0", fill=(241, 245, 249))
    draw.text((cb_x + cb_w + 8, oy + plot_h // 2 - 6), "0.5", fill=(241, 245, 249))
    draw.text((cb_x + cb_w + 8, oy + plot_h - 12), "0.0", fill=(241, 245, 249))

    buf = io.BytesIO()
    canvas.save(buf, format="PDF", resolution=150.0)
    buf.seek(0)
    fname = f"spatialgrid_heatmap_{datetime.now(ist).strftime('%Y%m%d_%H%M%S')}.pdf"
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )
