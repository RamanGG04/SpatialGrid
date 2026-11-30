"""
Signal Processing module for SpatialGrid.

Extracts time-domain and frequency-domain features from RSSI sliding windows
for downstream ML occupancy estimation.
"""

import numpy as np

# ---------------------------------------------------------------------------
# Configurable baseline RSSI (dBm).  Represents the "empty room" steady-state
# value for a particular deployment.  Adjust via set_baseline().
# ---------------------------------------------------------------------------
_baseline: float = -45.0
_zone_baselines: dict[str, float] = {}


def set_baseline(new_baseline: float) -> None:
    """Update the global reference baseline RSSI (dBm)."""
    global _baseline
    _baseline = float(new_baseline)


def get_baseline() -> float:
    """Return the current global baseline RSSI (dBm)."""
    return _baseline


def set_zone_baseline(zone_id: str, new_baseline: float) -> None:
    """Update the reference baseline RSSI (dBm) for a specific zone."""
    _zone_baselines[zone_id] = float(new_baseline)


def get_zone_baseline(zone_id: str | None = None) -> float:
    """Return the baseline RSSI (dBm) for a zone, or global baseline if unset."""
    if zone_id and zone_id in _zone_baselines:
        return _zone_baselines[zone_id]
    return _baseline


def clear_zone_baselines() -> None:
    """Reset all per-zone auto-calibrated baselines."""
    _zone_baselines.clear()


def extract_features(rssi_buffer: list[float], zone_id: str | None = None) -> dict:
    """
    Compute time-domain and frequency-domain features from an RSSI buffer.

    Parameters
    ----------
    rssi_buffer : list[float]
        Sliding window of RSSI readings in dBm (typically -30 to -90).
        Must contain at least 2 samples.

    Returns
    -------
    dict
        Feature name → float value.  Keys:
        Time-domain : mean, std, variance, min, max, range, iqr, baseline_drop
        Freq-domain : fft_dominant_freq_power, spectral_variance
    """
    arr = np.asarray(rssi_buffer, dtype=np.float64)

    # Auto-calibrate zone baseline from initial steady-state samples
    if zone_id and zone_id not in _zone_baselines and len(arr) >= 3:
        _zone_baselines[zone_id] = float(np.median(arr[:10]))

    active_baseline = get_zone_baseline(zone_id)

    if len(arr) < 2:
        # Degenerate case – return zeroed features so downstream never crashes.
        return {
            "mean": float(arr[0]) if len(arr) == 1 else 0.0,
            "std": 0.0,
            "variance": 0.0,
            "min": float(arr[0]) if len(arr) == 1 else 0.0,
            "max": float(arr[0]) if len(arr) == 1 else 0.0,
            "range": 0.0,
            "iqr": 0.0,
            "baseline_drop": (float(arr[0]) - active_baseline) if len(arr) == 1 else 0.0,
            "fft_dominant_freq_power": 0.0,
            "spectral_variance": 0.0,
        }

    # ---- Time-domain features ------------------------------------------------
    mean = float(np.mean(arr))
    std = float(np.std(arr, ddof=0))
    variance = float(np.var(arr, ddof=0))
    val_min = float(np.min(arr))
    val_max = float(np.max(arr))
    val_range = val_max - val_min
    q75, q25 = float(np.percentile(arr, 75)), float(np.percentile(arr, 25))
    iqr = q75 - q25
    baseline_drop = mean - active_baseline

    # ---- Frequency-domain features -------------------------------------------
    fft_vals = np.fft.fft(arr)
    magnitudes = np.abs(fft_vals)

    # Exclude the DC component (index 0) for dominant-frequency power.
    if len(magnitudes) > 1:
        non_dc = magnitudes[1:]
        fft_dominant_freq_power = float(np.max(non_dc))
    else:
        fft_dominant_freq_power = 0.0

    spectral_variance = float(np.var(magnitudes))

    return {
        "mean": mean,
        "std": std,
        "variance": variance,
        "min": val_min,
        "max": val_max,
        "range": val_range,
        "iqr": iqr,
        "baseline_drop": baseline_drop,
        "fft_dominant_freq_power": fft_dominant_freq_power,
        "spectral_variance": spectral_variance,
    }
