"""
SpatialGrid — Main FastAPI Application

Mounts static files, templates, all routers, and runs background tasks
for zone health monitoring and real-time dashboard broadcasting.
"""

import asyncio
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict

BASE_DIR = Path(__file__).resolve().parent

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from contextlib import asynccontextmanager

from server.config import DEFAULT_ZONES, SLIDING_WINDOW_SIZE, HEARTBEAT_TIMEOUT
from server.database import init_db, SessionLocal, OccupancyLog, AnomalyLog
from server.websocket_hub import ConnectionManager, broadcast_dashboard_update
from server.models import DashboardState, ZoneStatus, AnomalyEvent, SensorNode

# ── Shared In-Memory State ────────────────────────────────────────

# Sliding window buffers: zone_id -> deque of telemetry samples
signal_buffers: Dict[str, deque] = defaultdict(lambda: deque(maxlen=SLIDING_WINDOW_SIZE))

# Node tracking: node_id -> last-seen timestamp
node_last_seen: Dict[str, datetime] = {}
node_zones: Dict[str, str] = {}
node_online: Dict[str, bool] = defaultdict(lambda: True)

# Security mode
armed_mode: bool = False

# Active zones (initialized from DEFAULT_ZONES, extensible via /api/nodes)
active_zones: Dict[str, dict] = {k: dict(v) for k, v in DEFAULT_ZONES.items()}

# Baseline RSSI for calibration (zone_id -> baseline value)
baseline_rssi: Dict[str, float] = {}

# Latest computed dashboard state (for GET /api/status)
_current_dashboard_state: DashboardState = DashboardState(timestamp=datetime.now(timezone.utc))
_occupancy_history: deque = deque(maxlen=60)
_zone_occ_history: Dict[str, deque] = defaultdict(lambda: deque(maxlen=120))

# WebSocket manager & templates
ws_manager = ConnectionManager()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def get_current_dashboard_state() -> DashboardState:
    """Return the latest computed dashboard state."""
    return _current_dashboard_state


# ── Background Tasks ──────────────────────────────────────────────

async def _zone_health_monitor():
    """Mark nodes offline if no data received for > HEARTBEAT_TIMEOUT seconds."""
    while True:
        try:
            now = datetime.now(timezone.utc)
            for node_id, last_seen in list(node_last_seen.items()):
                elapsed = (now - last_seen).total_seconds()
                node_online[node_id] = elapsed <= HEARTBEAT_TIMEOUT
        except Exception:
            pass
        await asyncio.sleep(1)


