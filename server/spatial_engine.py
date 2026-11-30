"""
Spatial Engine for SpatialGrid.

Provides Gaussian KDE-based heatmap interpolation, zone-movement detection,
and dwell-time computation over a 10×10 floor grid.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

import numpy as np
from scipy.ndimage import gaussian_filter
from scipy.stats import gaussian_kde

GRID_SIZE: int = 10  # 10×10 floor grid


# ---------------------------------------------------------------------------
# Heatmap
# ---------------------------------------------------------------------------

def compute_heatmap(zone_states: dict[str, dict[str, Any]]) -> list[list[float]]:
    """
    Interpolate per-zone occupancy values across a 10×10 spatial grid.

    Parameters
    ----------
    zone_states : dict
        ``{"ZONE_A": {"x": 2, "y": 2, "occupancy": 3, "confidence": 0.8}, ...}``

    Returns
    -------
    list[list[float]]
        10×10 grid of density values normalised to [0, 1].
    """
    if not zone_states:
        return [[0.0] * GRID_SIZE for _ in range(GRID_SIZE)]

    # Collect zone positions and their weighted occupancy.
    xs: list[float] = []
    ys: list[float] = []
    weights: list[float] = []

    for _zone_id, state in zone_states.items():
        x = float(state.get("x", 0))
        y = float(state.get("y", 0))
        occ = float(state.get("occupancy", 0))
        conf = float(state.get("confidence", 1.0))
        if occ <= 0:
            continue
        # Replicate the point proportional to its occupancy * confidence so
        # that KDE naturally gives it more density.
        count = max(1, int(round(occ * conf * 3)))  # scale factor for KDE
        xs.extend([x] * count)
        ys.extend([y] * count)
        weights.extend([occ * conf] * count)

    # Need ≥ 2 unique points for KDE; fall back to Gaussian smoothing.
    unique_points = set(zip(xs, ys))
    if len(unique_points) < 2:
        return _gaussian_fallback(zone_states)

    try:
        positions = np.vstack([xs, ys])
        kernel = gaussian_kde(positions, bw_method="scott")

        # Evaluate KDE on a regular grid.
        grid_x, grid_y = np.mgrid[0:GRID_SIZE, 0:GRID_SIZE]
        grid_coords = np.vstack([grid_x.ravel(), grid_y.ravel()])
        density = kernel(grid_coords).reshape(GRID_SIZE, GRID_SIZE)
    except (np.linalg.LinAlgError, ValueError):
        return _gaussian_fallback(zone_states)

    # Normalise to [0, 1].
    d_min, d_max = float(density.min()), float(density.max())
    if d_max - d_min > 1e-9:
        density = (density - d_min) / (d_max - d_min)
    else:
        density = np.zeros_like(density)

    return density.tolist()


def _gaussian_fallback(zone_states: dict[str, dict[str, Any]]) -> list[list[float]]:
    """Simple Gaussian-smoothing fallback when KDE cannot be computed."""
    grid = np.zeros((GRID_SIZE, GRID_SIZE), dtype=np.float64)

    for _zone_id, state in zone_states.items():
        x = int(round(float(state.get("x", 0))))
        y = int(round(float(state.get("y", 0))))
        occ = float(state.get("occupancy", 0))
        conf = float(state.get("confidence", 1.0))
        if 0 <= x < GRID_SIZE and 0 <= y < GRID_SIZE:
            grid[x, y] += occ * conf

    if grid.max() > 0:
        grid = gaussian_filter(grid, sigma=1.5)
        d_min, d_max = grid.min(), grid.max()
        if d_max - d_min > 1e-9:
            grid = (grid - d_min) / (d_max - d_min)
        else:
            grid = np.zeros_like(grid)

    return grid.tolist()


# ---------------------------------------------------------------------------
# Zone movement detection
# ---------------------------------------------------------------------------

def compute_zone_movement(zone_history: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """
    Detect movement between zones by looking at variance-spike patterns.

    Parameters
    ----------
    zone_history : dict
        ``{"ZONE_A": [{"timestamp": ..., "std": ..., "occupancy": ...}, ...], ...}``

    Returns
    -------
    list[dict]
        ``[{"from": "ZONE_A", "to": "ZONE_B", "timestamp": ...}, ...]``
    """
    movements: list[dict[str, Any]] = []
    if not zone_history:
        return movements

    # Identify variance spikes (> 2× rolling mean) per zone as departure/arrival events.
    zone_events: dict[str, list[dict[str, Any]]] = {}  # zone -> list of spike events

    for zone_id, records in zone_history.items():
        if len(records) < 3:
            continue
        stds = [float(r.get("std", 0.0)) for r in records]
        timestamps = [r.get("timestamp", datetime.now(timezone.utc).isoformat()) for r in records]
        occupancies = [float(r.get("occupancy", 0)) for r in records]

        rolling_mean = np.convolve(stds, np.ones(3) / 3, mode="valid")
        for i, rm in enumerate(rolling_mean):
            idx = i + 2  # offset for valid convolution
            if rm > 0 and stds[idx] > 2.0 * rm:
                zone_events.setdefault(zone_id, []).append({
                    "timestamp": timestamps[idx],
                    "occ_delta": occupancies[idx] - occupancies[idx - 1] if idx > 0 else 0,
                    "zone": zone_id,
                })

    # Match departure (occ dropping) in one zone with arrival (occ rising)
    # in another zone close in time.
    departures = []
    arrivals = []
    for zone_id, events in zone_events.items():
        for ev in events:
            if ev["occ_delta"] < 0:
                departures.append(ev)
            elif ev["occ_delta"] > 0:
                arrivals.append(ev)

    for dep in departures:
        for arr in arrivals:
            if dep["zone"] != arr["zone"] and dep["timestamp"] == arr["timestamp"]:
                movements.append({
                    "from": dep["zone"],
                    "to": arr["zone"],
                    "timestamp": dep["timestamp"],
                })

    # De-duplicate
    seen = set()
    unique: list[dict[str, Any]] = []
    for m in movements:
        key = (m["from"], m["to"], str(m["timestamp"]))
        if key not in seen:
            seen.add(key)
            unique.append(m)

    return unique


# ---------------------------------------------------------------------------
# Dwell time computation
# ---------------------------------------------------------------------------

def compute_dwell_times(occupancy_history: dict[str, list[dict[str, Any]]]) -> dict[str, float]:
    """
    Compute cumulative occupied duration per zone (in seconds).

    Parameters
    ----------
    occupancy_history : dict
        ``{"ZONE_A": [{"timestamp": <iso-str or float>, "presence": bool}, ...], ...}``

    Returns
    -------
    dict[str, float]
        ``{"ZONE_A": 342.5, "ZONE_B": 120.0, ...}``
    """
    result: dict[str, float] = {}

    for zone_id, records in occupancy_history.items():
        if len(records) < 2:
            result[zone_id] = 0.0
            continue

        total_seconds = 0.0
        for i in range(1, len(records)):
            prev = records[i - 1]
            curr = records[i]

            if not prev.get("presence", False):
                continue

            t_prev = _parse_timestamp(prev.get("timestamp", 0))
            t_curr = _parse_timestamp(curr.get("timestamp", 0))
            delta = t_curr - t_prev
            if 0 < delta < 3600:  # sanity cap at 1 hour gap
                total_seconds += delta

        result[zone_id] = round(total_seconds, 2)

    return result


def _parse_timestamp(ts: Any) -> float:
    """Convert an ISO-8601 string or numeric timestamp to epoch seconds."""
    if isinstance(ts, (int, float)):
        return float(ts)
    if isinstance(ts, str):
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            return dt.timestamp()
        except (ValueError, TypeError):
            return 0.0
    return 0.0
