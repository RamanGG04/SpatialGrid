#!/usr/bin/env python3
"""SpatialGrid Edge Collector - Android via ADB (No Termux Required)

Reads real Wi-Fi RSSI directly from any Android smartphone connected
via USB debugging or Wireless ADB (`adb shell dumpsys wifi`) and
streams timestamped JSON telemetry to the SpatialGrid server.
"""
import argparse
import re
import subprocess
import time
from datetime import datetime, timezone
import requests


def get_rssi_adb(serial: str | None = None) -> float | None:
    """Query connected Android device's Wi-Fi RSSI via ADB."""
    cmd = ["adb"]
    if serial:
        cmd.extend(["-s", serial])
    cmd.extend(["shell", "dumpsys", "wifi"])
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        # Match patterns like "RSSI: -58" or "rssi=-58"
        match = re.search(r"(?:RSSI|rssi)\s*[:=]\s*(-\d+)", res.stdout)
        if match:
            return float(match.group(1))
    except FileNotFoundError:
        print("[WARN] 'adb' not found in PATH. Install Android Platform Tools or use /edge in phone browser.")
    except Exception as e:
        print(f"[WARN] ADB error: {e}")
    return None


def main():
    parser = argparse.ArgumentParser(description="SpatialGrid Android ADB Collector (No Termux)")
    parser.add_argument("--server", default="http://localhost:8000", help="Server URL")
    parser.add_argument("--zone", default="ZONE_B", help="Zone ID")
    parser.add_argument("--node", default="ANDROID_ADB_01", help="Node ID")
    parser.add_argument("--serial", default=None, help="Optional ADB device serial")
    parser.add_argument("--interval", type=float, default=1.0, help="Sampling interval (seconds)")
    args = parser.parse_args()

    endpoint = f"{args.server}/api/telemetry"
    print("[SpatialGrid] Android ADB Collector starting (No Termux needed)...")
    print(f"  Zone: {args.zone} | Node: {args.node} | Server: {endpoint}")

    failures = 0
    while True:
        rssi = get_rssi_adb(args.serial)
        if rssi is not None:
            payload = {
                "zone_id": args.zone,
                "rssi": rssi,
                "node_id": args.node,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            try:
                resp = requests.post(endpoint, json=payload, timeout=3)
                if resp.status_code == 200:
                    failures = 0
                    print(f"  [{datetime.now().strftime('%H:%M:%S')}] RSSI={rssi} dBm -> Sent OK")
                else:
                    failures += 1
                    print(f"  [WARN] Server returned {resp.status_code}")
            except requests.exceptions.RequestException as e:
                failures += 1
                backoff = min(failures * 2, 30)
                print(f"  [WARN] Send failed ({e}), retry in {backoff}s")
                time.sleep(backoff)
                continue
        else:
            print("  [WARN] Could not read RSSI via ADB, retrying...")

        time.sleep(args.interval)


if __name__ == "__main__":
    main()
