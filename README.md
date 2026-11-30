# SpatialGrid — Privacy-First Wi-Fi Signal Intelligence & Spatial Occupancy Platform

**SpatialGrid** is an end-to-end, device-free, 100% offline spatial occupancy monitoring and analytics platform built using commodity Wi-Fi RSSI telemetry, real-time signal processing, machine learning, and interactive spatial heatmaps.

---

## Architecture Overview

- **Backend & Real-Time Engine:** FastAPI + WebSockets (`uvicorn` single-process server)
- **Database:** SQLite (`spatialgrid.db`, auto-created on startup)
- **Signal Processing (`server/signal_processing.py`):** Time-domain (mean, std, variance, min/max, range, IQR, adaptive baseline drop) & Frequency-domain (FFT dominant frequency power, spectral variance) over a 60-sample sliding window
- **ML Pipeline (`server/ml_pipeline.py`):**
  - *Presence Detection:* `RandomForestClassifier` (Empty vs. Occupied)
  - *People Counting:* `GradientBoostingRegressor` (0–5 people calibrated to 2.4 GHz body attenuation ~0.5–3 dBm/person)
  - *Anomaly Detection:* `IsolationForest` + Armed Security Mode intrusion alerts
  - *Forecasting:* Linear regression trend forecasting
- **Spatial Mapping (`server/spatial_engine.py`):** 2D Gaussian Kernel Density Estimation (KDE) over a 10×10 floor grid, cross-zone movement detection, and dwell-time tracking
- **Frontend UI (`server/templates/`, `server/static/`):** Dark-mode cyber-grid UI with local `plotly.min.js` & `chart.umd.min.js` (100% offline, zero CDN dependency)
- **Edge Collectors (`edge_collectors/`):**
  - `windows_collector.py` — Native Windows `netsh wlan show interfaces` RSSI collector
  - `android_collector.py` — Termux (`termux-wifi-connectioninfo` / `termux-wifi-scaninfo`) collector

---

## Quick Start (100% Offline)

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```

### 2. One-Click Startup (Windows)
Double-click `start.bat` or run from terminal:
```bat
start.bat
```
This launches:
1. **SpatialGrid Server** on `http://localhost:8000`
2. **Windows Edge Collector** streaming live Wi-Fi RSSI for `ZONE_A`

### 3. Manual Startup
Start the server:
```bash
python -m uvicorn server.app:app --host 0.0.0.0 --port 8000
```
Start the Windows edge collector:
```bash
python edge_collectors/windows_collector.py --server http://localhost:8000 --zone ZONE_A --node WIN_LAPTOP_01
```
Start the Android (Termux) edge collector on the same local Wi-Fi/hotspot:
```bash
python edge_collectors/android_collector.py --server http://<LAPTOP_LOCAL_IP>:8000 --zone ZONE_B --node ANDROID_01
```

### 4. Demo Credentials
- **Admin:** `admin` / `admin123` (or click **Demo Admin Login**)
- **Viewer:** `viewer` / `viewer123` (or click **Demo Viewer Login**)

---

## Automated Verification & Evaluation Suite

Run all unit, integration, and ML model evaluation tests (29 test cases):
```bash
python -m pytest -v -s
```
The ML evaluation suite (`tests/test_ml_pipeline.py`) reports **Accuracy**, **Precision**, **F1-Score**, **MAE**, **RMSE**, and train/test generalization gaps.
