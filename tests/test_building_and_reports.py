"""Tests for Smart Building, BMS, Security Incidents, Audit Reports, Threshold Tuner, and Dual-Nav."""

from datetime import datetime, timedelta, timezone
from server.database import SessionLocal, SecurityIncident
from server.services.building_service import (
    ECO_STANDBY_DELAY_SEC,
    _empty_since,
    evaluate_building_zones,
    reset_building_state,
)


def test_auth_aliases_register_and_login(client):
    uname = f"test_u_{int(datetime.now().timestamp() * 1000)}"
    reg = client.post("/api/auth/register", json={"username": uname, "password": "pw123", "role": "user"})
    assert reg.status_code == 200
    assert reg.json()["username"] == uname

    log = client.post("/api/auth/login", json={"username": uname, "password": "pw123"})
    assert log.status_code == 200
    assert "access_token" in log.json()


def test_calibration_reset_role_permissions(client, admin_token, viewer_token):
    r_viewer = client.post("/api/calibration/reset", headers={"Authorization": f"Bearer {viewer_token}"})
    assert r_viewer.status_code == 403

    r_admin = client.post("/api/calibration/reset", headers={"Authorization": f"Bearer {admin_token}"})
    assert r_admin.status_code == 200
    assert r_admin.json()["status"] == "calibrated"


def test_rf_thresholds_get_and_update(client, admin_token, viewer_token):
    r_get = client.get("/api/admin/thresholds")
    assert r_get.status_code == 200
    assert "attenuation_drop_threshold" in r_get.json()

    r_forbidden = client.post(
        "/api/admin/thresholds",
        headers={"Authorization": f"Bearer {viewer_token}"},
        json={"attenuation_drop_threshold": -2.0, "rolling_std_threshold": 1.5},
    )
    assert r_forbidden.status_code == 403

    r_ok = client.post(
        "/api/admin/thresholds",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"attenuation_drop_threshold": -2.0, "rolling_std_threshold": 1.5},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["attenuation_drop_threshold"] == -2.0


def test_hvac_active_comfort_and_eco_standby():
    reset_building_state()
    zones_occ = [{"zone_id": "ZONE_A", "label": "Zone A", "presence": True, "estimated_count": 2}]
    res1 = evaluate_building_zones(zones_occ, {}, armed_mode=False)
    assert res1["zones"][0]["bms_state"] == "ACTIVE COMFORT"
    assert res1["zones"][0]["lights"] == "ON"
    assert res1["current_watts_saved"] == 0.0

    # First empty tick -> STANDBY PENDING
    zones_empty = [{"zone_id": "ZONE_A", "label": "Zone A", "presence": False, "estimated_count": 0}]
    res2 = evaluate_building_zones(zones_empty, {}, armed_mode=False)
    assert res2["zones"][0]["bms_state"] == "STANDBY PENDING"

    # Simulate empty > 15s -> ECO STANDBY
    _empty_since["ZONE_A"] = datetime.now(timezone.utc) - timedelta(seconds=ECO_STANDBY_DELAY_SEC + 2)
    res3 = evaluate_building_zones(zones_empty, {}, armed_mode=False)
    assert res3["zones"][0]["bms_state"] == "ECO STANDBY"
    assert res3["zones"][0]["lights"] == "OFF"
    assert res3["current_watts_saved"] == 180.0


def test_dwell_time_and_movement_tracking():
    reset_building_state()
    t0 = datetime.now(timezone.utc) - timedelta(seconds=10)
    history = {
        "ZONE_A": [
            {"timestamp": t0.isoformat(), "presence": True, "std": 3.5},
            {"timestamp": (t0 + timedelta(seconds=2)).isoformat(), "presence": True, "std": 1.0},
        ],
        "ZONE_B": [
            {"timestamp": (t0 + timedelta(seconds=3)).isoformat(), "presence": True, "std": 3.2},
            {"timestamp": (t0 + timedelta(seconds=5)).isoformat(), "presence": True, "std": 1.2},
        ],
    }
    res = evaluate_building_zones([], history, armed_mode=False)
    assert res["dwell_time_seconds"]["ZONE_A"] >= 2.0
    assert isinstance(res["movements"], list)


