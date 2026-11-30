#!/usr/bin/env python3
"""SpatialGrid Edge Collector - Windows (netsh wlan)
Captures live Wi-Fi RSSI and streams to SpatialGrid server.
"""
import subprocess, re, time, json, sys, argparse, requests
from datetime import datetime


def get_rssi_netsh() -> float | None:
    """Run 'netsh wlan show interfaces' and parse Signal quality percentage.
    Convert Signal % to approximate dBm: dBm = (quality / 2) - 100
    """
    try:
        result = subprocess.run(
            ["netsh", "wlan", "show", "interfaces"],
            capture_output=True, text=True, timeout=5
        )
        # Parse "Signal  : 85%" line
        match = re.search(r"Signal\s*:\s*(\d+)%", result.stdout)
        if match:
            quality = int(match.group(1))
            dbm = (quality / 2) - 100  # Standard conversion
            return round(dbm, 1)
    except Exception as e:
        print(f"[WARN] netsh error: {e}")
    return None


def main():
    parser = argparse.ArgumentParser(description="SpatialGrid Windows Edge Collector")
    parser.add_argument("--server", default="http://localhost:8000", help="Server URL")
    parser.add_argument("--zone", default="ZONE_A", help="Zone ID")
    parser.add_argument("--node", default="WIN_LAPTOP_01", help="Node ID")
    parser.add_argument("--interval", type=float, default=1.0, help="Sampling interval (seconds)")
    args = parser.parse_args()

    endpoint = f"{args.server}/api/telemetry"
    consecutive_failures = 0

    print(f"[SpatialGrid] Windows Collector starting...")
    print(f"  Zone: {args.zone} | Node: {args.node}")
    print(f"  Server: {endpoint} | Interval: {args.interval}s")

    while True:
        rssi = get_rssi_netsh()
        if rssi is not None:
            payload = {
                "zone_id": args.zone,
                "rssi": rssi,
                "node_id": args.node,
                "timestamp": datetime.now().isoformat()
            }
            try:
                resp = requests.post(endpoint, json=payload, timeout=3)
                if resp.status_code == 200:
                    consecutive_failures = 0
                    print(f"  [{datetime.now().strftime('%H:%M:%S')}] RSSI={rssi} dBm → Sent OK")
                else:
                    consecutive_failures += 1
                    print(f"  [WARN] Server returned {resp.status_code}")
            except requests.exceptions.RequestException as e:
                consecutive_failures += 1
                backoff = min(consecutive_failures * 2, 30)
                print(f"  [WARN] Send failed ({e}), retry in {backoff}s")
                time.sleep(backoff)
                continue
        else:
            print(f"  [WARN] Could not read RSSI, retrying...")

        time.sleep(args.interval)


if __name__ == "__main__":
    main()
