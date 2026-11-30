#!/usr/bin/env python3
"""SpatialGrid Edge Collector - Android (Termux)
Run in Termux with: pip install requests
Requires: termux-wifi-scaninfo or termux-wifi-connectioninfo
"""
import subprocess, json, time, sys, argparse, requests
from datetime import datetime


def get_rssi_termux() -> float | None:
    """Get RSSI from termux-wifi-connectioninfo."""
    try:
        result = subprocess.run(
            ["termux-wifi-connectioninfo"],
            capture_output=True, text=True, timeout=10
        )
        data = json.loads(result.stdout)
        rssi = data.get("rssi")
        if rssi is not None:
            return float(rssi)
    except FileNotFoundError:
        print("[WARN] termux-wifi-connectioninfo not found. Install termux-api package.")
    except Exception as e:
        print(f"[WARN] Termux error: {e}")
    return None


def get_rssi_scan() -> float | None:
    """Fallback: get strongest RSSI from termux-wifi-scaninfo."""
    try:
        result = subprocess.run(
            ["termux-wifi-scaninfo"],
            capture_output=True, text=True, timeout=15
        )
        networks = json.loads(result.stdout)
        if networks:
            strongest = max(networks, key=lambda n: n.get("level", -100))
            return float(strongest.get("level", -100))
    except Exception as e:
        print(f"[WARN] Scan error: {e}")
    return None


def main():
    parser = argparse.ArgumentParser(description="SpatialGrid Android Edge Collector")
    parser.add_argument("--server", required=True, help="Server URL (e.g., http://192.168.1.100:8000)")
    parser.add_argument("--zone", default="ZONE_B", help="Zone ID")
    parser.add_argument("--node", default="ANDROID_01", help="Node ID")
    parser.add_argument("--interval", type=float, default=2.0, help="Sampling interval")
    args = parser.parse_args()

    endpoint = f"{args.server}/api/telemetry"
    consecutive_failures = 0

    print(f"[SpatialGrid] Android Collector starting...")
    print(f"  Zone: {args.zone} | Node: {args.node}")
    print(f"  Server: {endpoint} | Interval: {args.interval}s")

    while True:
        rssi = get_rssi_termux()
        if rssi is None:
            rssi = get_rssi_scan()

        if rssi is not None:
            payload = {
                "zone_id": args.zone,
                "rssi": rssi,
                "node_id": args.node,
                "timestamp": datetime.now().isoformat()
            }
            try:
                resp = requests.post(endpoint, json=payload, timeout=5)
                if resp.status_code == 200:
                    consecutive_failures = 0
                    print(f"  [{datetime.now().strftime('%H:%M:%S')}] RSSI={rssi} dBm → OK")
                else:
                    consecutive_failures += 1
            except Exception as e:
                consecutive_failures += 1
                backoff = min(consecutive_failures * 2, 30)
                print(f"  [WARN] Send failed, retry in {backoff}s")
                time.sleep(backoff)
                continue

        time.sleep(args.interval)


if __name__ == "__main__":
    main()
