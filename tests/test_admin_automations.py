"""Tests for Admin-only Wi-Fi Automation pages, Admin Control Center, RBAC, and State Transitions."""

from datetime import datetime, timedelta, timezone
from server.database import SessionLocal
from server.services.automation_service import (
    _still_since,
    evaluate_automations,
    mark_zone_cleaned,
    reset_automation_runtime,
    reset_safety_timer,
)


ADMIN_PAGES = ["/crowd-guard", "/cleaning-trigger", "/night-watch", "/safety-check", "/admin", "/triangulation"]


def test_admin_pages_block_unauthenticated_and_viewer(client, admin_token, viewer_token):
    for page in ADMIN_PAGES:
        client.cookies.clear()
        r_unauth = client.get(page, follow_redirects=False)
        assert r_unauth.status_code == 401, f"{page} should return 401 without auth"

        client.cookies.clear()
        r_viewer = client.get(page, headers={"Authorization": f"Bearer {viewer_token}"}, follow_redirects=False)
        assert r_viewer.status_code == 403, f"{page} should return 403 for viewer"

        r_admin = client.get(page, headers={"Authorization": f"Bearer {admin_token}"})
        assert r_admin.status_code == 200, f"{page} should return 200 for admin"


def test_admin_apis_block_viewer_and_unauth(client, viewer_token):
    endpoints = [
        ("GET", "/api/admin/automations/status"),
        ("GET", "/api/admin/users"),
        ("GET", "/api/admin/backup.json"),
    ]
    for method, url in endpoints:
        client.cookies.clear()
        assert client.request(method, url).status_code == 401
        client.cookies.clear()
        assert client.request(method, url, headers={"Authorization": f"Bearer {viewer_token}"}).status_code == 403


def test_all_four_automation_toggles_default_off(client, admin_token):
    r = client.get("/api/admin/automations/status", headers={"Authorization": f"Bearer {admin_token}"})
    assert r.status_code == 200
    cfg = r.json()["config"]
    assert cfg["crowd_guard_enabled"] is False
    assert cfg["cleaning_enabled"] is False
    assert cfg["night_watch_enabled"] is False
    assert cfg["safety_enabled"] is False


def test_crowd_guard_transitions(client, admin_token):
    reset_automation_runtime()
    client.post(
        "/api/admin/automations/crowd-guard",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"enabled": True, "limits": {"ZONE_A": 2, "ZONE_B": 2, "ZONE_C": 2, "ZONE_D": 2}},
    )
    db = SessionLocal()
    try:
        res = evaluate_automations([
            {"zone_id": "ZONE_A", "estimated_count": 1, "presence": True, "std_rssi": 1.0},
            {"zone_id": "ZONE_B", "estimated_count": 2, "presence": True, "std_rssi": 1.2},
            {"zone_id": "ZONE_C", "estimated_count": 4, "presence": True, "std_rssi": 2.5},
        ], db)
        statuses = {z["zone_id"]: z["status"] for z in res["crowd_zones"]}
        assert statuses["ZONE_A"] == "Safe"
        assert statuses["ZONE_B"] == "Full"
        assert statuses["ZONE_C"] == "Overcrowded"
    finally:
        db.close()

    client.post("/api/admin/automations/crowd-guard", headers={"Authorization": f"Bearer {admin_token}"}, json={"enabled": False})


def test_cleaning_trigger_cycle_and_mark_cleaned(client, admin_token):
    reset_automation_runtime()
    client.post(
        "/api/admin/automations/cleaning-trigger",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"enabled": True, "thresholds": {"ZONE_A": 2, "ZONE_B": 5, "ZONE_C": 5, "ZONE_D": 5}},
    )
    db = SessionLocal()
    try:
        # Cycle 1: Empty -> Occupied
        evaluate_automations([{"zone_id": "ZONE_A", "estimated_count": 0, "presence": False, "std_rssi": 0.2}], db)
        evaluate_automations([{"zone_id": "ZONE_A", "estimated_count": 1, "presence": True, "std_rssi": 1.0}], db)
        # Cycle 2: Empty -> Occupied
        evaluate_automations([{"zone_id": "ZONE_A", "estimated_count": 0, "presence": False, "std_rssi": 0.2}], db)
        res = evaluate_automations([{"zone_id": "ZONE_A", "estimated_count": 1, "presence": True, "std_rssi": 1.0}], db)
        za = next(z for z in res["cleaning_zones"] if z["zone_id"] == "ZONE_A")
        assert za["uses"] >= 2
        assert za["needs_cleaning"] is True
    finally:
        db.close()

    r_clean = client.post(
        "/api/admin/automations/cleaning-trigger/ZONE_A/mark-cleaned",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert r_clean.status_code == 200
    assert r_clean.json()["status"] == "cleaned"

    client.post("/api/admin/automations/cleaning-trigger", headers={"Authorization": f"Bearer {admin_token}"}, json={"enabled": False})


def test_night_watch_and_acknowledge(client, admin_token):
    reset_automation_runtime()
    # Set open == close so it's always watching when ON
    client.post(
        "/api/admin/automations/night-watch",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"enabled": True, "open_hour": 0, "close_hour": 0},
    )
    db = SessionLocal()
    try:
        res = evaluate_automations([{"zone_id": "ZONE_A", "estimated_count": 1, "presence": True, "std_rssi": 1.2}], db)
        assert res["config"]["night_alert_active"] is True
    finally:
        db.close()

    ack = client.post("/api/admin/automations/night-watch/acknowledge", headers={"Authorization": f"Bearer {admin_token}"})
    assert ack.status_code == 200
    assert ack.json()["night_alert_active"] is False

    client.post("/api/admin/automations/night-watch", headers={"Authorization": f"Bearer {admin_token}"}, json={"enabled": False})


