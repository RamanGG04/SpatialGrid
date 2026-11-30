"""Simulator routes: generate synthetic RSSI telemetry data."""

import random
import threading
import time
from datetime import datetime, timezone

from fastapi import APIRouter

from server.config import DEFAULT_ZONES, SIMULATOR_INTERVAL

router = APIRouter(prefix="/api/simulator", tags=["simulator"])

# Simulator state
_simulator_thread: threading.Thread = None
_simulator_running = False


def _generate_synthetic_data():
    """
    Background thread that generates synthetic RSSI data with
    realistic noise patterns for each zone.
    """
    global _simulator_running

    while _simulator_running:
        try:
            from server.app import signal_buffers

            for zone_id, zone_info in DEFAULT_ZONES.items():
                # Base RSSI varies by zone (simulate different distances)
                base_rssi = -40 - (zone_info["x"] + zone_info["y"]) * 2

                # Add realistic noise: Gaussian noise + occasional spikes
                noise = random.gauss(0, 3)
                if random.random() < 0.05:  # 5% chance of a spike
                    noise += random.choice([-15, 15])

                rssi = base_rssi + noise

                # Simulate varying occupancy via RSSI modulation
                occupancy_factor = random.choice([0, 0, 0, 1, 1, 2])  # mostly empty
                rssi += occupancy_factor * random.gauss(-5, 1)

                signal_buffers[zone_id].append({
                    "rssi": round(rssi, 2),
                    "node_id": f"sim_{zone_id.lower()}",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "simulated": True,
                })

            time.sleep(SIMULATOR_INTERVAL)

        except Exception:
            time.sleep(1)


@router.post("/start")
async def start_simulator():
    """Start the synthetic data simulator in a background thread."""
    global _simulator_thread, _simulator_running

    if _simulator_running:
        return {"status": "already_running"}

    _simulator_running = True
    _simulator_thread = threading.Thread(target=_generate_synthetic_data, daemon=True)
    _simulator_thread.start()

    return {"status": "started", "interval": SIMULATOR_INTERVAL}


@router.post("/stop")
async def stop_simulator():
    """Stop the synthetic data simulator."""
    global _simulator_running

    if not _simulator_running:
        return {"status": "not_running"}

    _simulator_running = False
    return {"status": "stopped"}