async def _dashboard_broadcast_loop():
    """
    Every 1 second:
    1. Extract features from each zone's sliding window
    2. Predict presence and occupancy count
    3. Detect anomalies
    4. Compute heatmap
    5. Build DashboardState and broadcast via WebSocket
    6. Store occupancy_logs and anomaly_logs to DB
    """
    global _current_dashboard_state

    # Late imports — these modules are created by another worker
    try:
        from server import signal_processing, ml_pipeline, spatial_engine
    except ImportError:
        signal_processing = None
        ml_pipeline = None
        spatial_engine = None

    while True:
        try:
            zone_states = []
            all_anomalies = []
            total_occupancy = 0
            now = datetime.now(timezone.utc)
            db = SessionLocal()

            try:
                for zone_id, zone_info in list(active_zones.items()):
                    buffer = signal_buffers[zone_id]

                    # Ensure simulated or pre-populated samples are registered in node tracking
                    for sample in buffer:
                        nid = sample.get("node_id", "unknown")
                        if nid not in node_last_seen:
                            node_last_seen[nid] = now
                        node_zones[nid] = zone_id

                    # Default zone status
                    zone_status = ZoneStatus(
                        zone_id=zone_id,
                        label=zone_info["label"],
                        x=zone_info["x"],
                        y=zone_info["y"],
                    )

                    if len(buffer) > 0:
                        rssi_values = [float(s["rssi"]) for s in buffer]
                        # 1. Extract features (with per-zone auto-baseline)
                        if signal_processing:
                            features = signal_processing.extract_features(rssi_values, zone_id=zone_id)
                        else:
                            mean_v = sum(rssi_values) / len(rssi_values)
                            std_v = (sum((x - mean_v) ** 2 for x in rssi_values) / len(rssi_values)) ** 0.5
                            features = {
                                "mean": mean_v,
                                "std": std_v,
                                "min": min(rssi_values),
                                "max": max(rssi_values),
                                "baseline_drop": mean_v - (-45.0),
                            }

                        # 2. Predict presence and count
                        if ml_pipeline:
                            presence, pres_conf = ml_pipeline.pipeline.predict_presence(features)
                            count, count_conf = ml_pipeline.pipeline.predict_count(features)
                            confidence = round((pres_conf + count_conf) / 2.0, 3)
                        else:
                            presence = features["mean"] > -70
                            count = max(0, int((features["mean"] + 80) / 10)) if presence else 0
                            confidence = min(1.0, len(buffer) / SLIDING_WINDOW_SIZE)

                        # 3. Detect anomalies
                        zone_anomalies = []
                        if ml_pipeline:
                            is_anom, anom_desc = ml_pipeline.pipeline.detect_anomaly(features)
                            if is_anom:
                                zone_anomalies.append({
                                    "type": "ml_anomaly",
                                    "severity": "high" if armed_mode else "medium",
                                    "description": anom_desc,
                                })
                        elif features.get("std", 0.0) > 10:
                            zone_anomalies.append({
                                "type": "signal_variance",
                                "severity": "medium",
                                "description": f"High RSSI variance: {features['std']:.2f}",
                            })

                        if armed_mode and presence:
                            zone_anomalies.append({
                                "type": "intrusion_alert",
                                "severity": "critical",
                                "description": f"Armed Security Mode: Occupancy ({count}) detected in {zone_id}",
                            })

                        # Build zone nodes list with sampling rate (Hz)
                        zone_nodes = []
                        for nid, zid in list(node_zones.items()):
                            if zid == zone_id:
                                node_samples = [s for s in buffer if s.get("node_id") == nid]
                                last_sample = node_samples[-1] if node_samples else None
                                hz = 0.0
                                if len(node_samples) >= 2:
                                    t0 = node_samples[0].get("received_at")
                                    t1 = node_samples[-1].get("received_at")
                                    if t0 and t1 and t1 > t0:
                                        hz = round((len(node_samples) - 1) / (t1 - t0), 2)
                                zone_nodes.append(SensorNode(
                                    node_id=nid,
                                    zone_id=zone_id,
                                    last_rssi=last_sample["rssi"] if last_sample else 0.0,
                                    last_seen=node_last_seen.get(nid),
                                    online=node_online.get(nid, False),
                                    simulated=last_sample.get("simulated", False) if last_sample else False,
                                    sampling_rate_hz=hz,
                                ))

                        # Only count occupancy if at least one node in this zone is online
                        has_online_node = any(n.online for n in zone_nodes)
                        if not has_online_node:
                            presence = False
                            count = 0

                        zone_status = ZoneStatus(
                            zone_id=zone_id,
                            label=zone_info["label"],
                            x=zone_info["x"],
                            y=zone_info["y"],
                            presence=bool(presence),
                            estimated_count=int(count),
                            confidence=round(confidence, 3),
                            mean_rssi=round(features.get("mean", 0.0), 2),
                            std_rssi=round(features.get("std", 0.0), 2),
                            baseline_drop=round(features.get("baseline_drop", 0.0), 2),
                            nodes=zone_nodes,
                            anomalies=[AnomalyEvent(zone_id=zone_id, **a) for a in zone_anomalies],
                        )

                        total_occupancy += int(count)

                        # 6. Store to DB
                        occ_log = OccupancyLog(
                            zone_id=zone_id,
                            estimated_count=int(count),
                            presence=bool(presence),
                            confidence=round(confidence, 3),
                            timestamp=now,
                        )
                        db.add(occ_log)

                        for anomaly_data in zone_anomalies:
                            ano_log = AnomalyLog(
                                zone_id=zone_id,
                                type=anomaly_data["type"],
                                severity=anomaly_data.get("severity", "low"),
                                description=anomaly_data.get("description", ""),
                                timestamp=now,
                            )
                            db.add(ano_log)
                            all_anomalies.append(AnomalyEvent(
                                zone_id=zone_id,
                                **anomaly_data,
                                timestamp=now,
                            ))

                    zone_states.append(zone_status)

                db.commit()
            finally:
                db.close()

            # 4. Compute heatmap
            if spatial_engine:
                zone_dict = {
                    zs.zone_id: {
                        "x": zs.x,
                        "y": zs.y,
                        "occupancy": zs.estimated_count,
                        "confidence": zs.confidence,
                    }
                    for zs in zone_states
                }
                heatmap = spatial_engine.compute_heatmap(zone_dict)
            else:
                # Fallback: simple 10x10 grid based on zone positions
                heatmap = [[0.0] * 10 for _ in range(10)]
                for zs in zone_states:
                    if zs.presence:
                        gx = min(9, int(zs.x))
                        gy = min(9, int(zs.y))
                        heatmap[gy][gx] = float(zs.estimated_count)

            # 4b. Forecast trend, dwell times, movement, and Smart Building BMS + Armed Intrusion logging
            forecast_data = {"trend": "stable", "next_estimate": float(total_occupancy)}
            dwell_times = {}
            movements = []
            if ml_pipeline:
                _occupancy_history.append({"timestamp": now.isoformat(), "count": total_occupancy})
                forecast_data = ml_pipeline.pipeline.forecast_trend(list(_occupancy_history))
            if spatial_engine:
                for zs in zone_states:
                    _zone_occ_history[zs.zone_id].append({
                        "timestamp": now.isoformat(),
                        "presence": zs.presence,
                        "std": zs.std_rssi,
                    })
                dwell_times = spatial_engine.compute_dwell_times(dict(_zone_occ_history))
                movements = spatial_engine.compute_zone_movement(dict(_zone_occ_history))

            try:
                from server.services.building_service import evaluate_building_zones
                from server.services.automation_service import evaluate_automations
                bms_db = SessionLocal()
                try:
                    zone_dicts = [zs.model_dump() for zs in zone_states]
                    evaluate_building_zones(
                        zones=zone_dicts,
                        zone_history=dict(_zone_occ_history),
                        armed_mode=armed_mode,
                        db=bms_db,
                    )
                    evaluate_automations(zones=zone_dicts, db=bms_db)
                finally:
                    bms_db.close()
            except Exception:
                pass

            # 5. Build DashboardState
            dashboard_state = DashboardState(
                zones=zone_states,
                heatmap=heatmap,
                total_occupancy=total_occupancy,
                armed=armed_mode,
                timestamp=now,
                active_anomalies=all_anomalies,
                forecast=forecast_data,
                dwell_times=dwell_times,
                movements=movements[-10:],
            )
            _current_dashboard_state = dashboard_state

            # Broadcast via WebSocket
            await broadcast_dashboard_update(ws_manager, dashboard_state.model_dump(mode="json"))

        except Exception:
            pass

        await asyncio.sleep(1)


