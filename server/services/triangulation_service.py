"""Multi-BSSID Wi-Fi Triangulation Service using Windows netsh BSSID scanning."""

from __future__ import annotations

import json
import re
import subprocess
from typing import Any

from sqlalchemy.orm import Session

from server.database import TriangulationConfig


def get_or_create_triangulation_config(db: Session) -> TriangulationConfig:
    """Fetch singleton TriangulationConfig (OFF by default)."""
    cfg = db.query(TriangulationConfig).first()
    if not cfg:
        cfg = TriangulationConfig(
            enabled=False,
            path_loss_exponent=2.7,
            routers_json="[]",
        )
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


def scan_nearby_bssids() -> list[dict[str, Any]]:
    """
    Scan all nearby Wi-Fi routers/BSSIDs via `netsh wlan show networks mode=bssid`.
    Does NOT require connecting to those routers.
    """
    try:
        res = subprocess.run(
            ["netsh", "wlan", "show", "networks", "mode=bssid"],
            capture_output=True,
            text=True,
            timeout=6,
        )
        output = res.stdout or ""
    except Exception:
        return []

    aps: list[dict[str, Any]] = []
    current_ssid = "Hidden SSID"

    bssid_block: dict[str, Any] | None = None
    for raw_line in output.splitlines():
        line = raw_line.strip()
        ssid_m = re.match(r"^SSID\s+\d+\s*:\s*(.*)$", line)
        if ssid_m:
            if bssid_block:
                aps.append(bssid_block)
                bssid_block = None
            current_ssid = ssid_m.group(1).strip() or "Hidden SSID"
            continue

        bssid_m = re.match(r"^BSSID\s+\d+\s*:\s*([0-9a-fA-F:]{17})$", line)
        if bssid_m:
            if bssid_block:
                aps.append(bssid_block)
            bssid_block = {
                "ssid": current_ssid,
                "bssid": bssid_m.group(1).lower(),
                "signal_pct": 0,
                "rssi_dbm": -90.0,
                "channel": "",
            }
            continue

        if bssid_block:
            sig_m = re.match(r"^Signal\s*:\s*(\d+)%$", line)
            if sig_m:
                pct = int(sig_m.group(1))
                bssid_block["signal_pct"] = pct
                bssid_block["rssi_dbm"] = round((pct / 2.0) - 100.0, 1)
                continue
            ch_m = re.match(r"^Channel\s*:\s*(.+)$", line)
            if ch_m:
                bssid_block["channel"] = ch_m.group(1).strip()

    if bssid_block:
        aps.append(bssid_block)

    aps.sort(key=lambda a: a["rssi_dbm"], reverse=True)
    return aps


def compute_triangulation(
    routers: list[dict[str, Any]],
    live_scan: list[dict[str, Any]],
    path_loss_n: float = 2.7,
) -> dict[str, Any]:
    """
    Estimate indoor (x, y) position using Log-Distance Path Loss + Inverse-Distance Weighting
    across configured nearby BSSIDs.
    """
    scan_map = {ap["bssid"].lower(): ap for ap in live_scan}
    matched: list[dict[str, Any]] = []
    weighted_x = 0.0
    weighted_y = 0.0
    total_w = 0.0

    for r in routers:
        bssid = str(r.get("bssid", "")).strip().lower()
        x = float(r.get("x", 0.0))
        y = float(r.get("y", 0.0))
        tx_power = float(r.get("tx_power", -40.0))
        label = r.get("label") or r.get("ssid") or bssid

        live = scan_map.get(bssid)
        rssi = float(live["rssi_dbm"]) if live else (float(r["manual_rssi"]) if r.get("manual_rssi") is not None else None)

        dist_m = None
        if rssi is not None:
            exponent = (tx_power - rssi) / (10.0 * max(1.5, float(path_loss_n)))
            dist_m = round(max(0.3, min(50.0, 10.0 ** exponent)), 2)
            w = 1.0 / (dist_m ** 2)
            weighted_x += w * x
            weighted_y += w * y
            total_w += w

        matched.append({
            "bssid": bssid,
            "label": label,
            "x": x,
            "y": y,
            "tx_power": tx_power,
            "rssi_dbm": rssi,
            "distance_m": dist_m,
            "detected": live is not None,
        })

    estimated_pos = None
    if total_w > 0 and len([m for m in matched if m["distance_m"] is not None]) >= 1:
        estimated_pos = {
            "x": round(weighted_x / total_w, 2),
            "y": round(weighted_y / total_w, 2),
            "active_routers": len([m for m in matched if m["distance_m"] is not None]),
        }

    return {
        "routers": matched,
        "estimated_position": estimated_pos,
    }
