@echo off
title SpatialGrid - Command Center & Edge Collector
echo ============================================================
echo   SpatialGrid - Privacy-First Wi-Fi Signal Intelligence
echo ============================================================
echo.

cd /d "%~dp0"

echo [1/2] Starting SpatialGrid FastAPI Server on http://localhost:8000 ...
start "SpatialGrid Server" cmd /k "python -m uvicorn server.app:app --host 0.0.0.0 --port 8000"

timeout /t 3 /nobreak >nul

echo [2/2] Starting Windows Edge Collector (ZONE_A) ...
start "SpatialGrid Windows Edge" cmd /k "python edge_collectors\windows_collector.py --server http://localhost:8000 --zone ZONE_A --node WIN_LAPTOP_01 --interval 1.0"

echo.
echo Both services launched!
echo Open your browser to: http://localhost:8000
echo Demo Admin Login:  admin / admin123
echo Demo Viewer Login: viewer / viewer123
echo.
pause