def test_armed_intrusion_logging_and_acknowledge(client, admin_token):
    reset_building_state()
    db = SessionLocal()
    try:
        res = evaluate_building_zones(
            [{"zone_id": "ZONE_A", "label": "Zone A", "presence": True, "estimated_count": 2}],
            {},
            armed_mode=True,
            db=db,
        )
        assert len(res["new_incidents"]) == 1
        inc = db.query(SecurityIncident).order_by(SecurityIncident.id.desc()).first()
        assert inc is not None
        inc_id = inc.id
    finally:
        db.close()

    ack = client.post(
        f"/api/building/incidents/{inc_id}/acknowledge",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert ack.status_code == 200
    assert ack.json()["status"] == "acknowledged"


def test_building_page_and_api(client, admin_token):
    client.cookies.set("access_token", admin_token)
    assert client.get("/building").status_code == 200
    status_resp = client.get("/api/building/status")
    assert status_resp.status_code == 200
    assert "current_watts_saved" in status_resp.json()


def test_reports_page_and_forecast_api(client, admin_token):
    client.cookies.set("access_token", admin_token)
    assert client.get("/reports").status_code == 200
    fc = client.get("/api/reports/forecast")
    assert fc.status_code == 200
    assert len(fc.json()["forecast_15m"]) == 15


def test_reports_filterable_data(client):
    r = client.get("/api/reports/data?zone_id=ZONE_A&status=acknowledged")
    assert r.status_code == 200
    data = r.json()
    assert "telemetry" in data
    assert "incidents" in data


def test_reports_csv_export(client):
    r = client.get("/api/reports/export.csv")
    assert r.status_code == 200
    assert "text/csv" in r.headers["content-type"]
    assert "# Security Incidents" in r.text


def test_reports_json_export(client):
    r = client.get("/api/reports/export.json")
    assert r.status_code == 200
    data = r.json()
    assert "telemetry" in data
    assert "security_incidents" in data


def test_dual_nav_component_and_clean_landing_and_login(client):
    assert client.get("/static/components/navbar.js").status_code == 200
    landing = client.get("/landing")
    assert landing.status_code == 200
    assert "sg-navbar-mount" in landing.text
    assert "Console Access" not in landing.text
    assert "1-Click Admin Demo" not in landing.text
    assert "Calibrate Empty Room Baseline" in landing.text

    login = client.get("/login")
    assert login.status_code == 200
    assert "particles" in login.text
    assert "Create Viewer Account" in login.text
    assert "1-Click Admin Demo" not in login.text


def test_registration_enforces_viewer_role(client):
    uname = f"viewer_only_{int(datetime.now().timestamp() * 1000)}"
    reg = client.post("/api/auth/register", json={"username": uname, "password": "pw123", "role": "admin"})
    assert reg.status_code == 200
    assert reg.json()["role"] == "user"


def test_logout_clears_httponly_cookie(client):
    login = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
    assert login.status_code == 200
    assert client.get("/api/me").status_code == 200

    out = client.post("/api/auth/logout")
    assert out.status_code == 200
    assert client.get("/api/me").status_code == 401


def test_admin_email_settings_and_test_send(client, admin_token, viewer_token):
    r_forbidden = client.get("/api/admin/email-settings", headers={"Authorization": f"Bearer {viewer_token}"})
    assert r_forbidden.status_code == 403

    r_get = client.get("/api/admin/email-settings", headers={"Authorization": f"Bearer {admin_token}"})
    assert r_get.status_code == 200
    cfg = r_get.json()
    assert cfg["sender_email"] == "SpatialGridOfficial@gmail.com"
    assert "ramanghadi04@gmail.com" in cfg["saved_receivers"]

    r_upd = client.post(
        "/api/admin/email-settings",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"interval_minutes": 5, "add_receiver": "alerts@example.com"},
    )
    assert r_upd.status_code == 200
    upd = r_upd.json()
    assert upd["interval_minutes"] == 5.0
    assert "alerts@example.com" in upd["saved_receivers"]

    # Restore default receiver & 2-min interval
    client.post(
        "/api/admin/email-settings",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"interval_minutes": 2, "receiver_email": "ramanghadi04@gmail.com"},
    )

    r_send = client.post("/api/admin/email-test", headers={"Authorization": f"Bearer {admin_token}"})
    assert r_send.status_code == 200
    assert r_send.json()["receiver"] == "ramanghadi04@gmail.com"
