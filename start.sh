#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

echo "Starting SpatialGrid Server on http://0.0.0.0:8000 ..."
python3 -m uvicorn server.app:app --host 0.0.0.0 --port 8000
