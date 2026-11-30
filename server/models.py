"""Pydantic schemas / models for request and response payloads."""

from datetime import datetime
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field


# ── Auth ───────────────────────────────────────────────────────────

class LoginRequest(BaseModel):
    username: str
    password: str


class RegisterRequest(BaseModel):
    username: str
    password: str
    role: str = "user"


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    username: str
    role: str


# ── Telemetry ──────────────────────────────────────────────────────

class TelemetryInput(BaseModel):
    zone_id: str
    rssi: float
    node_id: str = "default"
    timestamp: Optional[datetime] = None


# ── Dashboard / Zone ───────────────────────────────────────────────

class SensorNode(BaseModel):
    node_id: str
    zone_id: str
    last_rssi: float = 0.0
    last_seen: Optional[datetime] = None
    online: bool = True
    simulated: bool = False
    sampling_rate_hz: float = 0.0


class AnomalyEvent(BaseModel):
    zone_id: str
    type: str
    severity: str = "low"
    description: str = ""
    timestamp: Optional[datetime] = None


class ZoneStatus(BaseModel):
    zone_id: str
    label: str = ""
    x: float = 0.0
    y: float = 0.0
    presence: bool = False
    estimated_count: int = 0
    confidence: float = 0.0
    mean_rssi: float = 0.0
    std_rssi: float = 0.0
    baseline_drop: float = 0.0
    nodes: List[SensorNode] = Field(default_factory=list)
    anomalies: List[AnomalyEvent] = Field(default_factory=list)


class DashboardState(BaseModel):
    zones: List[ZoneStatus] = Field(default_factory=list)
    heatmap: List[List[float]] = Field(default_factory=list)
    total_occupancy: int = 0
    armed: bool = False
    timestamp: Optional[datetime] = None
    active_anomalies: List[AnomalyEvent] = Field(default_factory=list)
    forecast: Dict[str, Any] = Field(default_factory=lambda: {"trend": "stable", "next_estimate": 0.0})
    dwell_times: Dict[str, float] = Field(default_factory=dict)
    movements: List[Dict[str, Any]] = Field(default_factory=list)


# ── Admin ──────────────────────────────────────────────────────────

class CalibrationRequest(BaseModel):
    zone_id: Optional[str] = None  # None = all zones
    baseline_rssi: Optional[float] = None


class ExportRequest(BaseModel):
    start: Optional[datetime] = None
    end: Optional[datetime] = None
    format: str = "csv"