def test_safety_check_stillness_and_im_okay(client, admin_token):
    reset_automation_runtime()
    client.post(
        "/api/admin/automations/safety-check",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"enabled": True, "safety_minutes": 1.0, "flat_std_threshold": 0.8},
    )
    db = SessionLocal()
    try:
        _still_since["ZONE_A"] = datetime.now(timezone.utc) - timedelta(seconds=90)
        res = evaluate_automations([{"zone_id": "ZONE_A", "estimated_count": 1, "presence": True, "std_rssi": 0.3}], db)
        za = next(z for z in res["safety_zones"] if z["zone_id"] == "ZONE_A")
        assert za["wellness_check_needed"] is True
    finally:
        db.close()

    ok = client.post("/api/admin/automations/safety-check/ZONE_A/im-okay", headers={"Authorization": f"Bearer {admin_token}"})
    assert ok.status_code == 200
    assert ok.json()["status"] == "reset"

    client.post("/api/admin/automations/safety-check", headers={"Authorization": f"Bearer {admin_token}"}, json={"enabled": False})


def test_admin_change_password_and_user_management(client, admin_token):
    # Change password and restore back to admin123
    r_pw = client.post(
        "/api/admin/change-password",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"current_password": "admin123", "new_password": "newpass123"},
    )
    assert r_pw.status_code == 200
    assert client.post("/api/login", json={"username": "admin", "password": "newpass123"}).status_code == 200

    # Restore original password
    client.post(
        "/api/admin/change-password",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"current_password": "newpass123", "new_password": "admin123"},
    )

    # User CRUD
    uname = f"managed_{int(datetime.now().timestamp() * 1000)}"
    u_create = client.post(
        "/api/admin/users",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"username": uname, "password": "pw123", "role": "user"},
    )
    assert u_create.status_code == 200
    uid = u_create.json()["id"]

    u_role = client.patch(
        f"/api/admin/users/{uid}/role",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"role": "admin"},
    )
    assert u_role.status_code == 200
    assert u_role.json()["role"] == "admin"

    u_del = client.delete(f"/api/admin/users/{uid}", headers={"Authorization": f"Bearer {admin_token}"})
    assert u_del.status_code == 200


def test_heatmap_pdf_export(client):
    r = client.get("/api/heatmap/export.pdf")
    assert r.status_code == 200
    assert "application/pdf" in r.headers["content-type"]
    assert r.content.startswith(b"%PDF")


def test_triangulation_config_and_math(client, admin_token, viewer_token):
    from server.services.triangulation_service import compute_triangulation

    client.cookies.clear()
    assert client.get("/api/admin/triangulation/status", headers={"Authorization": f"Bearer {viewer_token}"}).status_code == 403

    routers = [
        {"label": "R1", "bssid": "aa:bb:cc:dd:ee:01", "x": 1.0, "y": 1.0, "tx_power": -40},
        {"label": "R2", "bssid": "aa:bb:cc:dd:ee:02", "x": 8.0, "y": 1.0, "tx_power": -40},
        {"label": "R3", "bssid": "aa:bb:cc:dd:ee:03", "x": 4.5, "y": 8.0, "tx_power": -40},
    ]
    r_cfg = client.post(
        "/api/admin/triangulation/config",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"enabled": True, "path_loss_exponent": 2.7, "routers": routers},
    )
    assert r_cfg.status_code == 200
    assert len(r_cfg.json()["routers"]) == 3

    live_scan = [
        {"bssid": "aa:bb:cc:dd:ee:01", "rssi_dbm": -52.0},
        {"bssid": "aa:bb:cc:dd:ee:02", "rssi_dbm": -52.0},
        {"bssid": "aa:bb:cc:dd:ee:03", "rssi_dbm": -60.0},
    ]
    tri = compute_triangulation(routers, live_scan, path_loss_n=2.7)
    pos = tri["estimated_position"]
    assert pos is not None
    assert pos["active_routers"] == 3
    assert 0.0 <= pos["x"] <= 9.0 and 0.0 <= pos["y"] <= 9.0

    # Restore OFF by default
    client.post(
        "/api/admin/triangulation/config",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"enabled": False},
    )