async def _email_scheduler_loop():
    """Periodically dispatch small summary email reports based on EmailConfig interval."""
    from server.services.email_service import get_or_create_email_config, send_summary_email

    while True:
        try:
            db = SessionLocal()
            try:
                cfg = get_or_create_email_config(db)
                if cfg.enabled:
                    now = datetime.now(timezone.utc)
                    interval_sec = max(30.0, float(cfg.interval_minutes or 2.0) * 60.0)
                    last = cfg.last_sent_at
                    if last is not None and last.tzinfo is None:
                        last = last.replace(tzinfo=timezone.utc)
                    if last is None or (now - last).total_seconds() >= interval_sec:
                        send_summary_email(db, _current_dashboard_state.model_dump(mode="json"))
            finally:
                db.close()
        except Exception:
            pass
        await asyncio.sleep(10)


# ── Application Lifespan ──────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown lifecycle."""
    # Startup
    init_db()
    # Ensure Auto-Email starts OFF on server boot (admin can toggle ON from UI)
    try:
        from server.services.email_service import get_or_create_email_config
        db = SessionLocal()
        try:
            cfg = get_or_create_email_config(db)
            if cfg.enabled:
                cfg.enabled = False
                db.commit()
        finally:
            db.close()
    except Exception:
        pass
    health_task = asyncio.create_task(_zone_health_monitor())
    broadcast_task = asyncio.create_task(_dashboard_broadcast_loop())
    email_task = asyncio.create_task(_email_scheduler_loop())
    yield
    # Shutdown
    health_task.cancel()
    broadcast_task.cancel()
    email_task.cancel()


# ── FastAPI App ───────────────────────────────────────────────────

app = FastAPI(
    title="SpatialGrid",
    description="Real-time spatial occupancy monitoring system",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS — allow all for local development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Static files & templates
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


@app.middleware("http")
async def _no_cache_static(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response

# ── Register Routers ──────────────────────────────────────────────

from server.routes import dashboard as dashboard_routes

# Inject shared objects into dashboard routes
dashboard_routes.configure(templates, ws_manager)

from server.routes.auth_routes import router as auth_router
from server.routes.telemetry import router as telemetry_router
from server.routes.dashboard import router as dashboard_router
from server.routes.admin import router as admin_router
from server.routes.simulator import router as simulator_router
from server.routes.nodes import router as nodes_router
from server.routes.analytics import router as analytics_router
from server.routes.building import router as building_router
from server.routes.reports import router as reports_router
from server.routes.automation import router as automation_router
from server.routes.ai_chat import router as ai_chat_router

app.include_router(auth_router)
app.include_router(telemetry_router)
app.include_router(dashboard_router)
app.include_router(admin_router)
app.include_router(simulator_router)
app.include_router(nodes_router)
app.include_router(analytics_router)
app.include_router(building_router)
app.include_router(reports_router)
app.include_router(automation_router)
app.include_router(ai_chat_router)
