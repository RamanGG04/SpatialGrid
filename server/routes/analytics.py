"""Analytics, model benchmarks, and system diagnostics routes."""

import time
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from server.analytics_engine import compute_historical_summary
from server.auth import decode_token
from server.database import get_db
from server.ml_pipeline import pipeline
from server import signal_processing

router = APIRouter(tags=["analytics"])

_START_TIME = time.time()


def _get_optional_user(request: Request) -> dict | None:
    token = request.cookies.get("access_token")
    if not token:
        return None
    try:
        return decode_token(token)
    except Exception:
        return None


@router.get("/analytics", response_class=HTMLResponse)
async def analytics_page(request: Request):
    """Render the Historical Analytics & Model Evaluation page."""
    user = _get_optional_user(request)
    if not user:
        return RedirectResponse(url="/login")
    from server.app import templates
    return templates.TemplateResponse(
        request=request,
        name="analytics.html",
        context={
            "username": user.get("sub", "user"),
            "user_role": user.get("role", "user"),
        },
    )


@router.get("/system", response_class=HTMLResponse)
async def system_page(request: Request):
    """Render the System Diagnostics & Node Management page."""
    user = _get_optional_user(request)
    if not user:
        return RedirectResponse(url="/login")
    from server.app import templates
    return templates.TemplateResponse(
        request=request,
        name="system.html",
        context={
            "username": user.get("sub", "user"),
            "user_role": user.get("role", "user"),
        },
    )


@router.get("/api/analytics/summary")
async def analytics_summary(db: Session = Depends(get_db)):
    """Return aggregated historical occupancy, RSSI, and anomaly data."""
    return compute_historical_summary(db)


@router.get("/api/analytics/model-metrics")
async def analytics_model_metrics():
    """Evaluate the ML models on a held-out calibration split and return rubric metrics."""
    X, y_pres, y_cnt = pipeline._generate_training_data(n_samples=400)
    metrics = pipeline.evaluate_models(X, y_pres, y_cnt)
    return {
        "status": "ok",
        "samples_evaluated": 400,
        "metrics": metrics,
    }


@router.get("/api/system/info")
async def system_info(request: Request):
    """Return live system health, uptime, calibrated zone baselines, and buffer fill levels."""
    from server.app import active_zones, signal_buffers, node_zones, node_online, armed_mode
    from server.routes.nodes import _get_local_ip

    local_ip = _get_local_ip()
    port = request.url.port or 8000

    zone_details = []
    for zid, info in active_zones.items():
        buf_len = len(signal_buffers.get(zid, []))
        zone_details.append({
            "zone_id": zid,
            "label": info.get("label", zid),
            "x": info.get("x", 0),
            "y": info.get("y", 0),
            "baseline_dbm": round(signal_processing.get_zone_baseline(zid), 2),
            "buffer_samples": buf_len,
        })

    return {
        "uptime_seconds": round(time.time() - _START_TIME, 1),
        "armed_mode": armed_mode,
        "local_ip": local_ip,
        "edge_base_url": f"http://{local_ip}:{port}/edge",
        "total_nodes": len(node_zones),
        "online_nodes": sum(1 for v in node_online.values() if v),
        "zones": zone_details,
    }
