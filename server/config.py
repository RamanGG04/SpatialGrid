"""SpatialGrid configuration constants."""

import os
from datetime import timedelta
from pathlib import Path

# Load local .env if present (keeps API keys out of source files)
_env_path = Path(__file__).resolve().parent.parent / ".env"
if _env_path.exists():
    for _line in _env_path.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())

# JWT Settings
SECRET_KEY = os.getenv("SPATIALGRID_SECRET_KEY", "spatialgrid-dev-secret-key-change-in-production")
ALGORITHM = "HS256"
TOKEN_EXPIRE = timedelta(minutes=60)

# Database (defaults to local offline SQLite; override with DATABASE_URL for PostgreSQL/Cloud)
DATABASE_PATH = "spatialgrid.db"
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATABASE_PATH}")

# Signal Processing
SLIDING_WINDOW_SIZE = 60
HEARTBEAT_TIMEOUT = 5.0  # seconds before a node is considered offline

# Default Zones with (x, y) coordinates
DEFAULT_ZONES = {
    "ZONE_A": {"x": 2, "y": 2, "label": "Zone A"},
    "ZONE_B": {"x": 8, "y": 2, "label": "Zone B"},
    "ZONE_C": {"x": 2, "y": 8, "label": "Zone C"},
    "ZONE_D": {"x": 8, "y": 8, "label": "Zone D"},
}

# Default Users (username, password, role)
DEFAULT_USERS = [
    {"username": "admin", "password": "admin123", "role": "admin"},
    {"username": "viewer", "password": "viewer123", "role": "user"},
]

# Simulator
SIMULATOR_INTERVAL = 0.5  # seconds between synthetic data points
